"""工作区配置（iconpack.json）的读写与校验。"""

from __future__ import annotations

import json
from pathlib import Path

from . import appdb as appdb_mod

CONFIG_NAME = "iconpack.json"

DEFAULTS = {
    "app_name": "Custom Icon Pack",
    "package": "com.coloros.iconpack.custom",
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
    "package": "com.example.myiconpack",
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
        raise ConfigError("package 不能为空（Android 包名，形如 com.example.iconpack）")
    pkg = merged["package"]
    if not all(part and part[0].isalpha() for part in pkg.split(".")) or "." not in pkg:
        raise ConfigError(
            f"package 不合法：{pkg}（要求形如 com.example.iconpack，每段字母开头）"
        )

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
