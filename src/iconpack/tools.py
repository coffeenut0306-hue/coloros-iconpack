"""Android 构建工具链的定位与安装。

为什么不用 Gradle：出图标包只需要四个东西——aapt2 编译资源、android.jar 提供
属性定义、zipalign 对齐、apksigner 签名。下载约 100MB（build-tools 56MB + JRE 42MB），
装好占 270MB 左右，比 Gradle + Android SDK
（数 GB）轻得多，而且不需要 Android Studio。

工具链缓存目录优先级（找到即用，不会重复下载）：
    1. $ICONPACK_ANDROID_HOME
    2. ~/.iconpack/android            （本工具的默认位置，`install` 装到这里）
    3. $ANDROID_HOME / $ANDROID_SDK_ROOT 下的 build-tools + platforms
    4. ~/.workbuddy/binaries/android  （WorkBuddy 环境的既有缓存，兼容复用）
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".iconpack" / "android"

BUILD_TOOLS_TAG = "34"
BUILD_TOOLS_URLS = {
    "windows": f"https://dl.google.com/android/repository/build-tools_r{BUILD_TOOLS_TAG}-windows.zip",
    "darwin": f"https://dl.google.com/android/repository/build-tools_r{BUILD_TOOLS_TAG}-mac.zip",
    "linux": f"https://dl.google.com/android/repository/build-tools_r{BUILD_TOOLS_TAG}-linux.zip",
}

ADOPTIUM_OS = {"windows": "windows", "darwin": "mac", "linux": "linux"}
# 路径顺序是固定的：/latest/{版本}/{release_type}/{os}/{arch}/{image}/{jvm}/{heap}/{vendor}
# 写成 .../17/jre/windows/x64/... 会 404 —— 这个 API 的段顺序很容易记反。
ADOPTIUM_URL = (
    "https://api.adoptium.net/v3/binary/latest/17/ga/{os}/{arch}/jre/hotspot/normal/eclipse"
)

# android.jar 只需要提供属性定义，R.java 之类根本用不到。
# Google 的 platform-*.zip 动辄 100MB+ 且直链经常 404，退一步用 maven 上的
# android-4.1.1.4.jar（约 3MB）。aapt2 link -I 只需要它里面的 attr 表。
ANDROID_JAR_URLS = [
    "https://maven.aliyun.com/repository/central/com/google/android/android/4.1.1.4/android-4.1.1.4.jar",
    "https://repo1.maven.org/maven2/com/google/android/android/4.1.1.4/android-4.1.1.4.jar",
]

IS_WIN = os.name == "nt"


class ToolchainMissing(RuntimeError):
    pass


@dataclass
class Toolchain:
    root: Path
    aapt2: Path
    android_jar: Path
    zipalign: Path
    apksigner_lib: Path
    java: Path | None

    @property
    def keystore_dir(self) -> Path:
        return self.root / "keystore"

    def java_classpath(self) -> str:
        """classpath 要的是 目录/* 这种通配写法（java 自己展开 jar）。

        写成 "dir;*" 是错的——那会让 java 去 classpath 根目录找 *，什么都找不到，
        报 ClassNotFoundException: com.android.apksigner.ApkSignerTool。
        """
        return str(self.apksigner_lib / "*")

    def describe(self) -> str:
        rows = [
            ("root", self.root),
            ("aapt2", self.aapt2),
            ("android.jar", self.android_jar),
            ("zipalign", self.zipalign),
            ("apksigner lib", self.apksigner_lib),
            ("java", self.java or "未找到"),
        ]
        return "\n".join(f"  {k:<14}{v}" for k, v in rows)


def _exe(name: str) -> str:
    return f"{name}.exe" if IS_WIN else name


def _bt_versions(root: Path) -> list[Path]:
    """挑出真正可用的 build-tools 目录（兼容两种布局）。

    布局 A：build-tools/34.0.0/{zipalign, lib/}      ← 官方 zip 解压后
    布局 B：build-tools/{zipalign, lib/}             ← 有些缓存目录是扁平复制的

    不能只看有没有 lib/：build-tools 里还有个 renderscript/lib 子目录，
    会被误当成版本目录（然后 zipalign 指到一个不存在的路径）。
    判据是"同一个目录下既有 lib/ 又有 zipalign"。
    """
    bt = root / "build-tools"
    if not bt.is_dir():
        return []
    out = []
    if (bt / "lib").is_dir() and (bt / _exe("zipalign")).exists():
        out.append(bt)
    for d in sorted(p for p in bt.iterdir() if p.is_dir()):
        if (d / "lib").is_dir() and (d / _exe("zipalign")).exists():
            out.append(d)
    return out


def _is_dir_with_tools(root: Path) -> bool:
    if not root.is_dir():
        return False
    has_aapt2 = (root / _exe("aapt2")).exists()
    has_jar = (root / "android.jar").exists()
    return has_aapt2 and has_jar and bool(_bt_versions(root))


def candidate_roots() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("ICONPACK_ANDROID_HOME")
    if env:
        out.append(Path(env).expanduser())
    out.append(DEFAULT_ROOT)
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(key)
        if sdk:
            p = Path(sdk)
            out.append(p)
    out.append(Path.home() / ".workbuddy" / "binaries" / "android")
    return out


def _adopt_legacy_layout(root: Path) -> Toolchain | None:
    """兼容既有缓存目录（例如 WorkBuddy 的 binaries/android）。"""
    if not _is_dir_with_tools(root):
        return None
    versions = _bt_versions(root)
    if not versions:
        return None
    bt = versions[-1]
    return Toolchain(
        root=root,
        aapt2=root / _exe("aapt2"),
        android_jar=root / "android.jar",
        zipalign=bt / _exe("zipalign"),
        apksigner_lib=bt / "lib",
        java=_find_java(root),
    )


def _find_java(root: Path) -> Path | None:
    for rel in ("jre/bin/java", "jdk/bin/java", "jre/bin/java.exe", "jdk/bin/java.exe"):
        p = root / rel
        if p.exists():
            return p
    which = shutil.which("java")
    return Path(which) if which else None


def find_toolchain(verbose: bool = False) -> Toolchain | None:
    """按优先级找一套可用工具链；找不到返回 None。"""
    for root in candidate_roots():
        if verbose:
            print(f"  [探测] {root}")
        tc = _adopt_legacy_layout(root)
        if tc:
            return tc
    return None


def require_toolchain() -> Toolchain:
    tc = find_toolchain()
    if tc is None:
        raise ToolchainMissing(
            "没有可用的 Android 构建工具链。先运行：coloros-iconpack install-tools"
        )
    return tc


# ---------------------------------------------------------------- 下载安装


def _request(url: str) -> urllib.request.Request:
    """带 User-Agent 的请求。

    Adoptium 的下载接口会 302 到 GitHub Releases，而 GitHub 对没有 UA 的
    python-urllib 直接返回 403 Forbidden —— 看起来像是"链接挂了"，其实是 UA 被拒。
    """
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": f"coloros-iconpack/0.1 (+https://github.com/) Python-urllib",
            "Accept": "*/*",
        },
    )


