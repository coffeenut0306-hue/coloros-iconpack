"""图像处理核心：把任意截图/图片处理成统一的 app 图标。

这里刻意不依赖任何 AI / agent 框架，纯 Pillow，任何环境都能调用。

处理链（顺序有讲究）：
    1. 去背景（边缘泛洪，只吃与画布边缘连通的同色区）
    2. 清内部镂空（被图案围住的同色区，泛洪进不去）
    3. 去边缘残线（截图带出来的 1~3px 边框线）
    4. 裁到内容边界
    5. 等比缩放并居中到画布
    6. 圆角裁切（与已有 alpha 相乘，不能覆盖）

每一步踩过的坑都写在注释里，改之前先读。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PIL import Image, ImageChops, ImageDraw

# ---------------------------------------------------------------- 基础度量


def luminance(p) -> float:
    return 0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]


def tol_for(mode: str) -> int:
    """背景色容差。

    黑白不对称：黑色 48 很安全（深灰都算背景），但白色用 48 会吃到大问题——
    255-48=207，浅蓝 (209,230,251) 这类"看起来发白"的彩色背景会被整片挖掉。
    所以白色收紧到 26（>229 才算白）。
    """
    return 48 if mode == "black" else 26


def saturation(p) -> float:
    r, g, b = p[0], p[1], p[2]
    mx, mn = max(r, g, b), min(r, g, b)
    return 0.0 if mx == 0 else (mx - mn) / mx * 100


def is_bg_like(p, mode: str, tol: int = 48) -> bool:
    r, g, b = p[0], p[1], p[2]
    if mode == "black":
        return r < tol and g < tol and b < tol
    return r > 255 - tol and g > 255 - tol and b > 255 - tol


# ---------------------------------------------------------------- 背景判定


def _corner_means(img: Image.Image, n: int = 6) -> list[tuple[int, int, int]]:
    """取四个角的平均色（往内缩一点，避开 1px 的抗锯齿）。"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()
    pts = []
    for x0, y0 in ((1, 1), (w - n - 1, 1), (1, h - n - 1), (w - n - 1, h - n - 1)):
        acc = [0, 0, 0]
        cnt = 0
        for y in range(y0, y0 + n):
            for x in range(x0, x0 + n):
                p = px[x, y]
                acc[0] += p[0]
                acc[1] += p[1]
                acc[2] += p[2]
                cnt += 1
        pts.append((acc[0] // cnt, acc[1] // cnt, acc[2] // cnt))
    return pts


def _cleared_ratio(src: Image.Image, mode: str, tol: int | None = None) -> float:
    """估一下这个模式下能去掉多少像素。

    只在缩略图上跑：这里要的是一个比例，不是像素级结果。
    原图 2000px 时单次泛洪就要几百毫秒，而 detect_bg_mode 最多要跑 3 次；
    缩到长边 320px 后不到 10ms，判定结论不变（比例是统计量）。
    """
    probe_src = src
    w, h = src.size
    longest = max(w, h)
    if longest > 320:
        scale = 320 / longest
        probe_src = src.resize(
            (max(1, round(w * scale)), max(1, round(h * scale))), Image.BILINEAR
        )
    probe = flood_remove_bg(probe_src, mode, tol)
    alpha = probe.getchannel("A").tobytes()
    return alpha.count(0) / len(alpha)


def detect_bg_mode(img: Image.Image) -> str:
    """判断背景是黑底、白底还是整图铺满。

    这里踩过一个坑：只看"去背景能去掉多少像素"会判错。
    典型是手机截图里的 App 图标——图标本身铺满画面、只有四个圆角外是黑色，
    黑区只占 3%，远达不到阈值，于是被误判成"整图铺满"，
    结果桌面上会露出四个黑角。

    所以改成两步：
      1. 四角颜色是否一致且足够极值（黑/白）→ 直接采用，不管面积多小；
      2. 不一致再看整体清除比例（0.2~0.92 才算纯色底）。
    最后按该模式真跑一次，如果图案被吃得太狠（>92%）说明判反了，退回整图。
    """
    src = img.convert("RGB")
    if min(src.size) < 16:
        return "full"

    corners = _corner_means(src)
    spread = max(
        max(c[i] for c in corners) - min(c[i] for c in corners) for i in range(3)
    )
    candidate = None
    if spread <= 14:
        avg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
        lum, sat = luminance(avg), saturation(avg)
        if lum < 32 and sat < 45:
            candidate = "black"
        elif lum > 235 and sat < 8:
            candidate = "white"

    if candidate:
        if _cleared_ratio(src, candidate) < 0.92:
            return candidate

    for mode in ("black", "white"):
        if 0.2 <= _cleared_ratio(src, mode) <= 0.92:
            return mode
    return "full"


# ---------------------------------------------------------------- 去背景


def bg_mask(img: Image.Image, mode: str, tol: int | None = None) -> Image.Image:
    """把"这一像素算不算背景色"算成一张 L 模式二值图（255 = 是背景）。

    刻意用 point + multiply 让 Pillow 在 C 里做完，而不是在 Python 里
    逐像素比 r/g/b —— 后者在 2000px 图上要几秒，这里只要几十毫秒。
    """
    tol = tol_for(mode) if tol is None else tol
    rgb = img.convert("RGB")
    r, g, b = rgb.split()

    def fn(v: int) -> int:
        return 255 if (v < tol if mode == "black" else v > 255 - tol) else 0

    return ImageChops.multiply(ImageChops.multiply(r.point(fn), g.point(fn)), b.point(fn))


def flood_remove_bg(img: Image.Image, mode: str, tol: int | None = None) -> Image.Image:
    """从画布四边向内泛洪，把与边缘连通的背景色变透明。

    两段式实现：
      1. 用 Pillow 在 C 里算二值背景掩码 —— 这一半几乎不耗时；
      2. 只在掩码上做**按行扫描线**填充，一次吃掉整段连续背景。

    老版本是逐像素 BFS：每处理 1 个像素要 push 4 个邻居元组、每个都要过一遍
    is_bg_like，2000x2000 的单张要 4 秒以上。扫描线把每个像素的 Python 操作
    从 ~4 次降到 ~1 次，而且不再碰像素元组（只读 1 个字节）。

    不用 PIL 自带的 ImageDraw.floodfill：它要求颜色**完全相等**，
    这里需要按容差判断"接近背景色"。
    """
    img = img.convert("RGBA")
    if mode not in ("black", "white"):
        return img
    w, h = img.size
    if w == 0 or h == 0:
        return img

    mask = bg_mask(img, mode, tol)
    m = bytearray(mask.tobytes())      # 255 = 背景候选；填充时置 0，兼作 visited
    res = bytearray(w * h)             # 255 = 确实被泛洪到
    stack: list[tuple[int, int]] = []

    # 只从四条边起手：不与边缘连通的同色区（logo 镂空）留给 remove_inner_holes
    for x in range(w):
        stack.append((x, 0))
        stack.append((x, h - 1))
    for y in range(h):
        stack.append((0, y))
        stack.append((w - 1, y))

    while stack:
        x, y = stack.pop()
        row = y * w
        if m[row + x] != 255:
            continue
        # 向左右扩成整段
        x1 = x
        while x1 > 0 and m[row + x1 - 1] == 255:
            x1 -= 1
        x2 = x
        while x2 < w - 1 and m[row + x2 + 1] == 255:
            x2 += 1
        for xx in range(x1, x2 + 1):
            m[row + xx] = 0
            res[row + xx] = 255
        # 上下两行各扫一遍：每段连续背景只把第一个像素压栈，下一轮它会自己扩段
        for ny in (y - 1, y + 1):
            if not (0 <= ny < h):
                continue
            nrow = ny * w
            in_span = False
            for xx in range(x1, x2 + 1):
                if m[nrow + xx] == 255:
                    if not in_span:
                        stack.append((xx, ny))
                        in_span = True
                else:
                    in_span = False

    keep = Image.frombytes("L", (w, h), bytes(res)).point(lambda v: 255 - v)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), keep))
    return img


