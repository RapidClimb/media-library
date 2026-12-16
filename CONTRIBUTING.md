# 参与 Media Library

感谢你愿意改进这个本地优先的媒体库。项目采用 **GPL-3.0-only**（见 [LICENSE](LICENSE)）；提交贡献即表示你同意你的贡献也按同一许可证发布。

## 开发环境

- Windows 10/11 x64；Python 3.12+。项目依赖见 [pyproject.toml](pyproject.toml)。
- 真实媒体、数据库、日志、缓存、API Key、Cookie、`data/config.json`、`.local/` 与 `dist/` 不进入仓库。
- 播放相关测试与 `--self-check` 需要 Windows 版 libmpv 运行库（放在 `.local/libmpv/`，获取方式见 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)）；干净环境缺少它时相关测试会自动跳过。

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
```

## 开发约定

- **不真实联网**：单元测试通过 fixture / 假 transport 注入；默认设置 `MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE=1`。不要写入或复用用户的 DLsite Cookie、TMDB 密钥或代理凭据；新增网络测试请使用 Fake HTTP。
- **界面**：项目不使用 Qt 样式表（源码中禁止 `setStyleSheet(`、`style_for(`、`QStyleSheetStyle`）。控件由 `ui/endfield_style.py`、`ui/endfield_widgets.py`、`ui/paint_kit.py` 与 `ui/endfield_polish.py` 以 QPainter / QPalette 绘制；改界面时请检查默认（浅色）与黑暗两种主题，以及中英文与窄窗口（1120×800）。中文宽度请使用 `paint_kit.text_width` / `elide`。
- **数据模型**：修改数据库结构必须新增递增迁移并补迁移测试；不要改写已发布的迁移。当前数据库 schema v12、设置 schema v5。
- **在线元数据**：provider 实现 `configured` 与 `source_enabled`，查询前由 `provider_available()` 统一过滤；不得在打开对话框时自动联网，不得自动绑定候选。API Key / Token 只能保存到本机设置或读取环境变量，不得写入日志、错误消息、测试或仓库。新增来源请同时接入设置页的来源开关（`ONLINE_METADATA_SOURCE_IDS`）并补测试。
- **测试与构建**：改动后先跑全部测试与 lint。需要安装包时使用 `packaging/build.ps1`，并在 `.local` 下用合成数据验证，不触碰真实媒体或真实安装目录。提交说明写清改了什么、为什么、怎么验证；界面改动请附截图（可放 `docs/screenshots/`）。

## 提交与 PR

较大的架构改动先读 [docs/IMPROVEMENT_ARCHITECTURE.md](docs/IMPROVEMENT_ARCHITECTURE.md) 或提交 Issue 讨论。请勿在 Issue、日志或截图中公开 API Key、Cookie、真实媒体标题或个人路径。

## 安全问题

请先阅读 [SECURITY.md](SECURITY.md)，不要在公开 Issue 中披露未修复的安全漏洞或凭据。
