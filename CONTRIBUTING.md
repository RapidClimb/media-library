# 参与 Media Library

感谢你愿意改进这个本地优先的媒体库。项目采用 **GPL-3.0-only**（见 [LICENSE](LICENSE)）；提交贡献即表示你同意你的贡献也按同一许可证发布。

## 开发环境

- Windows 10/11 x64；Python 3.12+。项目依赖见 [pyproject.toml](pyproject.toml)。
- 真实媒体、数据库、日志、缓存、API Key、Cookie、`data/config.json`、`.local/` 与 `dist/` 不进入仓库。
- 播放相关测试与 `--self-check` 需要 Windows 版 libmpv 运行库（放在 `.local/libmpv/`，获取方式见 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)）；干净环境缺少它时相关测试会自动跳过。

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q -W error
python -m ruff check .
python -m ruff format --check .
```

## 开发约定

- **不真实联网**：单元测试通过 fixture / 假 transport 注入；默认设置 `MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE=1`。不要写入或复用用户的 DLsite Cookie、TMDB 密钥或代理凭据；新增网络测试请使用 Fake HTTP。
- **界面**：项目不使用 Qt 样式表（源码中禁止 `setStyleSheet(`、`style_for(`、`QStyleSheetStyle`）。控件由 `ui/endfield_style.py`、`ui/endfield_widgets.py`、`ui/paint_kit.py` 与 `ui/endfield_polish.py` 以 QPainter / QPalette 绘制；改界面时请检查默认（浅色）与黑暗两种主题，以及中英文与窄窗口（1120×800）。中文宽度请使用 `paint_kit.text_width` / `elide`。当前变体为 archive（暖纸）：`signal` 只做填充（浅色下禁止当字/线）；当前线/焦点用 `trace`（浅色墨、深色黄）；状态文字 tone 只用 `ink` / `muted` / `attention`（`attention` 为墨色），红色只留给删除；字体统一走 `paint_kit.ui_font`（Saira `wdth` 112/125 + `tnum`），按钮标签用 `paint_kit.button_font`（含 CJK 的按钮文字使用 regular 500，避免 13px 雅黑粗体笔画粘连）；动效统一用 `ui/motion.py` 的时长/曲线并尊重减少动态效果设置（测试可用 `MEDIA_LIBRARY_REDUCE_MOTION` 强制开关）。
- **数据模型**：修改数据库结构必须新增递增迁移并补迁移测试；不要改写已发布的迁移。当前数据库 schema v18、设置 schema v8。
- **在线元数据**：provider 实现 `configured` 与 `source_enabled`，查询前由 `provider_available()` 统一过滤；不得在打开对话框时自动联网，不得自动绑定候选。API Key / Token 只能保存到 Windows 凭据管理器（`media_library.credentials`，TMDB 的 target 为 `MediaLibrary/tmdb-api-key`）或读取环境变量；不得写入 `data/config.json`、日志、错误消息、测试或仓库。测试通过 `conftest.py` 的 `memory_credential_store` autouse fixture 使用内存后端，**不要**在测试里访问真实凭据库。新增来源请同时接入设置页的来源开关（`ONLINE_METADATA_SOURCE_IDS`）并补测试。
- **测试与构建**：改动后先跑全部测试与 lint。需要安装包时使用 `packaging/build.ps1`，并在 `.local` 下用合成数据验证，不触碰真实媒体或真实安装目录。提交说明写清改了什么、为什么、怎么验证；界面改动请附截图（可放 `docs/screenshots/`）。

## 版本与发布

- **版本规范**：遵循 SemVer（`major.minor.patch`）。不兼容改动升 major，新增用户可见功能升 minor，仅修复 / 安全 / 文档与工程变更升 patch。版本**只在准备正式发布时**提升，不在日常提交里随意改动。
- **唯一真源**：只改 `src/media_library/__init__.py` 的 `__version__`；`pyproject.toml` 通过 `tool.setuptools.dynamic.version` 动态读取它，不要恢复静态 `project.version`。
- **每次发布必须同时更新**：`docs/CHANGELOG.md` 新增 `### ...（vX.Y.Z）` 小节；新增 `docs/releases/vX.Y.Z.md`（Release 正文，`scripts/release.ps1 -Publish` 会用它）；更新 `docs/PACKAGING.md` 的版本摘要与已知限制。`tests/test_version.py` 与 `scripts/check_release.py` 会校验这些条件。
- **发布步骤**（未获用户明确授权时不要推送或创建 GitHub Release）：
  1. 本地完成改动并通过 `pytest -q -W error`、Ruff。
  2. 提交版本变更；在发布提交上创建 **annotated** tag：`git tag -a vX.Y.Z -m "Media Library X.Y.Z"`；推送 `main` 与 tag。**绝不移动、删除或覆盖已发布的 tag / Release / 资产**；有问题就升版本。
  3. 运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\release.ps1`：默认只做版本校验、测试、构建并生成自检过的 `dist/SHA256SUMS.txt`，不推送也不上传。
  4. 确认无误后再运行 `...\scripts\release.ps1 -Publish`：校验 `main`、tag 与 `origin/main` 一致，必要时推送缺失的 tag，创建草稿 Release，上传安装器、便携 zip 与 `SHA256SUMS.txt`，发布后校验资产名称 / 大小 / digest。`-AllowDirty`、`-SkipTests`、`-SkipBuild` 仅供本地验证，不能与 `-Publish` 同时使用。
- **签名**：当前未签名；是否以及如何接入签名见 [docs/CODE_SIGNING.md](docs/CODE_SIGNING.md)。不要在未确认前改动构建签名流程。

## 提交与 PR

较大的架构改动先读 [docs/IMPROVEMENT_ARCHITECTURE.md](docs/IMPROVEMENT_ARCHITECTURE.md) 或提交 Issue 讨论。请勿在 Issue、日志或截图中公开 API Key、Cookie、真实媒体标题或个人路径。

## 安全问题

请先阅读 [SECURITY.md](SECURITY.md)，不要在公开 Issue 中披露未修复的安全漏洞或凭据。
