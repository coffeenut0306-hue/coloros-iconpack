"""命令行入口。

    coloros-iconpack init          建工作区
    coloros-iconpack list-apps     查内置应用库
    coloros-iconpack install-tools 装构建工具链
    coloros-iconpack doctor        环境自检
    coloros-iconpack process       只处理图片（预览用）
    coloros-iconpack build         出包（APK）
    coloros-iconpack verify <apk>  校验已有 APK

设计上所有命令都是幂等的、可脚本调用的：不带交互、失败返回非 0。
这样任何 agent、CI、shell 脚本都能直接编排，不依赖特定平台。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

from . import __version__
from . import appdb as appdb_mod
from . import config as cfg_mod
from .apk import build_apk, generate_project, verify_apk
from .image import ProcessOptions, process_image
from .tools import (
    ToolchainMissing,
    find_toolchain,
    install_tools,
    require_toolchain,
    run,
)

PREVIEW_CELL = 220


def _print_banner(text: str) -> None:
    print(f"\n== {text} ==")


# ---------------------------------------------------------------- init


def cmd_init(args) -> int:
    # 两种写法同时给是用法错误：静默取其中一个，比直接报错更难查
    if args.dir and args.dir_opt:
        raise cfg_mod.ConfigError(
            "目录给了两次：init <目录> 或 init --dir <目录>，选一个"
        )
    ws = Path(args.dir or args.dir_opt or ".").resolve()
    path = cfg_mod.init_workspace(ws, args.name)
    print(f"工作区就绪：{ws}")
    print(f"  配置：{path}")
    print(f"  图片放这里：{ws / 'raw'}")
    try:
        pkg = json.loads(path.read_text(encoding="utf-8")).get("package", "")
    except (OSError, ValueError):
        pkg = ""
    if pkg:
        print(f"  包名：{pkg}（已按目录名生成，唯一。改它 = 手机上会多出一个图标包）")
    print("\n下一步：")
    print("  1. 把截图/图片丢进 raw/")
    print("  2. 编辑 iconpack.json，icons 里每项写 { \"app\": \"wechat\", \"image\": \"raw/xxx.jpg\" }")
    print("  3. coloros-iconpack build")
    return 0


# ---------------------------------------------------------------- list-apps


def cmd_list_apps(args) -> int:
    db = appdb_mod.load_appdb()
    needle = (args.filter or "").lower()
    rows = []
    for key, v in db.items():
        hay = f"{key} {v.get('label','')} {' '.join(v.get('packages', []))}".lower()
        if needle and needle not in hay:
            continue
        rows.append((key, v.get("label", ""), v["packages"][0], len(v.get("components") or [])))
    rows.sort(key=lambda r: r[0])
    print(f"{'key':<16}{'名称':<12}{'主包名':<34}Activity")
    for key, label, pkg, ncomp in rows:
        mark = "有" if ncomp else "-"
        print(f"{key:<16}{label:<12}{pkg:<34}{mark}")
    print(f"\n共 {len(rows)} 条。表在 src/iconpack/data/apps.json，可自行追加。")
    return 0


# ---------------------------------------------------------------- install-tools


def cmd_install_tools(args) -> int:
    tc = install_tools(root=Path(args.root) if args.root else None, skip_java=args.skip_java)
    _print_banner("工具链就绪")
    print(tc.describe())
    return 0


# ---------------------------------------------------------------- doctor


def cmd_doctor(args) -> int:
    ok = True
    print(f"coloros-iconpack {__version__}")
    print(f"python  {sys.version.split()[0]}  ({sys.platform})")

    try:
        from PIL import Image
        import PIL

        print(f"pillow  {PIL.__version__}  OK")
    except ImportError:
        print("pillow  缺失 → pip install pillow")
        ok = False

    tc = find_toolchain(verbose=args.verbose)
    if tc is None:
        print("工具链  未安装 → coloros-iconpack install-tools")
        ok = False
    else:
        _print_banner("工具链")
        print(tc.describe())
        if tc.java is None:
            print("  ! 没有 java，APK 签名会失败")
            ok = False

    # 签名密钥与 openssl：这两项只在"签名"那一刻才用得上，但没装 openssl 的人
    # 会先跑完图片处理、再下完 100MB 工具链，最后一步才失败。自检要在门口就拦住。
    have_key = bool(
        tc and (tc.keystore_dir / "key.pk8").exists() and (tc.keystore_dir / "cert.pem").exists()
    )
    if have_key:
        print(f"签名密钥  已就绪  {tc.keystore_dir}")
        print("           ! 别删、记得备份：换了密钥，手机上只能先卸载才能装新版")
    elif tc is not None:
        where = tc.keystore_dir
        if shutil.which("openssl"):
            print(f"签名密钥  还没有，首次 build 时自动生成到 {where}")
        else:
            print(f"签名密钥  还没有，且找不到 openssl → 签名会失败")
            print("           Windows 装 Git for Windows 就自带 openssl；macOS/Linux 一般已内置")
            ok = False

    ws = args.workspace or "."
    p = Path(ws) / cfg_mod.CONFIG_NAME
    if p.exists():
        try:
            cfg = cfg_mod.load(Path(ws))
            print(f"配置    {p}  图标 {len(cfg['icons'])} 个  package={cfg['package']}")
        except cfg_mod.ConfigError as exc:
            msg = str(exc)
            if "图片不存在" in msg:
                # 刚 init 出来的工作区就是这种状态，不该算"配置坏了"
                print(f"配置    还缺图片（正常）：{msg}")
                print("        把图片放进 raw/，再改 iconpack.json 里对应的 image")
            else:
                print(f"配置    有问题：{msg}")
                ok = False
    else:
        print(f"配置    还没有（{p}）")

    return 0 if ok else 1


# ---------------------------------------------------------------- process


def _process_all(ws: Path, cfg: dict) -> list[dict]:
    """处理所有图标，输出到 icons/，并生成预览图。"""
    from PIL import Image, ImageDraw, UnidentifiedImageError

    db = appdb_mod.load_appdb()
    icons_dir = ws / "icons"
    icons_dir.mkdir(exist_ok=True)

    results = []
    report = []
    for i, entry in enumerate(cfg["icons"]):
        resolved = appdb_mod.resolve(entry, db)
        src_path = Path(entry["image"])
        if not src_path.is_absolute():
            src_path = ws / src_path
        opts = ProcessOptions(
            canvas=int(entry.get("canvas", cfg["canvas"])),
            padding=float(entry.get("padding", cfg["padding"])),
            radius=float(entry.get("radius", cfg["radius"])),
            bg=entry.get("bg", "auto"),
            zoom=float(entry.get("zoom", 0)),
        )
        # 图片打不开是用户最容易犯的错（后缀改了但内容不是图片、文件被截断、
        # 下来的是网页而不是图片）。Pillow 抛的 UnidentifiedImageError 不是
        # RuntimeError 的子类，不接住就会甩一屏 traceback 出去。
        try:
            with Image.open(src_path) as src:
                img, meta = process_image(src, opts)
        except UnidentifiedImageError as exc:
            raise RuntimeError(
                f"图片无法识别：{src_path}\n"
                f"  可能不是图片，或者文件不完整（把浏览器下载的网页当成图了）。"
            ) from exc
        except OSError as exc:
            raise RuntimeError(f"图片读取失败：{src_path}（{exc}）") from exc
        out_path = icons_dir / f'{resolved["drawable"]}.png'
        img.save(out_path)
        results.append({**resolved, "out": out_path})
        report.append({"index": i, "label": resolved["label"], "drawable": resolved["drawable"], **meta.to_dict()})
        holes = f" 镂空={meta.inner_holes}" if meta.inner_holes else ""
        print(
            f"  [{i + 1}/{len(cfg['icons'])}] {resolved['label']:<10} "
            f"{resolved['drawable']:<12} bg={meta.mode:<14} 去线={meta.trimmed_lines}{holes}"
        )

    _make_preview(results, icons_dir / "_preview.png")
    (ws / "process_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"  预览图：{icons_dir / '_preview.png'}")
    return results


def _make_preview(icons: list[dict], out: Path) -> None:
    from PIL import Image, ImageDraw

    if not icons:
        return
    cols = min(4, len(icons))
    rows = (len(icons) + cols - 1) // cols
    cell = PREVIEW_CELL
    sheet = Image.new("RGBA", (cols * cell, rows * cell), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    for i, ic in enumerate(icons):
        cx, cy = (i % cols) * cell, (i // cols) * cell
        bg = (40, 40, 46, 255) if (i % 2 == 0) else (240, 240, 244, 255)
        draw.rectangle([cx, cy, cx + cell - 1, cy + cell - 1], fill=bg)
        im = Image.open(ic["out"])
        sheet.paste(im, (cx + (cell - im.width) // 2, cy + (cell - im.height) // 2), im)
    sheet.save(out)


def cmd_process(args) -> int:
    ws = Path(args.workspace or ".")
    cfg = cfg_mod.load(ws)
    _print_banner(f"处理图片（{len(cfg['icons'])} 个）")
    _process_all(ws, cfg)
    return 0


# ---------------------------------------------------------------- build


def _prev_version_code(tc, apk: Path) -> int | None:
    """读上一次产物里的 versionCode。读不到（没有旧包/文件损坏）就返回 None。"""
    if not apk.exists():
        return None
    r = run([tc.aapt2, "dump", "badging", apk])
    m = re.search(r"versionCode='(\d+)'", r.out)
    return int(m.group(1)) if m else None


def _version_guard(tc, ws: Path, apk_path: Path, cfg: dict, bump: bool) -> None:
    """出包前确认 version_code 真的变大了。

    桌面（ColorOS / 多数第三方启动器）按「包名 + 版本」缓存图标。
    版本号没变时包能装上，但桌面大概率沿用旧缓存，用户看到的是"装了等于没装"。
    版本号变小时 Android 直接拒装（INSTALL_FAILED_VERSION_DOWNGRADE）。
    这两种都不是靠"重新选一遍图标包"能解释清楚的，所以必须在出包时就喊出来。
    """
    prev = _prev_version_code(tc, apk_path)
    vc = int(cfg["version_code"])

    if bump:
        if prev is None:
            # 还没有旧包，没有"比谁大"的问题，保持配置里的值就好
            print(f"  · 首次出包，version_code 保持 {vc}")
            return
        cfg["version_code"] = prev + 1
        cfg_mod.set_version_code(ws, cfg["version_code"])
        print(f"  · version_code → {cfg['version_code']}（已写回 iconpack.json）")
        return

    if prev is None:
        return
    if vc < prev:
        print(f"  ! version_code {vc} 比上一版 {prev} 小 —— 手机上会拒装（版本降级）")
        print(f"    改成 {prev + 1} 以上，或者直接用 build --bump")
    elif vc == prev:
        print(f"  ! version_code 还是 {prev}，和上一版相同")
        print(f"    桌面按「包名+版本」缓存，装上很可能图标不变。建议改成 {prev + 1}，或加 --bump")


def cmd_build(args) -> int:
    ws = Path(args.workspace or ".")
    cfg = cfg_mod.load(ws)

    _print_banner(f"处理图片（{len(cfg['icons'])} 个）")
    icons = _process_all(ws, cfg)

    out_dir = Path(args.out) if args.out else ws
    out_dir.mkdir(parents=True, exist_ok=True)
    produced = []

    if args.apk:
        try:
            tc = require_toolchain()
        except ToolchainMissing:
            print("\n工具链缺失，正在自动安装（下载约 100MB，装好占 270MB，一次性）…")
            tc = install_tools()
        _print_banner("构建图标包 APK")
        proj = ws / "build" / "apkproj"
        apk_path = out_dir / f'{cfg["app_name"]}.apk'
        _version_guard(tc, ws, apk_path, cfg, args.bump)
        generate_project(cfg, icons, proj)
        build_apk(tc, proj, apk_path)
        produced.append(apk_path)
        print(f"  → {apk_path}  {apk_path.stat().st_size:,} 字节")

    _print_banner("完成")
    if not produced:
        print("  只处理了图片，没有出包（用了 --no-apk）")
        print(f"  预览图：{ws / 'icons' / '_preview.png'}")
        return 0
    for p in produced:
        print(f"  {p}")
    print("\n装上之后：桌面双指捏合 → 图标 → 选这个包（不需要打开它，应用列表里也没有它）")
    print("图标没变：同一入口先切「默认」再切回本包——桌面按「包名+版本」缓存，重选一次才重读")
    return 0


# ---------------------------------------------------------------- verify


def cmd_verify(args) -> int:
    apk = Path(args.apk)
    if not apk.exists():
        print(f"文件不存在：{apk}", file=sys.stderr)
        return 1
    tc = require_toolchain()
    verify_apk(tc, apk)
    with zipfile.ZipFile(apk) as z:
        pngs = [n for n in z.namelist() if n.endswith(".png")]
    print(f"  图标资源 {len(pngs)} 个")
    return 0


# ---------------------------------------------------------------- args


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="coloros-iconpack",
        description="把自定义图片打包成 ColorOS / Android 图标包 APK",
    )
    p.add_argument("--version", action="version", version=f"coloros-iconpack {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="新建工作区")
    # 目录既可位置传（init mypack，和 git init 一致），也可 --dir 传
    s.add_argument("dir", nargs="?", help="工作区目录，默认当前目录")
    s.add_argument("--dir", dest="dir_opt", help="同上，与位置参数二选一")
    s.add_argument("--name", help="图标包名称")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("list-apps", help="列出内置应用库")
    s.add_argument("--filter", help="按关键字过滤")
    s.set_defaults(func=cmd_list_apps)

    s = sub.add_parser("install-tools", help="下载 Android 构建工具链")
    s.add_argument("--root", help="安装目录，默认 ~/.iconpack/android")
    s.add_argument("--skip-java", action="store_true", help="跳过 JRE（系统已有 java 时）")
    s.set_defaults(func=cmd_install_tools)

    s = sub.add_parser("doctor", help="环境自检")
    s.add_argument("--workspace", default=".")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(func=cmd_doctor)

    s = sub.add_parser("process", help="只处理图片，不出包")
    s.add_argument("--workspace", default=".")
    s.set_defaults(func=cmd_process)

    s = sub.add_parser("build", help="处理图片并出包")
    s.add_argument("--workspace", default=".")
    s.add_argument("--out", help="产物输出目录，默认工作区根目录")
    s.add_argument(
        "--bump",
        action="store_true",
        help="自动把 version_code 加 1（并写回 iconpack.json），避免新版被桌面缓存挡住",
    )
    s.add_argument("--no-apk", dest="apk", action="store_false", help="只处理图片，不出包")
    s.set_defaults(func=cmd_build, apk=True, bump=False)

    s = sub.add_parser("verify", help="校验已有 APK")
    s.add_argument("apk")
    s.set_defaults(func=cmd_verify)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (cfg_mod.ConfigError, ToolchainMissing, RuntimeError, KeyError) as exc:
        print(f"\n[错误] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