def _download(url: str, dest: Path, label: str = "") -> None:
    """下载到 dest。

    优先用系统 curl：GitHub Releases 对 python-urllib 不友好（无 UA 直接 403，
    大文件又容易卡在 socket 上不报错）。curl 自带重试和连接超时，稳得多。
    没有 curl 再退回 urllib。
    """
    label = label or dest.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  ↓ {label}")

    curl = shutil.which("curl")
    if curl:
        proc = subprocess.run(
            [curl, "-L", "--fail", "--retry", "3", "--retry-delay", "2",
             "--connect-timeout", "20", "-o", str(tmp), url],
            capture_output=True,
        )
        if proc.returncode != 0:
            detail = _decode(proc.stderr).strip().splitlines()
            raise RuntimeError(f"curl 下载失败（{proc.returncode}）：{detail[-1] if detail else url}")
        tmp.replace(dest)
        return

    interactive = sys.stdout.isatty()

    def hook(blocks: int, block_size: int, total: int) -> None:
        if total <= 0 or not interactive:
            return
        done = min(blocks * block_size, total)
        pct = done * 100 // total
        sys.stdout.write(f"\r    {pct:3d}%  {done / 1048576:.1f}/{total / 1048576:.1f} MB")
        sys.stdout.flush()

    with urllib.request.urlopen(_request(url), timeout=120) as resp, open(tmp, "wb") as fh:
        length = int(resp.headers.get("Content-Length") or 0)
        blocks, size = 0, 0
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            fh.write(chunk)
            blocks += 1
            size += len(chunk)
            if length:
                hook(blocks, len(chunk), length)
    if length and interactive:
        print()
    tmp.replace(dest)


