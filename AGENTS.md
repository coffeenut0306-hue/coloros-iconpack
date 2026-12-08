# AGENTS.md

给自动化 agent 的操作说明。格式是通用的（Codex / Claude Code / Cursor / 自研 agent 都能读），
不依赖任何特定平台的插件机制。

## 什么时候用这个项目

用户提出以下任一需求时：

- 「把这几张图做成手机图标包」「只改这几个 App 的图标」
- 「ColorOS / OPPO / 一加 / realme 图标包」
- 「Android 图标包 APK」「appfilter.xml」「图标包装不上」

不要用这个项目做：整套主题（壁纸/字体/状态栏）、启动器本身的开发、动态图标。

## 标准流程

```bash
# 0. 自检（每次都跑，成本极低）
python -m iconpack doctor

# 1. 建工作区
python -m iconpack init <目录> --name "<图标包名>"

# 2. 图片放进 <目录>/raw/，写 <目录>/iconpack.json

# 3. 只处理图片，先看预览（强烈建议：出包前肉眼确认）
python -m iconpack process --workspace <目录>
# 然后用看图工具打开 <目录>/icons/_preview.png 逐格检查

# 4. 出包（改过图就加 --bump：版本号必须比上一版大）
python -m iconpack build --workspace <目录> --bump
```

## 查包名

```bash
python -m iconpack list-apps                 # 全部
python -m iconpack list-apps --filter 微信    # 过滤
```

内置库里没有的 App，让用户提供包名，或直接写：

```json
{ "image": "raw/x.jpg", "package": "com.foo.bar", "label": "Foo" }
```

**不要猜 Activity。** 只给 `package` 是最安全的——所有主流启动器都支持
`ComponentInfo{包名/}` 兜底匹配，猜错 Activity 反而会失配。

## 硬性禁忌

| 不要 | 原因 |
|---|---|
| 手写 v1 签名后直接交付 | `targetSdk>=30` 只认 v2/v3，Android 11+ 静默拒装。只用 `build` 命令 |
| 先签名再 zipalign | 会把签名破坏掉。顺序是 aapt2 → zipalign → apksigner |
| 删 `~/.iconpack/android/keystore/` | 密钥一变，用户手机上必须先卸载旧包才能覆盖安装 |
| 复用 package 名换新密钥 | 同上，签名冲突 |
| 改完图直接 build，`version_code` 不动 | 桌面按「包名+版本」缓存，装上像没生效。用 `build --bump`（会写回配置） |
| 给图标包 APK 加启动入口 | 包内没有 dex，加 `LAUNCHER` 声明点了会闪退。它本来就"点不开" |
| 看到「应用列表里找不到它」就当成失败 | 图标包的正确位置是桌面图标设置，不是应用列表 |

## 排错对照表

| 现象 | 先查 |
|---|---|
| 安装到一半失败 / 安装包异常 | 是否漏了 `hasCode="false"`；用 `python -m iconpack verify <apk>` 看签名 |
| 装上了但图标设置里没有它 | 换启动器入口（桌面双指捏合 → 图标）；或用户系统版本不支持第三方图标包 |
| 图标没变 | 是否选错了包；是否系统缓存（切回默认再切回来）；包名是否对 |
| 某个 App 图标没变 | 先查该 App 桌面图标由哪个包承载（ColorOS 电话 = contacts） |
| 图案周围有黑边/白边 | 该图 `bg` 判错，手工指定 `black` / `white` |
| 图案中间的孔没透 | 白底图的内部镂空未清 → 确认 `bg` 是 `white`；黑底需 `"hole_mode"` 不支持时改用预处理 |
| 图案偏小 | 满幅图加 `"zoom": 0.08`；非满幅图检查是否把大片空白当成了内容 |

## 交付话术要点

- 明确说「装完去桌面双指捏合 → 图标选它」，不要让用户去找应用图标
- 说明覆盖安装不需要卸载
- 主动交代缓存：**图标没变就先去同一入口切「默认」再切回来**（桌面按「包名+版本」缓存，
  版本号没变时这条几乎必然要用到）
