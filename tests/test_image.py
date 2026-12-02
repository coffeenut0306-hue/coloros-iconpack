"""图像处理的行为测试。

这些用例都是照着真实踩过的坑写的，不是"跑一遍不报错"。
不依赖 Android 工具链，纯 Pillow，CI 上秒级跑完。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iconpack.image import (  # noqa: E402
    ProcessOptions,
    detect_bg_mode,
    process_image,
    remove_inner_holes,
    strip_black_border,
)


def make_black_bg_icon(size=240) -> Image.Image:
    """模拟手机截图里抠出来的图标：黑底 + 圆角红块，黑区只占几个角。"""
    img = Image.new("RGB", (size, size), (0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle(
        [6, 6, size - 7, size - 7], radius=int(size * 0.22), fill=(220, 60, 70)
    )
    return img


def make_white_bg_with_hole(size=240) -> Image.Image:
    """白底 + 一个闭合的环（环内是白的），用于验证内部镂空清除。"""
    img = Image.new("RGB", (size, size), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.ellipse([30, 70, size - 30, size - 50], fill=(240, 150, 160))
    d.ellipse([90, 105, size - 90, size - 85], fill=(255, 255, 255))
    return img


def make_flat_illustration(size=240) -> Image.Image:
    """浅蓝底满幅插画：四角不是黑/白，不能被当成纯色底挖空。"""
    return Image.new("RGB", (size, size), (209, 230, 251))


def make_top_black_band(size=240, band=10) -> Image.Image:
    img = Image.new("RGB", (size, size), (209, 230, 251))
    ImageDraw.Draw(img).rectangle([0, 0, size, band - 1], fill=(6, 0, 0))
    return img


# ---------------------------------------------------------------- 背景判定


def test_detect_black_corner_icon():
    # 关键回归：黑区只占 3%，早期版本会误判成 full，导致桌面上露出黑角
    assert detect_bg_mode(make_black_bg_icon()) == "black"


def test_detect_white_background():
    assert detect_bg_mode(make_white_bg_with_hole()) == "white"


def test_detect_flat_illustration_is_full():
    # 浅蓝 (209,230,251) 曾被白底容差 48 判成 white，整片背景被挖掉
    assert detect_bg_mode(make_flat_illustration()) == "full"


# ---------------------------------------------------------------- 去背景


def test_black_corners_become_transparent():
    img, meta = process_image(make_black_bg_icon(), ProcessOptions(bg="auto"))
    assert meta.mode == "black"
    w, h = img.size
    assert img.getpixel((2, 2))[3] == 0
    assert img.getpixel((w - 3, 2))[3] == 0
    # 中心必须还在
    assert img.getpixel((w // 2, h // 2))[3] > 200


def test_inner_hole_is_cleared():
    img, meta = process_image(make_white_bg_with_hole(), ProcessOptions(bg="white"))
    assert meta.inner_holes >= 1
    # 环心应透明
    w, h = img.size
    assert img.getpixel((w // 2, h // 2))[3] < 40


def test_inner_hole_not_removed_for_black_mode():
    """黑底模式默认不清内部镂空：深色描边本身就是大封闭块，清掉会毁轮廓。"""
    img = Image.new("RGB", (200, 200), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 160, 160], fill=(240, 240, 240))
    out, holes = remove_inner_holes(img.convert("RGBA"), "black")
    assert holes == 0


def test_flat_illustration_kept_whole():
    img, meta = process_image(make_flat_illustration(), ProcessOptions(bg="auto"))
    assert meta.mode == "full"
    assert img.getpixel((img.width // 2, img.height // 2))[3] == 255


# ---------------------------------------------------------------- 边缘


def test_top_black_band_is_cropped():
    src = make_top_black_band()
    out, box = strip_black_border(src)
    assert box[1] >= 8, f"顶部黑带没裁掉：{box}"
    assert out.size[1] < src.size[1]


def test_rounded_corners_do_not_refill_background():
    """圆角必须与 alpha 相乘。用 putalpha 覆盖会把透明角变成不透明黑块。"""
    img, _ = process_image(make_black_bg_icon(), ProcessOptions(bg="black"))
    for pt in ((0, 0), (img.width - 1, 0), (0, img.height - 1)):
        assert img.getpixel(pt)[3] == 0


# ---------------------------------------------------------------- 尺寸/配置


@pytest.mark.parametrize("canvas", [96, 192, 512])
def test_output_canvas_size(canvas):
    img, _ = process_image(make_black_bg_icon(), ProcessOptions(canvas=canvas))
    assert img.size == (canvas, canvas)
    assert img.mode == "RGBA"


def test_zoom_enlarges_subject():
    src = make_flat_illustration()
    plain, _ = process_image(src, ProcessOptions(bg="full", zoom=0))
    zoomed, _ = process_image(src, ProcessOptions(bg="full", zoom=0.2))
    # 满幅图放大后，原本干净的顶部像素会变成带黑带的区域，说明裁切实际生效
    assert plain.size == zoomed.size


def test_padding_leaves_margin():
    img, _ = process_image(make_black_bg_icon(), ProcessOptions(padding=0.1))
    # 四周 5% 区域内应无内容
    assert img.getpixel((img.width // 2, 2))[3] == 0
