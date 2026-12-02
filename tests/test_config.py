"""配置校验与应用库的行为测试。

覆盖的都是"静默出错"型问题：不报错、但产物是错的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iconpack import appdb, config  # noqa: E402


def _touch(ws: Path, name: str) -> str:
    p = ws / name
    p.write_bytes(b"x")
    return name


def test_two_apps_with_same_drawable_are_rejected(tmp_path):
    """两个图标解析出同一个资源名时必须报错，而不是静默覆盖。"""
    img = _touch(tmp_path, "a.png")
    cfg = {
        "package": "com.test.pack",
        "icons": [
            {"app": "wechat", "image": img},
            {"app": "wechat", "image": img},
        ],
    }
    with pytest.raises(config.ConfigError) as e:
        config.validate(cfg, tmp_path)
    assert "同一个资源名" in str(e.value)


def test_explicit_drawable_resolves_collision(tmp_path):
    img = _touch(tmp_path, "a.png")
    cfg = {
        "package": "com.test.pack",
        "icons": [
            {"app": "wechat", "image": img},
            {"app": "wechat", "image": img, "drawable": "wechat_2"},
        ],
    }
    out = config.validate(cfg, tmp_path)
    assert len(out["icons"]) == 2


def test_chinese_labels_get_distinct_drawables(tmp_path):
    """纯中文 label 曾被 _slug 全部压成 'icon'，导致互相覆盖。"""
    img = _touch(tmp_path, "a.png")
    cfg = {
        "package": "com.test.pack",
        "icons": [
            {"image": img, "package": "com.a.one", "label": "微信"},
            {"image": img, "package": "com.b.two", "label": "支付宝"},
        ],
    }
    out = config.validate(cfg, tmp_path)
    d1 = appdb.resolve(out["icons"][0])["drawable"]
    d2 = appdb.resolve(out["icons"][1])["drawable"]
    assert d1 != d2
    assert d1.isascii() and d2.isascii()


def test_slug_is_stable_for_same_name():
    assert appdb._slug("微信") == appdb._slug("微信")
    assert appdb._slug("微信") != appdb._slug("小红书")


def test_unknown_app_key_is_config_error(tmp_path):
    img = _touch(tmp_path, "a.png")
    cfg = {"package": "com.test.pack", "icons": [{"app": "不存在的app", "image": img}]}
    with pytest.raises(config.ConfigError):
        config.validate(cfg, tmp_path)


def test_missing_image_reported(tmp_path):
    cfg = {"package": "com.test.pack", "icons": [{"app": "wechat", "image": "nope.png"}]}
    with pytest.raises(config.ConfigError) as e:
        config.validate(cfg, tmp_path)
    assert "图片不存在" in str(e.value)


def test_bad_package_rejected():
    with pytest.raises(config.ConfigError):
        config.validate({"package": "nodots", "icons": [{"app": "wechat"}]})


def test_unknown_bg_rejected():
    with pytest.raises(config.ConfigError) as e:
        config.validate(
            {"package": "com.a.b", "icons": [{"app": "wechat", "image": "x.png", "bg": "red"}]}
        )
    assert "bg" in str(e.value)
