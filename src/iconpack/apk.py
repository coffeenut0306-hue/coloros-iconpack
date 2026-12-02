"""图标包 APK 的工程生成与构建。

产物是一个**纯资源 APK**：没有 dex、没有界面、桌面列表里看不到它。
这是图标包的标准形态——它只负责"被启动器查询到"。

三条硬性规则（都是踩出来的，改之前先读）：
  1. 必须是 v1 + v2 + v3 三重签名。targetSdk >= 30 时只做 v1，Android 11+ 直接拒装。
  2. 必须先 zipalign 再签名。签完再对齐会把签名破坏掉。
  3. 必须声明 android:hasCode="false"。纯资源包不写这条，系统会按"有代码"去加载
     dex，加载不到就报「安装包异常」。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .tools import Toolchain, ensure_keystore, run

MANIFEST_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="{package}"
    android:versionCode="{version_code}"
    android:versionName="{version_name}">

    <uses-sdk
        android:minSdkVersion="21"
        android:targetSdkVersion="34" />

    <!-- hasCode=false 是纯资源包的必要声明，缺了会报「安装包异常」 -->
    <application
        android:allowBackup="true"
        android:hasCode="false"
        android:icon="@mipmap/ic_launcher"
        android:label="@string/app_name">

        <!--
            这个 activity 没有实现类（包内没有 dex），永远不会被启动。
            它存在的唯一目的是承载下面这些 intent-filter，让启动器/主题商店
            能"查询到"本图标包。这是第三方图标包的通用做法。
        -->
        <activity
            android:name=".IconPackActivity"
            android:exported="true">
            <!-- Nova / Lawnchair(旧) -->
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="com.teslacoilsw.launcher.THEME" />
            </intent-filter>
            <!-- Apex -->
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="com.anddoes.launcher.THEME" />
            </intent-filter>
            <!-- ADW / Lawnchair / Action / Smart -->
            <intent-filter>
                <action android:name="org.adw.launcher.THEMES" />
                <category android:name="android.intent.category.DEFAULT" />
            </intent-filter>
            <!-- GO Launcher -->
            <intent-filter>
                <action android:name="com.gau.go.launcherex.theme" />
                <category android:name="android.intent.category.DEFAULT" />
            </intent-filter>
            <!-- Xperia Home -->
            <intent-filter>
                <action android:name="com.sonymobile.home.ICON_PACK" />
                <category android:name="android.intent.category.DEFAULT" />
            </intent-filter>
            <!-- OnePlus / OPPO 桌面 -->
            <intent-filter>
                <action android:name="net.oneplus.launcher.icons.ACTION_PICK_ICON" />
                <category android:name="android.intent.category.DEFAULT" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="com.oppo.launcher.THEME" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="com.coloros.launcher.THEME" />
            </intent-filter>
        </activity>

    </application>

</manifest>
"""

STRINGS_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">{app_name}</string>
</resources>
"""

APPFILTER_HEAD = """<?xml version="1.0" encoding="utf-8"?>
<!-- 由 coloros-iconpack 生成。每条 component 形如 ComponentInfo{包名/Activity}，
     Activity 留空表示"按包名兜底"，能救回 Activity 猜错的情况。 -->