def tuna_jre_url(os_key: str, arch: str) -> str | None:
    """清华 Adoptium 镜像里的 JRE 直链（国内快，且能绕开 GitHub 的 UA/限速问题）。

    镜像目录是 HTML 列表，没有稳定 API，只能解析 href 取最新版本。
    目录不存在时返回 None，由调用方回退到官方 API。
    """
    osdir = {"windows": "windows", "darwin": "mac", "linux": "linux"}[os_key]
    base = f"https://mirrors.tuna.tsinghua.edu.cn/Adoptium/17/jre/{arch}/{osdir}/"
    ext = ".zip" if os_key == "windows" else ".tar.gz"
    try:
        req = _request(base)
        html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None
    match = re.findall(rf'href="(OpenJDK17U-jre_[^"]+{re.escape(ext)})"', html)
    if not match:
        return None
    return base + sorted(set(match))[-1]


def _extract_zip(zip_path: Path, dest: Path) -> None:
    """解压到 dest，并挡掉越界条目。

    直接从网上下载的压缩包不能无条件 extractall：里面若带 `../../x` 这样的名字，
    文件会被写到 dest 外面（CVE-2007-4559 那一类）。来源是官方地址，风险低，
    但这段代码是要给别人拿去跑的，检查一遍成本几乎为零。
    """
    dest.mkdir(parents=True, exist_ok=True)
    base = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = (base / info.filename).resolve()
            if not target.is_relative_to(base):
                raise RuntimeError(f"压缩包里有越界路径，已中止：{info.filename}")
        z.extractall(base)


def _extract_any(archive: Path, dest: Path) -> None:
    """Windows 拿的是 .zip，Linux/macOS 拿的是 .tar.gz。"""
    if archive.suffix.lower() == ".zip":
        _extract_zip(archive, dest)
        return
    import tarfile

    dest.mkdir(parents=True, exist_ok=True)
    base = dest.resolve()
    with tarfile.open(archive) as tf:
        for m in tf.getmembers():
            target = (base / m.name).resolve()
            if not target.is_relative_to(base):
                raise RuntimeError(f"压缩包里有越界路径，已中止：{m.name}")
        # Python 3.12+ 自带数据过滤（顺带挡掉符号链接/设备文件）；
        # 3.9~3.11 没有这个参数，退回到先自查再解压。
        try:
            tf.extractall(base, filter="data")
        except TypeError:
            tf.extractall(base)


def _first_dir(parent: Path) -> Path | None:
    dirs = [p for p in parent.iterdir() if p.is_dir()]
    return dirs[0] if dirs else None