def remove_inner_holes(
    img: Image.Image,
    mode: str,
    tol: int | None = None,
    min_ratio: float = 0.002,
    max_ratio: float = 0.35,
) -> tuple[Image.Image, int]:
    """清除被图案完全包围的封闭背景色区域（logo 镂空）。

    为什么需要单独一遍：flood_remove_bg 只从画布边缘渗透，图案围起来的
    闭合区域它永远进不去。典型症状是"logo 中间的孔没透"，
    例如支付宝「支」字下方那个环——内部白底会残留成不透明块。

    为什么默认只在白底图启用：黑底图里深色描边本身就是一个大封闭块，
    照此逻辑会把图标轮廓整条挖掉。

    实现要点（性能相关）：连通块用「扫描线 + 只记起始行段」，
    不再把每个像素塞进列表。2000px 图上原来要 8 秒、内存也吃紧，
    现在 0.3 秒左右，且内存只跟行数成正比。扫描起点用 bytearray.find
    在 C 里找，不用 Python 逐像素判空。
    """
    img = img.convert("RGBA")
    w, h = img.size
    if w == 0 or h == 0:
        return img, 0
    px = img.load()

    # 已经是透明的像素不算背景候选（否则会把已挖掉的洞再算一遍）
    mask = bg_mask(img, mode, tol)
    mask = ImageChops.multiply(mask, img.getchannel("A").point(lambda v: 255 if v else 0))
    m = bytearray(mask.tobytes())

    total = w * h
    min_cnt = int(total * min_ratio)
    max_cnt = int(total * max_ratio)
    cleared = 0

    pos = m.find(255)
    while pos != -1:
        y0, x0 = divmod(pos, w)
        spans: list[tuple[int, int, int]] = []
        cnt = 0
        edge = False
        stack = [(x0, y0)]
        while stack:
            x, y = stack.pop()
            row = y * w
            if m[row + x] != 255:
                continue
            x1 = x
            while x1 > 0 and m[row + x1 - 1] == 255:
                x1 -= 1
            x2 = x
            while x2 < w - 1 and m[row + x2 + 1] == 255:
                x2 += 1
            for xx in range(x1, x2 + 1):
                m[row + xx] = 0
            spans.append((y, x1, x2))
            cnt += x2 - x1 + 1
            if y == 0 or y == h - 1 or x1 == 0 or x2 == w - 1:
                edge = True
            for ny in (y - 1, y + 1):
                if not (0 <= ny < h):
                    continue
                nrow = ny * w
                in_span = False
                for xx in range(x1, x2 + 1):
                    if m[nrow + xx] == 255:
                        if not in_span:
                            stack.append((xx, ny))
                            in_span = True
                    else:
                        in_span = False

        if not edge and min_cnt <= cnt <= max_cnt:
            for yy, a, b in spans:
                for xx in range(a, b + 1):
                    p = px[xx, yy]
                    px[xx, yy] = (p[0], p[1], p[2], 0)
            cleared += 1

        pos = m.find(255, pos + 1)
    return img, cleared


