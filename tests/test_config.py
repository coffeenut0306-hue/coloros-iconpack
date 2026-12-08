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


def test_init_generates_unique_package(tmp_path):
    """默认包名必须随目录变，否则两个人（或两份工作区）会撞成签名冲突。

    这里直接读 json，不走 config.load：刚 init 的工作区还没有图片，
    load 会因为"图片不存在"报错，那是另一条（正确的）检查。
    """
    import json

    a = tmp_path / "pack-a"
    b = tmp_path / "pack-b"
    pa = config.init_workspace(a, "A")
    pb = config.init_workspace(b, "B")
    pkg_a = json.loads(pa.read_text(encoding="utf-8"))["package"]
    pkg_b = json.loads(pb.read_text(encoding="utf-8"))["package"]
    assert pkg_a != pkg_b
    assert pkg_a.startswith("com.packa.iconpack.")
    assert pa.is_file() and pb.is_file()


def test_init_package_is_stable_for_same_dir(tmp_path):
    a = tmp_path / "same"
    a.mkdir()
    assert config.default_package(a) == config.default_package(a)


def test_missing_package_rejected():
    with pytest.raises(config.ConfigError) as e:
        config.validate({"icons": [{"app": "wechat"}]})
    assert "package" in str(e.value)


def test_string_version_code_is_coerced(tmp_path):
    img = _touch(tmp_path, "a.png")
    cfg = config.validate(
        {"package": "com.a.b", "version_code": "7", "icons": [{"app": "wechat", "image": img}]},
        tmp_path,
    )
    assert cfg["version_code"] == 7


@pytest.mark.parametrize("vc", ["abc", 0, -3, 1.5, True])
def test_bad_version_code_rejected(vc):
    """version_code 非法时要在校验阶段说清楚，而不是丢给 aapt2 报原始错误。"""
    with pytest.raises(config.ConfigError):
        config.validate({"package": "com.a.b", "version_code": vc, "icons": [{"app": "wechat"}]})


def test_version_name_cannot_inject_attributes(tmp_path):
    """version_name 会原样进 manifest，带引号能把后面的属性顶掉。"""
    img = _touch(tmp_path, "a.png")
    with pytest.raises(config.ConfigError) as e:
        config.validate(
            {"package": "com.a.b", "version_name": '1.4" extra="x',
             "icons": [{"app": "wechat", "image": img}]},
            tmp_path,
        )
    assert "version_name" in str(e.value)


@pytest.mark.parametrize("name", ["我的/图标包", "../逃逸", 'x"y', "a:b", "a<b"])
def test_bad_app_name_rejected(name, tmp_path):
    """app_name 会被当作 APK 文件名：/ 会多建目录，../ 会写到工作区外。"""
    img = _touch(tmp_path, "a.png")
    with pytest.raises(config.ConfigError):
        config.validate(
            {"package": "com.a.b", "app_name": name, "icons": [{"app": "wechat", "image": img}]},
            tmp_path,
        )


def test_app_name_with_ampersand_is_allowed(tmp_path):
    """& 出现在 app_name 里是合法的：进 strings.xml 时会被转义，文件名也允许。"""
    img = _touch(tmp_path, "a.png")
    cfg = config.validate(
        {"package": "com.a.b", "app_name": "A&B 图标", "icons": [{"app": "wechat", "image": img}]},
        tmp_path,
    )
    assert cfg["app_name"] == "A&B 图标"


def test_set_version_code_keeps_other_fields(tmp_path):
    img = _touch(tmp_path, "a.png")
    ws = tmp_path / "ws"
    (ws / "raw").mkdir(parents=True)
    (ws / "raw" / "a.png").write_bytes(b"x")
    config.save(ws, {"package": "com.a.b", "app_name": "P", "icons": [{"app": "wechat", "image": "raw/a.png"}]})
    config.set_version_code(ws, 9)
    raw = __import__("json").loads((ws / "iconpack.json").read_text(encoding="utf-8"))
    assert raw["version_code"] == 9
    assert raw["app_name"] == "P"
    assert "_comment" not in raw
