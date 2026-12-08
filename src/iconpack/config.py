"""工作区配置（iconpack.json）的读写与校验。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import appdb as appdb_mod

CONFIG_NAME = "iconpack.json"

DEFAULTS = {
    "app_name": "Custom Icon Pack",
    "version_code": 1,
    "version_name": "1.0",
    "canvas": 192,
    "padding": 0.0,
    "radius": 0.22,
    "output_dir": ".",
}

EXAMPLE = {
    "_comment": "app 取自内置应用库（list-apps 可查），也可直接写 package。bg 留 auto 就自动判断黑白底/满幅图。",
    "app_name": "我的图标包",
    "version_code": 1,
    "version_name": "1.0",
    "icons": [
        {"app": "wechat", "image": "raw/wechat.jpg"},
        {"app": "alipay", "image": "raw/alipay.png"},
        {"app": "phone", "image": "raw/phone.jpg"},
        {"app": "settings", "image": "raw/settings.jpg", "bg": "white"},
        {"app": "doubao", "image": "raw/doubao.jpg", "bg": "full", "zoom": 0.08},
    ],
}

# 这些字符不能出现在 app_name（会被当成文件名）或 version_name（会原样进 XML）
BAD_FILENAME_CHARS = set('/\\:*?"<>|')
BAD_XML_CHARS = set('<>"&')

ICON_FIELDS = {
    "app", "image", "bg", "zoom", "drawable", "label",
    "package", "packages", "components", "padding", "radius", "canvas",
}


class ConfigError(ValueError):
    pass


def load(ws: Path) -> dict:
    path = Path(ws) / CONFIG_NAME
    if not path.exists():
        raise ConfigError(f"找不到配置：{path}\n先运行 coloros-iconpack init")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} 不是合法 JSON：{exc}") from exc
    return validate(cfg, Path(ws))


def validate(cfg: dict, ws: Path | None = None) -> dict:
    merged = {**DEFAULTS, **{k: v for k, v in cfg.items() if not k.startswith("_")}}

    if not merged.get("package"):
        raise ConfigError(
            "缺少 package（Android 包名，形如 com.example.iconpack）。\n"
            "  这是手机判断「是否同一个图标包」的唯一依据，不能省；\n"
            "  用 coloros-iconpack init 建的工作区会自动写入一个唯一的默认值。"
        )
    pkg = merged["package"]
    if not all(part and part[0].isalpha() for part in pkg.split(".")) or "." not in pkg:
        raise ConfigError(
            f"package 不合法：{pkg}（要求形如 com.example.iconpack，每段字母开头）"
        )

    # 版本号决定"能不能装上去"，是覆盖升级的唯一开关。aapt2 也会拒，但它报的是
    # 「invalid android:versionCode 'abc'」这种原始错误，看到的人不知道该改哪里。
    vc = merged.get("version_code", 1)
    if isinstance(vc, str) and vc.strip().isdigit():
        vc = int(vc.strip())
        merged["version_code"] = vc
    if isinstance(vc, bool) or not isinstance(vc, int):
        raise ConfigError(f"version_code 必须是整数（收到 {vc!r}）——它是 Android 判断升级还是降级的依据")
    if vc < 1:
        raise ConfigError(f"version_code 必须 >= 1（收到 {vc}）")

    # version_name 会被原样拼进 AndroidManifest 的属性里。带引号/尖括号不是"不好看"，
    # 而是能把后面的属性顶掉（实测 '"1.4" extra="x"' 会变成两个属性）。
    vn = merged.get("version_name", "1.0")
    if not isinstance(vn, str) or not vn.strip():
        raise ConfigError("version_name 不能为空")
    bad = sorted(set(vn) & BAD_XML_CHARS)
    if bad:
        raise ConfigError(
            f"version_name 不能包含 {''.join(bad)} —— 它会原样写进 AndroidManifest，"
            f"这些字符会破坏 XML 结构"
        )

    # app_name 会被当成产物文件名（<app_name>.apk）。带 / 会静默多建一层目录，
    # 带 ../ 能把 APK 写到工作区外面去。
    name = merged.get("app_name", "Custom Icon Pack")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError("app_name 不能为空")
    bad_name = sorted(set(name) & BAD_FILENAME_CHARS)
    if bad_name:
        raise ConfigError(
            f"app_name 不能包含文件名非法字符 {''.join(bad_name)}：{name}（它会被用作 APK 文件名）"
        )
    if len(name) > 64:
        raise ConfigError(f"app_name 太长（{len(name)} 字符），建议不超过 64")

    icons = cfg.get("icons") or []
    if not isinstance(icons, list) or not icons:
        raise ConfigError("icons 至少要有 1 项")

    seen_drawable: dict[str, int] = {}
    appdb = None
    for i, item in enumerate(icons):
        unknown = set(item) - ICON_FIELDS
        if unknown:
            raise ConfigError(f"icons[{i}] 有未知字段：{sorted(unknown)}")
        if not item.get("image"):
            raise ConfigError(f"icons[{i}] 缺少 image")
        if ws is not None:
            img = Path(item["image"])
            if not img.is_absolute():
                img = Path(ws) / img
            if not img.exists():
                raise ConfigError(f"icons[{i}] 图片不存在：{img}")
        zoom = item.get("zoom", 0)
        if not 0 <= float(zoom) < 0.6:
            raise ConfigError(f"icons[{i}] zoom 应在 0 ~ 0.6 之间（0.08 = 放大 8%）")
        dbg = item.get("bg", "auto")
        if dbg not in ("auto", "black", "white", "full", "none"):
            raise ConfigError(
                f"icons[{i}] bg 只能是 auto / black / white / full / none，收到 {dbg}"
            )

        # 资源名冲突检查：两个图标解析出同一个 drawable 时，aapt2 不会报错，
        # 而是后一个静默覆盖前一个（打包成功、但桌面上一个图标凭空消失）。
        # 这种失败最费时间，所以在这里提前挡掉。
        appdb = appdb or appdb_mod.load_appdb()
        try:
            drawable = appdb_mod.resolve(item, appdb)["drawable"]
        except KeyError as exc:
            raise ConfigError(f"icons[{i}] {exc.args[0]}") from exc
        if drawable in seen_drawable:
            raise ConfigError(
                f"icons[{seen_drawable[drawable]}] 和 icons[{i}] 会生成同一个资源名 "
                f"'{drawable}'，后一个会把前一个覆盖掉。\n"
                f"给其中一个加个显式名字即可：\"drawable\": \"{drawable}_2\""
            )
        seen_drawable[drawable] = i

    merged["icons"] = icons
    return merged


def default_package(ws: Path) -> str:
    """按工作区目录生成一个唯一的默认包名。

    为什么不能固定写 com.example.myiconpack：包名相同、签名不同 = 签名冲突，
    手机上会报「应用未安装」，只能先卸载——而卸载会把桌面图标全部回滚成默认。
    两个人各自用默认值，把包发给同一个人装就必然踩到。

    目录名给出可读前缀（方便在系统设置里认出来），路径哈希保证唯一且可复现：
    同一个目录永远得到同一个包名，换个目录则不会撞车。
    """
    slug = "".join(ch for ch in ws.name.lower() if ch.isascii() and ch.isalnum())[:16]
    if not slug:
        slug = "pack"
    if slug[0].isdigit():
        slug = "p" + slug
    digest = hashlib.md5(str(ws.resolve()).lower().encode("utf-8")).hexdigest()[:6]
    return f"com.{slug}.iconpack.p{digest}"


def init_workspace(ws: Path, app_name: str | None = None) -> Path:
    ws = Path(ws)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "raw").mkdir(exist_ok=True)
    path = ws / CONFIG_NAME
    if path.exists():
        return path
    example = dict(EXAMPLE)
    if app_name:
        example["app_name"] = app_name
    example["package"] = default_package(ws)
    example["icons"] = [
        {"app": "wechat", "image": "raw/wechat.jpg"},
        {"app": "settings", "image": "raw/settings.jpg"},
    ]
    path.write_text(json.dumps(example, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def save(ws: Path, cfg: dict) -> Path:
    path = Path(ws) / CONFIG_NAME
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def set_version_code(ws: Path, version_code: int) -> Path:
    """只改 version_code，其余字段原样保留（不把合并后的默认值灌回用户文件）。"""
    path = Path(ws) / CONFIG_NAME
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["version_code"] = int(version_code)
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