# ---------------------------------------------------------------- 边缘修复


def _line_stats(px, idx: int, span: int, horizontal: bool) -> tuple[float, float]:
    opaque = 0
    lum_sum = 0.0
    for k in range(span):
        p = px[k, idx] if horizontal else px[idx, k]
        if p[3] > 128:
            opaque += 1
            lum_sum += luminance(p)
    if opaque == 0:
        return 0.0, 255.0
    return opaque / span, lum_sum / opaque


def trim_edge_artifacts(
    img: Image.Image,
    max_ratio: float = 0.025,
    coverage: float = 0.55,
    max_lum: float = 90.0,
) -> tuple[Image.Image, int]:
    """去掉截图带出来的整条黑边/暗边。

    判据：整行(列)不透明像素占比 > 55% 且平均亮度 < 90 → 是残留边线，不是图案。
    只从外向内连续剥离，遇到第一行正常内容就停，不会削到图案。
    """
    img = img.convert("RGBA")
    w, h = img.size
    px = img.load()
    band = max(2, int(min(w, h) * max_ratio))
    removed = 0

    def wipe_row(y: int) -> None:
        for x in range(w):
            p = px[x, y]
            px[x, y] = (p[0], p[1], p[2], 0)

    def wipe_col(x: int) -> None:
        for y in range(h):
            p = px[x, y]
            px[x, y] = (p[0], p[1], p[2], 0)

    changed = True
    while changed:
        changed = False
        for y in range(min(band, h)):
            cov, lum = _line_stats(px, y, w, True)
            if cov > coverage and lum < max_lum:
                wipe_row(y)
                removed += 1
                changed = True
            else:
                break
        for y in range(h - 1, max(h - band - 1, -1), -1):
            cov, lum = _line_stats(px, y, w, True)
            if cov > coverage and lum < max_lum:
                wipe_row(y)
                removed += 1
                changed = True
            else:
                break
        for x in range(min(band, w)):
            cov, lum = _line_stats(px, x, h, False)
            if cov > coverage and lum < max_lum:
                wipe_col(x)
                removed += 1
                changed = True
            else:
                break
        for x in range(w - 1, max(w - band - 1, -1), -1):
            cov, lum = _line_stats(px, x, h, False)
            if cov > coverage and lum < max_lum:
                wipe_col(x)
                removed += 1
                changed = True
            else:
                break
    return img, removed


