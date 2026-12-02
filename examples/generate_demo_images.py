"""生成示例素材（纯合成图形，无版权问题）。

用来快速体验/CI 冒烟测试：不依赖任何真实 App 图标。
    python examples/generate_demo_images.py examples/demo/raw
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw


def black_bg_rounded(path: Path) -> None:
    """典型的截图裁剪：黑底 + 圆角色块，黑区只在四角。"""
    size = 320
    img = Image.new("RGB", (size, size), (0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle(
        [8, 8, size - 9, size - 9], radius=70, fill=(66, 133, 244)
    )
    img.save(path)


def white_bg_outline(path: Path) -> None:
    """白底 + 带闭合空心的图形，验证内部镂空清除。"""
    size = 320
    img = Image.new("RGB", (size, size), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.ellipse([40, 60, size - 40, size - 60], fill=(230, 90, 100))
    d.ellipse([110, 130, size - 110, size - 130], fill=(255, 255, 255))
    img.save(path)


def full_bleed_with_band(path: Path) -> None:
    """满幅插画 + 顶部截图画出来的黑带，验证 strip_black_border。"""
    size = 320
    img = Image.new("RGB", (size, size), (209, 230, 251))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, size, 9], fill=(6, 0, 0))
    d.ellipse([90, 110, size - 60, size - 40], fill=(150, 120, 220))
    d.ellipse([120, 140, 160, 180], fill=(255, 255, 255))
    img.save(path)


def black_bg_line_art(path: Path) -> None:
    """黑底 + 亮色细描边图形（最容易在去底时被误伤的一类）。"""
    size = 320
    img = Image.new("RGB", (size, size), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([60, 60, size - 60, size - 60], radius=30, outline=(250, 200, 80), width=14)
    d.line([90, size // 2, size - 90, size // 2], fill=(250, 200, 80), width=12)
    img.save(path)


def main(out_dir: str) -> int:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    black_bg_rounded(d / "demo_black.jpg")
    white_bg_outline(d / "demo_white.jpg")
    full_bleed_with_band(d / "demo_full.jpg")
    black_bg_line_art(d / "demo_line.jpg")
    print(f"已生成 4 张示例图 → {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "examples/demo/raw"))