def install_tools(root: Path | None = None, skip_java: bool = False) -> Toolchain:
    """下载并布置工具链到 root（默认 ~/.iconpack/android）。幂等，可重复执行。"""
    root = Path(root or DEFAULT_ROOT).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    system = platform.system().lower()
    key = "darwin" if system == "darwin" else ("windows" if IS_WIN else "linux")

    # 1) build-tools：zipalign + apksigner 的 jar 都在里面
    bt_target = root / "build-tools"
    if not _bt_versions(root):
        print("[1/3] Android build-tools")
        zip_path = root / "_build_tools.zip"
        _download(BUILD_TOOLS_URLS[key], zip_path, f"build-tools r{BUILD_TOOLS_TAG} ({key})")
        tmp = root / "_bt_extract"
        _extract_zip(zip_path, tmp)
        inner = _first_dir(tmp)
        if inner is None:
            raise RuntimeError("build-tools 压缩包结构异常")
        if bt_target.exists():
            shutil.rmtree(bt_target)
        shutil.move(str(inner), str(bt_target))
        shutil.rmtree(tmp, ignore_errors=True)
        zip_path.unlink(missing_ok=True)
        for exe in bt_target.rglob(_exe("zipalign")):
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    else:
        print("[1/3] Android build-tools 已存在，跳过")

    # 2) aapt2：从 build-tools 里取，没有就单独下
    aapt2_dst = root / _exe("aapt2")
    if not aapt2_dst.exists():
        print("[2/3] aapt2")
        found = next(bt_target.rglob(_exe("aapt2")), None)
        if found:
            shutil.copy2(found, aapt2_dst)
        else:
            raise RuntimeError("build-tools 里没有 aapt2，请手动放置")
        aapt2_dst.chmod(aapt2_dst.stat().st_mode | stat.S_IEXEC)
    else:
        print("[2/3] aapt2 已存在，跳过")

    # 3) android.jar
    jar_dst = root / "android.jar"
    if not jar_dst.exists():
        print("[3/3] android.jar")
        last_err: Exception | None = None
        for url in ANDROID_JAR_URLS:
            try:
                _download(url, jar_dst, "android.jar")
                break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                print(f"    源不可用，换下一个：{exc}")
        if not jar_dst.exists():
            raise RuntimeError(f"android.jar 下载失败：{last_err}")
    else:
        print("[3/3] android.jar 已存在，跳过")

    # 4) JRE：apksigner 需要 java
    if not skip_java and _find_java(root) is None:
        print("[+] JRE 17（apksigner 依赖 java）")
        arch = "aarch64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
        suffix = ".zip" if key == "windows" else ".tar.gz"
        zip_path = root / f"_jre{suffix}"
        official = ADOPTIUM_URL.format(os=ADOPTIUM_OS[key], arch=arch)
        mirror = tuna_jre_url(key, arch)
        sources = ([mirror] if mirror else []) + [official]
        try:
            last_exc: Exception | None = None
            for url in sources:
                host = "清华镜像" if "tuna" in url else "Adoptium"
                try:
                    _download(url, zip_path, f"Temurin JRE 17 ({host}, {arch})")
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    print(f"    源 {host} 失败：{exc}")
            if not zip_path.exists():
                raise RuntimeError(str(last_exc))
            tmp = root / "_jre_extract"
            _extract_any(zip_path, tmp)
            inner = _first_dir(tmp)
            if inner:
                target = root / "jre"
                if target.exists():
                    shutil.rmtree(target)
                shutil.move(str(inner), str(target))
                # Adoptium 压缩包里是 jdk-17.../Contents/Home（mac）
                home = target / "Contents" / "Home"
                if home.is_dir():
                    for item in home.iterdir():
                        shutil.move(str(item), str(target / item.name))
            shutil.rmtree(tmp, ignore_errors=True)
            zip_path.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            print(f"    JRE 自动安装失败（{exc}），如系统已有 java 可继续")
        java = _find_java(root)
        if java:
            java.chmod(java.stat().st_mode | stat.S_IEXEC)

    # 指定了 root 就以它为准，不要被全局候选抢走（否则报出来的路径和实际装的位置不符）
    tc = _adopt_legacy_layout(root) or find_toolchain()
    if tc is None:
        raise ToolchainMissing("安装后仍找不到工具链，请检查目录结构")
    return tc


# ---------------------------------------------------------------- 签名密钥


def ensure_keystore(tc: Toolchain) -> tuple[Path, Path]:
    """确保有一对签名用的 key/cert；没有就用 openssl 现生成一对。

    为什么不每次重新生成：Android 只允许"同包名 + 同签名"的包覆盖安装。
    密钥一变，用户手机上就得先卸载旧包才能装新的。
    """
    kdir = tc.keystore_dir
    kdir.mkdir(parents=True, exist_ok=True)
    key = kdir / "key.pk8"
    cert = kdir / "cert.pem"
    if key.exists() and cert.exists():
        return key, cert

    openssl = shutil.which("openssl")
    if not openssl:
        raise RuntimeError(
            "需要 openssl 生成签名密钥。Windows 可用 Git Bash 自带的 openssl，"
            "macOS/Linux 一般已内置。"
        )
    pem = kdir / "key.pem"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(pem), "-out", str(cert), "-days", "10950",
         "-subj", "/C=CN/O=ColorOS-Iconpack/CN=Custom Icon Pack"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [openssl, "pkcs8", "-topk8", "-inform", "PEM", "-outform", "DER",
         "-in", str(pem), "-out", str(key), "-nocrypt"],
        check=True, capture_output=True,
    )
    pem.unlink(missing_ok=True)
    return key, cert


@dataclass
class Result:
    returncode: int
    out: str
    err: str


def run(cmd: list[str], **kw) -> Result:
    """跑外部命令，输出按 utf-8 → gbk → latin-1 逐级解码。

    坑：Windows 上的 zipalign / apksigner 会输出本地化文本（GBK），
    subprocess(text=True) 按 utf-8 解码会抛 UnicodeDecodeError 并把 stdout 变成 None。
    所以一律按二进制捕获，再自己解码。
    """
    proc = subprocess.run(
        [str(c) for c in cmd], capture_output=True, check=False, **kw
    )
    return Result(proc.returncode, _decode(proc.stdout), _decode(proc.stderr))


def _decode(raw: bytes | None) -> str:
    if not raw:
        return ""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")
