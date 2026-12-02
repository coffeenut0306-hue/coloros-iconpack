"""生成 README 首屏的 before/after 对比图。

用的是 examples/demo 下合成出来的素材（不是任何真实 App 的图标），
所以这张图可以随仓库一起公开分发，也不会有商标问题。

    python examples/make_preview.py
    → docs/images/preview.png
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from iconpack.image import ProcessOptions, process_image  # noqa: E402

CELL = 260
GUTTER = 14
DARK = (44, 44, 52)      # 成品统一放深底：透明镂空一眼能看出是不是真透明
LIGHT = (232, 232, 238)  # 原图放浅底：黑底截图的黑区才看得出来
BG = (252, 252, 253)

# 只放这三张：黑底抠图 / 白底抠图+镂空 / 满幅裁黑边，各代表一种典型场景。
# 故意不放 examples/demo/raw/demo_line.jpg（黑底线稿）：黑底模式下闭合区域
# 按设计不挖，成品会是一个黑方块，放进首屏容易被误读成"没处理干净"。
CASES = ["demo_black", "demo_white", "demo_full"]


def contain(img: Image.Image, box: int, pad: int = 18) -> Image.Image:
    inner = box - pad * 2
    w, h = img.size
    scale = min(inner / w, inner / h)
    return img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)


def main() -> int:
    raw_dir = ROOT / "examples" / "demo" / "raw"
    out_dir = ROOT / "docs" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)

    cols = len(CASES)
    width = cols * CELL
    height = CELL * 2 + GUTTER
    sheet = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(sheet)

    for i, name in enumerate(CASES):
        x0 = i * CELL
        src = Image.open(raw_dir / f"{name}.jpg").convert("RGBA")
        out, _ = process_image(src, ProcessOptions(bg="auto", zoom=0.0))

        # 上半：原图，铺浅底，保留它本来的黑底/白底/黑边
        draw.rectangle([x0, 0, x0 + CELL - 1, CELL - 1], fill=LIGHT)
        thumb = contain(src, CELL, pad=26)
        sheet.paste(thumb, (x0 + (CELL - thumb.width) // 2, (CELL - thumb.height) // 2), thumb)

        # 下半：成品，统一深底（深浅交替会让"浅底上的洞"看起来像没挖）
        draw.rectangle([x0, CELL + GUTTER, x0 + CELL - 1, height - 1], fill=DARK)
        icon = contain(out, CELL, pad=30)
        sheet.paste(
            icon,
            (x0 + (CELL - icon.width) // 2, CELL + GUTTER + (CELL - icon.height) // 2),
            icon,
        )

    out_path = out_dir / "preview.png"
    sheet.save(out_path, optimize=True)
    print(f"{out_path}  {out_path.stat().st_size:,} 字节  {sheet.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
