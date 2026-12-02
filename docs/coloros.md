# ColorOS / OPPO 上的具体细节

这份文档记录的是"为什么这么写"，都是实机踩出来的。改代码前先看这里。

## 1. 桌面「电话」图标挂在通讯录上

最容易做错的一条。

ColorOS 桌面上的「电话」图标，`PackageManager` 解析出来是：

```
com.android.contacts / com.android.contacts.activities.DialtactsActivity
```

而 `com.android.phone` 是**通信服务**（TelephonyService 那套），它没有 launcher 图标。
所以把电话图标映射到 `com.android.phone` **完全没有效果**——系统里根本没有这个桌面项。

内置库 `phone` 条目同时覆盖了三组：

```json
"packages": ["com.android.contacts", "com.coloros.contacts", "com.oplus.contacts"],
"components": ["com.android.contacts/com.android.contacts.activities.DialtactsActivity"]
```

其他同类的坑：

| App | 别搞混 |
|---|---|
| 文件管理 | `com.coloros.filemanager` / `com.oppo.filemanager` / `com.oneplus.filemanager` 三个都在不同机型上出现过 |
| 天气 | `com.coloros.weather2`（新）/ `com.coloros.weather`（旧） |
| 相册 / 相机 / 时钟 | `com.coloros.*` 与 `com.oplus.*` 并存，ColorOS 12 之后逐步迁移到 oplus |

## 2. 只走 APK 这条路

入口只有一个：桌面**双指捏合 → 图标**。不经过商店、不需要任何账号，装上就能用，
只是少数启动器可能不识别。

## 3. 图像处理的五个坑

### 3.1 截图带出来的边缘线

手机截图里的图标，四周或顶部常有一条 1~3px 的纯黑/纯白线（状态栏、截图边框）。
它比图案本体更靠外，会被"按透明像素外边界裁切"当成内容——结果图案变小、还留着黑边。

`trim_edge_artifacts()`：整行/列不透明像素占比 > 55% 且平均亮度 < 90 → 判为残留线并清除。

### 3.2 满幅插画顶部的整条黑带

和 3.1 不同：这类图是"照片/插画铺满画面"，黑带是实心的，而且图案贴着边缘。
不能把它变透明（会在桌面上露白），必须 **crop 掉**。

`strip_black_border()`：连续 ≥85% 采样点亮度 < 45 的贴边行/列，最多裁 min(w,h) 的 6%。

### 3.3 闭合区域泛洪进不去

去背景用的是从画布四边向内泛洪。被图案围起来的**闭合区域**它永远进不去，
于是 logo 中间的孔会残留成不透明的白/黑块（典型：支付宝「支」字下方那个环）。

`remove_inner_holes()`：找出所有与画布边缘不连通的同色连通块，面积 0.2%~35% 的清掉。

**只对白底启用。** 黑底图里深色描边本身就是一个大封闭块，照此逻辑会把图标轮廓整条挖掉。

### 3.4 黑色和白色的容差不对称

黑色用 48 很安全（深灰都算背景）。
白色用 48 会出事：`255-48=207`，浅蓝 `(209,230,251)` 这种"看起来发白"的彩色背景会被整片挖掉。

所以 `tol_for()`：黑 48，白 26（>229 才算白）。

### 3.5 圆角不能用 putalpha 覆盖

```python
img.putalpha(mask)                    # ✗ 把已有透明区重新变成不透明黑块
img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))   # ✓
```

原背景被去成透明后，RGB 通道还留着 0（黑）。`putalpha` 直接覆盖 alpha，
这些像素就变回"不透明黑"，四角会出现黑方块。

### 3.6 背景判定不能只看面积

截图里的图标往往**本身铺满画面**，只有四个圆角外是黑的——黑区只占 3%。
按"去掉 20%~92% 才算纯色底"会误判成满幅图，桌面上露出四个黑角。

`detect_bg_mode()` 改成：先看四角颜色是否一致且足够极值（黑/白），是就直接采用，
不看面积；不一致再看比例。最后真跑一次，如果图案被吃太狠（>92%）退回 full。

## 4. 构建链路

```
aapt2 compile --dir res -o compiled.zip
aapt2 link -o raw.apk -I android.jar --manifest AndroidManifest.xml -A assets compiled.zip
zipalign -p -f 4 raw.apk aligned.apk
apksigner sign --key key.pk8 --cert cert.pem --v1 --v2 --v3 --out final.apk aligned.apk
apksigner verify --verbose final.apk        # v1/v2/v3 必须都是 true
```

注意事项：

- `android.jar` 只需要提供属性表，用 maven 上 3MB 的 `android-4.1.1.4.jar` 就够，
  不必下 100MB+ 的 platform 包（何况 Google 的直链经常 404）
- `java -cp "build-tools/lib/*"` 的通配符必须是 **`目录/*`**。写成 `目录;*` 会报
  `ClassNotFoundException: com.android.apksigner.ApkSignerTool`
- Windows 上 `zipalign` / `apksigner` 的输出是 GBK，`subprocess(text=True)` 按
  UTF-8 解码会抛异常且 `stdout` 变 `None`——必须按二进制捕获再逐级解码

## 5. 覆盖安装

同一 `package` + 同一签名证书 + 更大的 `versionCode` → 直接覆盖，不需要卸载。

密钥在工具链目录的 `keystore/` 下（默认 `~/.iconpack/android/keystore/`，复用了已有
Android SDK 或本机缓存时就在那个目录里）。**删掉它意味着以后所有用户都得先卸载**。

装完图标没变时，让用户：桌面双指捏合 → 图标 → 先切「默认」再切回本包
（图标包按包名+版本缓存，重选一次强制刷新）。
