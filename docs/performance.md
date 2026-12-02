# 性能：为什么用扫描线而不是逐像素 BFS

抠图是纯 Python 的像素级操作，很容易变成整个工具的性能瓶颈。
这一页记录实测数据和取舍，改这块之前先看一眼。

## 实测（Python 3.13 / Windows / Pillow 13）

同一台机器、同一组合成图，`process_image(bg="auto")` 单张耗时：

| 输入尺寸 | 旧实现（逐像素 BFS） | 现在 |
|---|---|---|
| 1080×2400 手机截图 | 6.9 s | **1.2 s** |
| 2000×2000 | 12.2 s | **1.9 s** |
| 3000×3000 | 25.4 s | **4.2 s** |

9 张手机截图全套从 ~62 秒降到 ~11 秒。这个提速没有改变任何输出：
用同一组真实素材跑改前改后，10 张成品 PNG 的 md5 **逐一相同**，
`process_report.json` 里每个字段也完全一致。

## 改了三处

### 1. 逐像素 BFS → 掩码 + 按行扫描线

旧实现每处理一个像素要 push 4 个邻居元组，每个邻居都要过一遍
`is_bg_like()`（解包 3 个通道再比较）。2000² 的图就是上千万次 Python 级操作。

现在是两段式：

1. `bg_mask()` 用 `Image.point()` + `ImageChops.multiply()` 把"这像素算不算背景色"
   算成一张二值图 —— 这一步全在 Pillow 的 C 代码里；
2. 只在二值图上做**按行扫描线填充**：一次吃掉整段连续背景，
   每个像素的 Python 操作从 ~4 次降到 ~1 次，而且只读 1 个字节（不碰 RGBA 元组）。

扫描线里用 `bytearray` 的原地置零兼作 `visited` 标记，省掉一个 w×h 的数组。

### 2. 背景判定只在缩略图上跑

`detect_bg_mode()` 为了判断黑底/白底，最多要试跑 3 次泛洪。这里要的只是一个
**比例**，不需要像素级结果 —— 所以 `_cleared_ratio()` 先把图缩到长边 320px 再算，
单次从几百毫秒降到 10ms 以内。

注意：**四角颜色判定仍然在全分辨率上做**。缩图会把"只有圆角外是黑色"这种
3% 面积的特征和图标本身混在一起，恰好是之前踩过的误判来源（见 `image.py`
里 `detect_bg_mode` 的注释）。

### 3. 内部镂空检测只记行段，不记像素

`remove_inner_holes()` 原来把每个连通块的**每个像素**都塞进 list，
2000² 的图既慢又吃内存。现在每个连通块只记 `(y, x1, x2)` 行段，
内存跟行数成正比；找下一个没访问的像素用 `bytearray.find(255)`，
让查找也落到 C 里。2000×2000 白底图从 8 秒降到 0.3 秒左右。

## 没有做的事

**没有引入 numpy。** 加上它大概还能再快 3~5 倍，但会把"只要 Pillow"这个
安装前提打破 —— 而按 192px 出图，1~2 秒/张本来就在可接受范围。
如果你想为批量处理几千张图做优化，这是第一个该考虑的方向。

**没有并行。** 图标之间互相独立，`concurrent.futures` 理论上能线性加速；
但 `build` 的总耗时里工具链调用（aapt2/zipalign/apksigner）占大头，
先优化这里收益不明显。

## 复现方法

```bash
python - <<'EOF'
import time
from PIL import Image, ImageDraw
from iconpack.image import process_image, ProcessOptions

for size in (1080, 2000, 3000):
    img = Image.new("RGB", (size, size), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([size//4, size//4, size*3//4, size*3//4], fill=(230, 60, 70))
    t = time.perf_counter()
    process_image(img, ProcessOptions(bg="auto"))
    print(f"{size}x{size}: {(time.perf_counter()-t)*1000:.0f} ms")
EOF
```