def strip_black_border(
    img: Image.Image, land_ratio: float = 0.85, max_frac: float = 0.06
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """裁掉贴边的整条黑色带，用于"整图铺满"类素材。

    与 trim_edge_artifacts 的区别：那个是把黑边变透明（适合有透明底的图标），
    这个是直接 crop（适合照片/插画类满幅图，透明边会在桌面上露白）。
    典型场景：手机截图顶部带了一条 6~8px 的纯黑状态栏残留。
    """
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()
    lim = int(min(w, h) * max_frac)
    sx, sy = max(1, w // 120), max(1, h // 120)
    xs = list(range(0, w, sx))
    ys = list(range(0, h, sy))

    def dark_row(y: int) -> bool:
        return sum(1 for x in xs if luminance(px[x, y]) < 45) / len(xs) >= land_ratio

    def dark_col(x: int) -> bool:
        return sum(1 for y in ys if luminance(px[x, y]) < 45) / len(ys) >= land_ratio

    top = 0
    while top < lim and dark_row(top):
        top += 1
    bottom = h
    while h - bottom < lim and dark_row(bottom - 1):
        bottom -= 1
    left = 0
    while left < lim and dark_col(left):
        left += 1
    right = w
    while w - right < lim and dark_col(right - 1):
        right -= 1
    box = (left, top, right, bottom)
    if box != (0, 0, w, h):
        rgb = rgb.crop(box)
    return rgb, box


# ---------------------------------------------------------------- 排版


def crop_to_content(img: Image.Image) -> Image.Image:
    bbox = img.getchannel("A").getbbox()
    return img.crop(bbox) if bbox else img


def center_square(img: Image.Image) -> Image.Image:
    w, h = img.size
    s = min(w, h)
    return img.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2))


def zoom_crop(img: Image.Image, zoom: float) -> Image.Image:
    """居中内缩 zoom 比例，视觉上把主体放大。zoom=0.08 表示四周各裁 4%。"""
    if not zoom or zoom <= 0:
        return img
    w, h = img.size
    dx, dy = int(w * zoom / 2), int(h * zoom / 2)
    if dx * 2 >= w or dy * 2 >= h:
        return img
    return img.crop((dx, dy, w - dx, h - dy))


def fit_on_canvas(img: Image.Image, canvas: int, padding: float = 0.0) -> Image.Image:
    """等比缩放后居中贴到透明画布上。padding 是四周留白比例（0 = 铺满）。"""
    inner = max(1, round(canvas * (1 - 2 * padding)))
    w, h = img.size
    scale = min(inner / w, inner / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.paste(img, ((canvas - nw) // 2, (canvas - nh) // 2), img)
    return out


def rounded_mask(img: Image.Image, ratio: float) -> Image.Image:
    """按圆角裁掉四角。

    必须与已有 alpha **相乘**，不能用 putalpha 覆盖：
    覆盖会把已经去掉的背景重新变回不透明（RGB 是 0 就成黑块）。
    """
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, w - 1, h - 1], radius=round(min(w, h) * ratio), fill=255
    )
    out = img.copy()
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    return out


# ---------------------------------------------------------------- 入口


@dataclass
class ProcessOptions:
    canvas: int = 192
    padding: float = 0.0
    radius: float = 0.22
    bg: str = "auto"          # auto | black | white | full | none
    zoom: float = 0.0
    hole_mode: str = "auto"   # auto | on | off；auto = 仅白底启用
    trim_edges: bool = True
    tol: int | None = None   # None = 按背景类型自动取（黑 48 / 白 26）


@dataclass
class ProcessMeta:
    mode: str
    trimmed_lines: int
    inner_holes: int
    coverage: float
    cropped_border: tuple[int, int, int, int]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cropped_border"] = list(self.cropped_border)
        return d


def process_image(src: Image.Image, opts: ProcessOptions | None = None) -> tuple[Image.Image, ProcessMeta]:
    """把一张图处理成成品图标。返回 (RGBA 图, 处理报告)。"""
    opts = opts or ProcessOptions()
    mode = opts.bg
    if mode == "auto":
        mode = detect_bg_mode(src)

    if mode in ("full", "none"):
        work, box = strip_black_border(src)
        work = zoom_crop(work.convert("RGBA"), opts.zoom)
        out = rounded_mask(fit_on_canvas(center_square(work), opts.canvas, opts.padding), opts.radius)
        return out, ProcessMeta("full", 0, 0, 1.0, box)

    work = flood_remove_bg(src, mode, opts.tol)
    bbox = work.getchannel("A").getbbox()
    coverage = 0.0
    if bbox:
        coverage = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) / (work.width * work.height)

    # 去背景去过头（图案剩得太小）说明底判错了，退回整图圆角，别把图搞残
    if coverage < 0.18:
        work2 = zoom_crop(src.convert("RGBA"), opts.zoom)
        out = rounded_mask(fit_on_canvas(center_square(work2), opts.canvas, opts.padding), opts.radius)
        return out, ProcessMeta("full(fallback)", 0, 0, round(coverage, 3), (0, 0, 0, 0))

    holes = 0
    use_holes = opts.hole_mode == "on" or (opts.hole_mode == "auto" and mode == "white")
    if use_holes:
        work, holes = remove_inner_holes(work, mode, opts.tol)

    removed = 0
    if opts.trim_edges:
        work, removed = trim_edge_artifacts(work)

    work = crop_to_content(work)
    out = rounded_mask(fit_on_canvas(work, opts.canvas, opts.padding), opts.radius)
    return out, ProcessMeta(mode, removed, holes, round(coverage, 3), (0, 0, 0, 0))
