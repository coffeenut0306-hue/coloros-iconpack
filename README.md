# coloros-iconpack

用自己喜欢的图片，快速做成 ColorOS 上能直接用的 App 图标。  
不装 Android Studio 和 Gradle，也不用在手机上逐个更改图标。

一条命令：抠背景 → 统一尺寸 → 出签名 APK，装完就能用。

```
pip install -e .                  # 只依赖 Pillow
python -m iconpack init mypack
# 把图片丢进 mypack/raw/，写几行 iconpack.json
python -m iconpack build --workspace mypack
```

> English: Turn arbitrary images into an installable Android / ColorOS icon pack —  
> auto background removal, unified sizing, signed APK via `aapt2 + zipalign + apksigner`,  
> no Gradle, no Android Studio. Short English guide at the [bottom](#english).

![三种典型素材的处理结果](docs/images/preview.png)

<sub>上排是原始截图，下排是成品（下排的深色底是画上去的，用来确认镂空真的透了）。  
左：黑底抠图；中：白底抠图 + 内部镂空；右：满幅插画 + 顶部黑带裁除。  
素材由 `examples/generate_demo_images.py` 合成，可用 `python examples/make_preview.py` 重新生成。</sub>

---

## 它解决的到底是什么问题

ColorOS（主要是一加和 OPPO 手机）不能单独改某个 App 的图标，系统只提供成套的  
图标风格包。想只换掉其中几个（比如只改支付宝和微信），没有这个选项。

现成的工具也各有门槛：

| 现成方案                                                                                                    | 卡在哪                                                                                                   |
| ------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| NanoIconPack / IconPack-Template 这类型模板工程                                                                | 要装 Android Studio、会 Gradle、素材得自己按规范命名放好、`appfilter.xml` 手填 `ComponentInfo`                            |
| [Icon Pack Creator](https://www.microsoft.com/zh-cn/p/icon-pack-creator/9ncgl4tbf378) 这类网页版构建服务（最接近的一个） | 上传图标 → 云端出签名 APK/AAB。但它**不去背景**（你得先自己把图抠成透明 PNG），素材要上传到对方服务器（官方说明：30 天内删除），签名构建按次收费（$3/次），离线或 CI 里跑不了 |
| Icon Pack Studio 之类手机 App                                                                               | 主要是用它自己的模板/滤镜给你的图标套壳，不能逐个换成你自己画的图；只能在手机上做，批量能力弱                                                       |
| 现成的图标包（Arcticons 等）                                                                                     | 自由度受限：只能整套替换，不能只改其中一个，也不能用自己喜欢的图                                                                      |

这个项目不用付费，在你自己的电脑上跑，手机截图这种没修过的图也能直接用。  
你把图和要改的 App 对上，它会自动抠背景、统一尺寸，打包成一个装完就能在桌面上切换的图标包。

---

## 亮点与创新

1. **自动抠图**，不需要你先用 Photoshop 处理干净
   - 自动判断黑底 / 白底 / 满幅插画，分别处理
   - 手机截图常常带一条黑边或白边，直接用会让图标变窄、露出黑框。这些边会被自动裁掉
   - logo 里被图案围起来的孔（比如支付宝「支」字下面那个环）也会被扣透
   - 自动做圆角，四角不会因为背景被涂成黑块
2. **不走 Gradle**。只调四个工具：`aapt2` 编译资源、`android.jar` 提供属性表、  
   `zipalign` 对齐、`apksigner` 签名。整套下载约 100MB（build-tools 56MB + JRE 42MB），  
   装好占 270MB 左右，一次装好，之后离线可用。
3. **内置应用包名库**（40+ 条，含 ColorOS / 一加 / 原生 / 常用国产和国外 App）。  
   每个 App 都写两条匹配规则：一条精确的，一条只看包名的。即便 App 更新后精确的那条  
   可能对不上，包名那条可以辅助判断，图标不会莫名其妙变回原样。
4. **兼容主流启动器**：出的是标准图标包 APK，ColorOS 桌面、Nova、Lawnchair 都能用。

---

## 边界与权限

有关项目边界与支持功能的详细说明

| 不支持               | 说明                                                                           |
| ----------------- | ---------------------------------------------------------------------------- |
| 彩色 / 渐变背景         | 目前只支持黑底、白底、满幅图。红底、绿幕、渐变底板不会自动抠图——处理前请手动确认更改                                  |
| 黑底图里的闭合黑块         | 黑底模式不挖内部闭合区域：考虑深度描边使用规则，如果黑底图片中间有闭合黑块，建议预先在其他图像软件处理（处理成 PNG 再用 `bg: "full"`） |
| 多密度 mipmap        | 只出 192px 一套（`drawable-nodpi`）。桌面会自己缩放，绝大多数启动器够用，但不如多密度图标清晰                   |
| 图标分层              | 不生成 `foreground` / `background` 两层，也不做 Android 13 主题图标（themed）               |
| AAB / Google Play | 只输出可直接安装的 APK，无法直接上架应用商店                                                     |
| 风格统一              | 不额外增加描边、投影、统一色调等图像美化设计任务                                                     |

---

## 性能预期

纯 Python 像素运算（无 numpy 依赖），单张运行跟输入尺寸基本成正比：

| 输入             | 单张运行   |
| -------------- | ------ |
| 1080×2400 手机截图 | ~1.2 秒 |
| 2000×2000      | ~2 秒   |
| 3000×3000      | ~4 秒   |

9 张图从处理到出签名 APK，一般 11 秒左右。不建议直接丢像素过高的图片——建议先在手机上裁到图标再传，速度更快的同时，成图质量也一样（最终文件只有 192px）。

为什么是这个数字、以及没上 numpy 的取舍，详见 [docs/performance.md](docs/performance.md)。

---

## 安装

在本仓库目录下：

```bash
pip install -e .
```

只依赖 Pillow。构建工具链第一次 `build` 时自动下载（约 100MB，装好占 270MB 左右）  
到 `~/.iconpack/android`，也可手动 `python -m iconpack install-tools`。

已装 Android SDK 的机器会直接复用（`ANDROID_HOME` / `ANDROID_SDK_ROOT`）。

---

## 用法

### 1. 建工作区

```bash
python -m iconpack init mypack --name "我的图标包"
```

得到：

```
mypack/
├── iconpack.json
└── raw/            # 图片放这里
```

### 2. 写配置

```json
{
  "app_name": "我的图标包",
  "package": "com.mypack.iconpack.p8f3a2",
  "version_code": 1,
  "version_name": "1.0",
  "icons": [
    { "app": "wechat",   "image": "raw/微信.jpg" },
    { "app": "phone",    "image": "raw/电话.jpg" },
    { "app": "settings", "image": "raw/设置.jpg", "bg": "white" },
    { "app": "doubao",   "image": "raw/豆包.jpg", "bg": "full", "zoom": 0.08 },
    { "image": "raw/未知App.jpg", "package": "com.some.unknown", "label": "某 App" }
  ]
}
```

> `package` 这一行 `init` 已经自动写好了（`com.<目录名>.iconpack.p<路径哈希>`，每个目录唯一）。
> **别改成 `com.example.xxx` 这类公共名字**：两个人用同一个包名，装到同一台手机上就是
> 「同包名 + 不同签名」= 签名冲突，报「应用未安装」，只能卸载重装。

| 字段                     | 说明                                                                                   |
| ---------------------- | ------------------------------------------------------------------------------------ |
| `app`                  | 内置库的 key，`python -m iconpack list-apps` 可查（也认中文名，如 `"微信"`）                           |
| `image`                | 图片路径，相对工作区                                                                           |
| `bg`                   | `auto`（默认）/ `black` / `white` / `full`（`none` 等同于 `full`）。`full` = 满幅图，不抠底，只裁黑边 + 圆角 |
| `zoom`                 | 仅 `full` 有效，`0.08` = 主体放大 8%                                                         |
| `canvas`               | 输出画布边长，默认 `192`（只出 `drawable-nodpi` 一套）                                              |
| `padding`              | 四周留白比例，默认 `0`（铺满）。`0.08` = 每边各留 8%                                                   |
| `radius`               | 圆角半径占短边的比例，默认 `0.22`                                                                 |
| `package` / `packages` | 直接指定包名，内置库里没有的 App 用这个                                                               |
| `components`           | 完整 `ComponentInfo` 的斜杠后半段，不确定就别写                                                     |
| `drawable` / `label`   | 覆盖默认的资源名 / 显示名                                                                       |
| `version_code`         | 整数。每次改图出包都要比上一版大，否则桌面缓存会让你以为"没生效"（见下面「升级」）                                       |

### 3. 出包

```bash
python -m iconpack build --workspace mypack
```

```
  [1/9] 信息         phone        bg=black          去线=0
  ...
  [4/4] apksigner (v1 + v2 + v3)
  ✓ v1 / v2 / v3 签名通过，4 字节对齐通过

== 完成 ==
  mypack\我的图标包.apk
```

### 4. 装到手机上

1. 把 `.apk` 传到手机（数据线 / 网盘 / QQ 都行；微信传 apk 可能改名，改回来即可）
2. 点开安装 → 允许「未知来源」
3. 回桌面 → **双指捏合** → **图标** → 选「我的图标包」

> 图标包 APK 没有界面、没有桌面图标、应用列表里也没有它——这是正常的，  
> 它只负责被桌面查询到。别去应用列表找它。

**升级：不用卸载。** 同一份签名密钥、同一个包名、`version_code` 加大，直接覆盖安装。  
密钥存在工具链目录的 `keystore/` 下（默认 `~/.iconpack/android/keystore/`；复用了已有的  
Android SDK 或本机缓存时，就在那个目录里），别删——删了以后就得先卸载才能装新版。

改完图重新出包时，**`version_code` 一定要比上一版大**。忘了改不会报错，但桌面（ColorOS 和多数  
第三方启动器）按「包名 + 版本」缓存图标，装上去会看起来"没生效"。两种办法：

```bash
python -m iconpack build --workspace mypack --bump   # 自动 +1 并写回 iconpack.json
```

- 版本号没变 → 会打印警告（不是静默出包）
- 版本号比上一版小 → 会打印"手机上会拒装（版本降级）"，因为这个包在 Android 上装不上
- 那次警告不是提示性文字：**真的装上后图标不变时**，去桌面双指捏合 → 图标 → 先切「默认」再切回本包，
  强制桌面重读一遍缓存

**`keystore/` 要备份。** 里面只有一个 `key.pk8` + 一个 `cert.pem`（各 1KB 左右）。换电脑、重装系统、  
或换 `install-tools --root` 目录都会产生新密钥，而新密钥意味着**之前发出去的包永远无法覆盖升级**，  
只能让所有人先卸载（卸载会把桌面图标全部回滚成默认）。

---

## 需要注意的三个问题

这三条如果不知道，会分别得到「安装包异常」「直接拒装」「改了没反应」：

1. **`android:hasCode="false"` 必须写**  
   纯资源包没有 dex，不声明这一条，系统会按"有代码"去加载 dex，加载不到就报「安装包异常」。
2. **必须 v1 + v2 + v3 三重签名**  
   `targetSdk >= 30` 时只有 v1（JAR）签名，Android 11+ 直接拒装，报错是  
   `Target SDK version 34 requires a minimum of signature scheme v2`。  
   而且顺序不能反：**先 zipalign，再 apksigner**，签完再对齐会破坏签名。
3. **ColorOS 的「电话」图标挂在 `com.android.contacts` 上**  
   `com.android.phone` 只是通信服务，没有桌面图标。改它毫无效果——  
   这是本项目内置库里最容易被人做错的一条。

更多细节（白底容差、内部镂空、`ComponentInfo{pkg/}` 兜底）见  
[docs/coloros.md](docs/coloros.md)；自己发布一份见 [docs/publish.md](docs/publish.md)。

---

## 平台支持

| 平台                            | 状态                                          |
| ----------------------------- | ------------------------------------------- |
| Windows 10/11                 | ✅ 完整验证：工具链下载 → 出包 → 签名校验（Python 3.13）       |
| Linux                         | 构建链路已就绪，CI 会跑端到端；未在真机跑过                     |
| macOS (Intel / Apple Silicon) | 同上（JRE 是 .tar.gz，解压路径含 `Contents/Home`，已处理） |

只需 Python 3.9+ 和 Pillow。工具链按平台自动选包（Adoptium JRE + Google build-tools）。

---

## 给 agent / CI 用

这个项目的设计前提是**不绑定任何 AI 平台**：

- 纯 CLI，无交互、失败返回非 0，任何 agent 都能直接编排
- 所有状态在 `iconpack.json` 一份文件里，没有隐藏上下文
- [AGENTS.md](AGENTS.md) 是给通用 agent 的说明书（Codex / Claude Code / Cursor 等通用格式）

```bash
python -m iconpack doctor          # 环境自检，CI 里当 smoke test
python -m iconpack build --workspace mypack
python -m iconpack verify mypack/我的图标包.apk
```

---

## 开发

```bash
pip install -e ".[dev]"
pytest -q          # 46 个用例，纯 Pillow，秒级
```

```
src/iconpack/
├── image.py    图像处理（抠图/镂空/黑带/圆角）—— 坑最多的地方，注释最密
├── apk.py      APK 工程生成与 aapt2/zipalign/apksigner 流水线
├── tools.py    工具链定位与下载（优先复用已有的 Android SDK / 本机缓存）
├── appdb.py    内置应用库查询与别名
├── config.py   iconpack.json 校验（含资源名冲突检查）
└── data/apps.json   包名库，欢迎 PR 补充
```

`tests/` 里的用例都是照着**真实踩过的坑**写的（浅蓝底被当白底抠掉、黑角图标被判成满幅、  
中文 label 全部撞成同一个资源名……），不是"跑一遍不报错"的占位测试。

欢迎补 `data/apps.json`：**只需包名就够了**，Activity 留空是安全的。

## 免责声明

- 本项目是个人开发的第三方工具，与 OPPO、一加（OnePlus）**无隶属关系**，未获其授权或背书。
- ColorOS、OPPO、一加 及相关标识是其各自所有者的商标，本项目只在描述「兼容哪个系统」时使用。
- 用本工具生成的图标包由使用者自行负责。请不要拿它冒充官方主题，也不要用来绕过应用商店的付费授权。

## License

MIT

Copyright (c) 2026 coffeenut0306-hue

---

## English

Turn your own images into a **signed, installable icon pack APK** — no Gradle, no Android Studio.

```bash
pip install -e .
python -m iconpack init mypack
# drop images into mypack/raw/ and edit iconpack.json
python -m iconpack build --workspace mypack
```

`iconpack.json`:

```json
{
  "app_name": "My Pack",
  "package": "com.example.mypack",
  "icons": [
    { "app": "wechat", "image": "raw/wx.jpg" },
    { "image": "raw/foo.jpg", "package": "com.foo.bar", "bg": "white" }
  ]
}
```

`bg` is `auto` by default (`black` / `white` / `full` to override). Add `"zoom": 0.08`  
to enlarge the subject on full-bleed artwork.

Install on the phone, then long-press the home screen → launcher icon settings → pick the pack.  
The APK has no launcher entry by design — that is how icon packs work.

Three things this project gets right that cost the author a full day:

1. `android:hasCode="false"` is mandatory for resource-only APKs, otherwise you get  
   "installation package is invalid".
2. Sign with **v1 + v2 + v3**: `minSdkVersion=21` means Android 5/6 only accept v1,  
   while `targetSdk >= 30` means Android 11+ rejects anything without v2/v3.  
   And always `zipalign` **before** `apksigner`.
3. On ColorOS the Phone icon lives on `com.android.contacts`, not `com.android.phone`.

MIT licensed. Copyright (c) 2026 coffeenut0306-hue.

This is an unofficial third-party tool. It is not affiliated with, authorized by, or
endorsed by OPPO or OnePlus. ColorOS, OPPO, OnePlus and related marks belong to their
respective owners. Icon packs you build with it are your own responsibility.
