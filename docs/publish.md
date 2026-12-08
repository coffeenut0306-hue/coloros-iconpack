# 发布到 GitHub

这份是给你自己看的操作手册。仓库已经上线（公开，当前 `v0.1.1`），下面这些步骤当上架记录留着；
以后每次改动，照第 0 节三步重跑再推。

## 0. 先确认可复用性（已完成，可跳过）

发布前这几项必须过，之后每次改动也要重跑：

```bash
# 1. 单元测试（46 个用例，纯 Pillow，秒级）
python -m pytest -q

# 2. 干净环境安装（模拟别人第一次用）
python -m venv .venv-clean
.venv-clean/Scripts/python.exe -m pip install .    # macOS / Linux 换成 .venv-clean/bin/python
.venv-clean/Scripts/python.exe -m iconpack doctor

# 3. 端到端出包（不依赖你本机的任何缓存）
python -m iconpack install-tools          # 首次下载约 100MB，装好占 270MB
python examples/generate_demo_images.py examples/demo/raw
python examples/make_preview.py           # README 首屏那张对比图
python -m iconpack build --workspace examples/demo
python -m iconpack verify "examples/demo/Demo Icon Pack.apk"
```

第 3 步就是别人拿到仓库后的完整体验，能跑通才说明真的可复用。

## 1. 补仓库地址（已完成，换人接手时改这几处）

代码里已经没有 `yourname` 这类占位符了，`README` 也不写死克隆地址。
元数据（`pyproject.toml`）已经填好，换人接手时改这几行即可：

```toml
[project.urls]
Homepage   = "https://github.com/coffeenut0306-hue/coloros-iconpack"
Repository = "https://github.com/coffeenut0306-hue/coloros-iconpack"
Issues     = "https://github.com/coffeenut0306-hue/coloros-iconpack/issues"

authors = [{ name = "coffeenut0306-hue" }]
```

`LICENSE` 里的版权人也是同一个名字，改的时候两处一起改。

## 2. 提交

```bash
cd coloros-iconpack
git add -A
git commit -m "feat: 图片转 Android 图标包（APK）

- 自动抠图：黑/白底判定、内部镂空、截图黑带、圆角
- aapt2 → zipalign → apksigner(v1+v2+v3)，不依赖 Gradle
- 内置 46 条应用包名库（含 ColorOS 电话=contacts 这类坑）
- 一条命令出可直接侧载的 APK
"
```

> 提交前再确认一次 `git status`，别把 `*.apk`、`key.pk8` 提交上去——
> `.gitignore` 已经挡住了，但养成看一眼的习惯。

## 3. 创建仓库并推送

### 方式 A：网页（最省事）

1. 打开 https://github.com/new
2. Repository name 填 `coloros-iconpack`
3. 选 **Public**，**不要**勾 "Add a README"（本地已有）
4. 创建后，页面上会给三条命令，用中间那条：

```bash
git remote add origin https://github.com/coffeenut0306-hue/coloros-iconpack.git
git branch -M main
git push -u origin main
```

> 仓库目前是**公开**的。要改可见性：Settings → 最下面 Danger Zone →
> Change visibility。改成私有时先确认没人依赖 `git clone` 地址。

### 方式 B：命令行（gh CLI）

```bash
gh auth login          # 首次需要
gh repo create coloros-iconpack --public --source=. --remote=origin --push
```

如果第一次 push 弹窗要 token：GitHub → Settings → Developer settings →
Personal access tokens → Tokens (classic) → 勾 `repo` → 生成，然后当密码用。

## 4. 推送后确认

- Actions 页面：`ci` 会自动跑三个平台 × 两个 Python 版本（约 3~5 分钟）
  - `test` 必须全绿
  - `build-smoke` 会真的下载工具链并出一个 APK，产物在 Artifacts 里可下载
- 如果 `build-smoke` 红了，八成是 `openssl` 或下载源问题，日志里会写明

## 5. 让别人能用

三种方式，写进 README 顶部即可：

```bash
# 直接克隆
git clone https://github.com/<你>/coloros-iconpack.git

# pip 直接装（推荐，装完有 coloros-iconpack 命令）
pip install git+https://github.com/<你>/coloros-iconpack.git
```

## 6. 打版本（可选）

```bash
git tag -a v0.1.1 -m "fix: init 命令与文档不一致"
git push origin v0.1.1
```

然后在 GitHub → Releases → Draft a new release → 选 tag → 写清楚这一版改了什么。
首个版本的说明里写了「支持 Windows/macOS/Linux；首次运行会自动下载约 100MB 工具链（装好占 270MB）」。

`-a` 别省：轻量标签没有打标人和说明，`git describe` 读到的信息也少一截。

## 7. 发 PyPI（可选，先别急）

等有人在用了再发。步骤：

```bash
pip install build twine
python -m build
twine upload dist/*          # 需要 PyPI token
```

包名 `coloros-iconpack` 在 PyPI 上应该还没被占，上传前用
`pip index versions coloros-iconpack` 确认一下。

## 常见顾虑

**"改了别人项目里的图会不会侵权？"**
项目本身不含任何 App logo，示例图是程序生成的几何图形。用户自己拿什么图跟他自己的使用场景有关，
README 里写清"请自行确认素材授权"即可。

**"要不要把签名密钥放进去？"**
绝对不要。密钥在 `~/.iconpack/android/keystore/`，已经被 `.gitignore` 排除。
每个使用者第一次构建时自动生成自己的，互不影响。

**"别人装了但图标不生效怎么办？"**
让他看 `docs/coloros.md` 的排错表和 `AGENTS.md` 的排错对照表，
八成是包名不对（尤其电话）或系统不支持第三方图标包。
