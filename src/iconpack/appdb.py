"""内置应用库：包名 + launcher Activity + 中文名。

这张表是这个项目最"脏"也最有价值的部分：Android 上同一个 App 的桌面图标
可能由不同包承载。最典型的是 ColorOS 的「电话」——图标挂在通讯录
（com.android.contacts）上，而 com.android.phone 只是通信服务，改它没有任何效果。

条目里 components 留空是安全的：所有主流启动器都支持「仅包名」匹配
（ComponentInfo{包名/}），Activity 猜错反而会失配。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

DATA_FILE = Path(__file__).parent / "data" / "apps.json"

# 用户配置里可以用别名，避免记一长串包名
ALIASES = {
    "短信": "sms",
    "信息": "sms",
    "电话": "phone",
    "拨号": "phone",
    "微信": "wechat",
    "支付宝": "alipay",
    "小红书": "xhs",
    "豆包": "doubao",
    "百度网盘": "baidu_netdisk",
    "网盘": "baidu_netdisk",
    "设置": "settings",
    "文件管理": "filemanager",
    "文件": "filemanager",
    "相机": "camera",
    "相册": "gallery",
    "时钟": "clock",
    "计算器": "calculator",
    "日历": "calendar",
    "天气": "weather",
    "浏览器": "browser",
    "软件商店": "appmarket",
    "应用商店": "appmarket",
    "淘宝": "taobao",
    "抖音": "douyin",
    "微博": "weibo",
    "哔哩哔哩": "bilibili",
    "B站": "bilibili",
}


def load_appdb() -> dict:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return data["apps"]


def find(app_key: str, appdb: dict | None = None) -> dict | None:
    """按 key、别名或中文 label 查一条。"""
    appdb = appdb or load_appdb()
    key = ALIASES.get(app_key, app_key).strip()
    if key in appdb:
        return {"key": key, **appdb[key]}
    lowered = key.lower()
    for k, v in appdb.items():
        if k.lower() == lowered or v.get("label") == app_key:
            return {"key": k, **v}
    return None


def resolve(entry: dict, appdb: dict | None = None) -> dict:
    """把一条用户配置解析成构建所需的完整描述。

    entry 支持三种写法：
      1. {"app": "wechat", "image": "raw/wx.jpg"}          查内置库
      2. {"image": "...", "package": "com.foo.bar"}        直接给包名
      3. {"image": "...", "packages": [...], "components": [...]}  完全手写
    entry 里的 label / drawable / packages / components 都会覆盖内置库的值。
    """
    appdb = appdb or load_appdb()
    base: dict = {}
    key = entry.get("app")
    if key:
        found = find(str(key), appdb)
        if not found:
            raise KeyError(
                f"内置库里没有这个 App：{key}\n"
                f"可用 `coloros-iconpack list-apps` 查看，或者改成直接写 package。"
            )
        base = found
    if "package" in entry:
        base["packages"] = [entry["package"]]
    for field in ("label", "drawable", "packages", "components"):
        if field in entry:
            base[field] = entry[field]

    if not base.get("packages"):
        raise KeyError(f"缺少包名：{entry}（需要 app 或 package 字段）")

    drawable = base.get("drawable") or _slug(base.get("label") or base["packages"][0])
    return {
        "key": base.get("key", ""),
        "label": base.get("label") or base["packages"][0],
        "drawable": drawable,
        "packages": list(base["packages"]),
        "components": list(base.get("components") or []),
    }


def _slug(name: str) -> str:
    """生成 aapt2 能接受的资源名：只允许小写字母、数字、下划线，不能数字开头。

    纯中文名（比如用户写了 "label": "微信"）会被全部过滤掉，退化成空串。
    早期版本直接兜底成 "icon"，结果是**两个中文 label 的图标会拿到同一个
    资源名，后一个静默覆盖前一个**（见 config 里的重复检查）。
    现在改成拼名字的短哈希：同样叫「微信」永远得到同一个名字（可复现），
    不同名字则不会撞车。
    """
    out = []
    for ch in name.lower():
        if ch.isalnum() and ch.isascii():
            out.append(ch)
        elif ch in (" ", "-", ".", "/", "_"):
            out.append("_")
    s = "".join(out).strip("_")
    if not s:
        s = "icon_" + hashlib.md5(name.strip().encode("utf-8")).hexdigest()[:6]
    if s[0].isdigit():
        s = "i_" + s
    return s