<resources>
"""
APPFILTER_TAIL = "</resources>\n"

DRAWABLE_HEAD = """<?xml version="1.0" encoding="utf-8"?>
<resources>
"""
DRAWABLE_TAIL = "</resources>\n"


def _xml_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def generate_project(
    cfg: dict,
    icons: list[dict],
    proj_dir: Path,
) -> Path:
    """生成可离线重建的 aapt2 工程目录。"""
    if proj_dir.exists():
        shutil.rmtree(proj_dir)
    res = proj_dir / "res"
    for sub in ("values", "xml", "drawable-nodpi", "mipmap-xxxhdpi"):
        (res / sub).mkdir(parents=True, exist_ok=True)
    assets = proj_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    (proj_dir / "AndroidManifest.xml").write_text(
        MANIFEST_TEMPLATE.format(
            package=cfg["package"],
            version_code=cfg.get("version_code", 1),
            version_name=cfg.get("version_name", "1.0"),
        ),
        encoding="utf-8",
    )
    (res / "values" / "strings.xml").write_text(
        STRINGS_TEMPLATE.format(app_name=_xml_escape(cfg.get("app_name", "Custom Icon Pack"))),
        encoding="utf-8",
    )

    # appfilter：每个 App 先写精确 component，再写一条包名兜底
    lines = [APPFILTER_HEAD]
    for ic in icons:
        for comp in ic.get("components", []):
            lines.append(
                f'    <item component="ComponentInfo{{{comp}}}" drawable="{ic["drawable"]}" />\n'
            )
        for pkg in ic.get("packages", []):
            lines.append(
                f'    <item component="ComponentInfo{{{pkg}/}}" drawable="{ic["drawable"]}" />\n'
            )
    lines.append(APPFILTER_TAIL)
    appfilter = "".join(lines)
    (res / "xml" / "appfilter.xml").write_text(appfilter, encoding="utf-8")

    dlines = [DRAWABLE_HEAD]
    for ic in icons:
        dlines.append(f'    <item drawable="{ic["drawable"]}" />\n')
    dlines.append(DRAWABLE_TAIL)
    drawable = "".join(dlines)
    (res / "xml" / "drawable.xml").write_text(drawable, encoding="utf-8")

    # 有些启动器只读 assets 里的副本
    (assets / "appfilter.xml").write_text(appfilter, encoding="utf-8")
    (assets / "drawable.xml").write_text(drawable, encoding="utf-8")

    # 图标本体 + 桌面显示用的 launcher 图标
    for ic in icons:
        shutil.copy2(ic["out"], res / "drawable-nodpi" / f'{ic["drawable"]}.png')
    first = icons[0]["out"] if icons else None
    if first:
        shutil.copy2(first, res / "mipmap-xxxhdpi" / "ic_launcher.png")
    else:
        _placeholder_icon(res / "mipmap-xxxhdpi" / "ic_launcher.png")

    return proj_dir


def _placeholder_icon(path: Path) -> None:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (192, 192), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, 191, 191], radius=42, fill=(90, 120, 220, 255))
    img.save(path)


def build_apk(
    tc: Toolchain,
    proj_dir: Path,
    out_apk: Path,
    min_sdk: int = 21,
) -> Path:
    """aapt2 → zipalign → apksigner(v1+v2+v3)，全程校验，任何一步失败就抛。"""
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    work = proj_dir.parent
    compiled = work / "compiled.zip"
    raw = work / "raw.apk"
    aligned = work / "aligned.apk"
    for p in (compiled, raw, aligned):
        p.unlink(missing_ok=True)

    print("  [1/4] aapt2 compile")
    r = run([tc.aapt2, "compile", "--dir", proj_dir / "res", "-o", compiled])
    _expect(r, "aapt2 compile")

    print("  [2/4] aapt2 link")
    r = run([
        tc.aapt2, "link",
        "-o", raw,
        "-I", tc.android_jar,
        "--manifest", proj_dir / "AndroidManifest.xml",
        "-A", proj_dir / "assets",
        "--min-sdk-version", str(min_sdk),
        "--target-sdk-version", "34",
        compiled,
    ])
    _expect(r, "aapt2 link")

    print("  [3/4] zipalign -p -f 4")
    r = run([tc.zipalign, "-p", "-f", "4", raw, aligned])
    _expect(r, "zipalign")

    print("  [4/4] apksigner (v1 + v2 + v3)")
    if tc.java is None:
        raise RuntimeError("找不到 java，无法签名。运行 `coloros-iconpack install-tools` 安装内置 JRE。")
    key, cert = ensure_keystore(tc)
    signed = work / "signed.apk"
    r = run([
        tc.java, "-cp", tc.java_classpath(),
        "com.android.apksigner.ApkSignerTool", "sign",
        "--key", key, "--cert", cert,
        "--v1-signing-enabled", "true",
        "--v2-signing-enabled", "true",
        "--v3-signing-enabled", "true",
        "--out", signed, aligned,
    ])
    _expect(r, "apksigner sign")
    shutil.move(str(signed), str(out_apk))

    verify_apk(tc, out_apk)
    return out_apk


def verify_apk(tc: Toolchain, apk: Path) -> None:
    """用官方 apksigner 校验，v2/v3 不是 true 就不算成功。

    这一条不能省：手写的 v1 签名在 Android 11+ 会被静默拒绝，
    只有 apksigner verify 才是权威判定。
    """
    if tc.java is None:
        raise RuntimeError("找不到 java，无法校验签名")
    r = run([
        tc.java, "-cp", tc.java_classpath(),
        "com.android.apksigner.ApkSignerTool", "verify", "--verbose", apk,
    ])
    out = r.out
    if "Verifies" not in out:
        raise RuntimeError(f"签名校验失败：\n{out}\n{r.err}")
    for scheme in ("v1", "v2", "v3"):
        if f"Verified using {scheme} scheme" not in out:
            raise RuntimeError(f"{scheme} 签名缺失，Android 11+ 会拒装")
        line = next(l for l in out.splitlines() if f"Verified using {scheme} scheme" in l)
        if "true" not in line:
            raise RuntimeError(f"{scheme} 签名未通过：{line.strip()}")

    r2 = run([tc.zipalign, "-c", "-v", "4", apk])
    if "Verification succesful" not in r2.out and "Verification successful" not in r2.out:
        raise RuntimeError("zipalign 校验未通过（需 4 字节对齐）")

    r3 = run([tc.aapt2, "dump", "badging", apk])
    _expect(r3, "aapt2 dump badging")
    print("  ✓ v1 / v2 / v3 签名通过，4 字节对齐通过")
    first_line = next((l for l in r3.out.splitlines() if l.startswith("package:")), "")
    if first_line:
        print(f"  ✓ {first_line}")


def _expect(result, step: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"{step} 失败：\n{result.out}\n{result.err}")
