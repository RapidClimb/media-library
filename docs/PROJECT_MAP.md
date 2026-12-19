# 项目文件地图（2026-12-18）

> 目的：让人或智能体快速找到「某个东西在哪个文件」。源码/测试/文档是仓库内容；`.local/`、`.venv/`、`dist/`、`build/`、缓存是本地目录，不提交。
> 当前本地版本 **1.16.8**（`src/media_library/__init__.py`，尚未发布），数据库 schema **v19**，设置 schema **v8**。已发布版本仍为 v1.16.5。

## 顶层目录

| 路径 | 内容 |
|---|---|
| `src/media_library/` | 应用源码（96 个 Python 文件） |
| `tests/` | pytest 测试（76 个 `test_*.py`；基线 754 passed, 3 skipped） |
| `docs/` | 用户/开发文档、CHANGELOG、发布说明、ROADMAP/DECISIONS、本文件 |
| `packaging/` | PyInstaller spec/entry、Inno Setup 脚本、便携说明、安装验证脚本 |
| `scripts/` | `release.ps1`（本地构建/发布流水线）、`check_release.py`、`benchmark_large_library.py` |
| `.github/` | CI 工作流与 Issue 模板 |
| 根文件 | `pyproject.toml`、`README.md`、`CONTRIBUTING.md`、`SECURITY.md`、`LICENSE`、`.gitignore` 等 |
| `dist/`（本地，忽略） | 当前正式发布包的本地副本：`installer/MediaLibrary-Setup-1.16.5.exe`、`MediaLibrary-1.16.5-portable.zip`、`SHA256SUMS.txt`、`README.md`（交付说明）；旧候选测试包已替换 |
| `.local/`（本地，忽略） | 交接文档、审查/计划、视觉样例、备份与截图、libmpv 等；旧的大体积验证副本已清理 |
| `.venv/`（本地，忽略） | 项目 Python 3.14 虚拟环境（测试/构建用，保留） |
| `.dev-home/`（本地，忽略） | 开发/测试运行时目录（保留，勿当发布数据） |
| `build/`、`.mypy_cache/`、`.pytest_cache/`、`.ruff_cache/`、`__pycache__/`（本地，忽略） | 可重建的构建/检查缓存；已清理，运行后自动再生 |

## `src/media_library/` 源码地图

**入口/数据/基础设施（顶层模块）**

- `app.py` — 应用组装、bootstrap、AppContext；`__main__.py` / `__init__.py` 入口与版本。
- `database.py`、`settings.py`、`paths.py`、`json_store.py`、`credentials.py` — SQLite 迁移（v1–v18）、设置（schema 8）、路径、JSON/凭据存储。
- `backup.py` — 备份/恢复、`backup_before_migration`；`diagnostics.py`、`selfcheck.py` — 诊断包与 `--self-check`。
- `logging_setup.py`、`i18n.py`、`filters.py`、`formatting`（在 `ui/formatting.py`）— 日志、翻译与通用筛选/格式化。

**馆藏域**

- `library/models.py` — 条目/根模型、`item_is_missing`/`missing_item_predicate`。
- `library/service.py` — 扫描、列表、统计、移动记录应用；`library/volumes.py` — 根目录解析与卷状态。
- `identity.py` — 条目身份/路径规范化；`fingerprint_index.py` — file/tree 指纹索引与自动刷新 Worker。
- `maintenance.py` — 馆藏体检、根重定位、候选归位/撤销；`import_preview.py` — 导入预览。
- `collections.py`、`reader.py`、`games.py`、`bookmarks.py`、`inbox.py`、`moving.py`、`tagging.py`、`search_index.py`、`media_files.py`、`metadata_health.py`、`thumbnails.py`、`online_cache.py`。
  - 虚拟合集、TXT/EPUB/CBZ 阅读、GameAction/启动配置、书签、待整理移动、标签、FTS5 搜索、媒体文件辅助、元数据健康检查、缩略图缓存、在线候选缓存。
- **1.16.8 新结构与只读领域**：`path_identity.py`（统一路径身份/自然排序/根内校验）；`filesystem.py`（共享目录项 stat/链接与重解析点判断）；`mixed/`（独立混合合集服务与扫描）；`images/`（图片根与相册只读目录）；`storage/`（`inventory`、`disk_usage`、`duplicates`）；`tasks/jobs.py`（统一后台作业调度、取消与单飞）。`inbox.py`/`moving.py` 后端与旧数据保留；原待整理 UI 以「未分类」一级分类恢复；混合隐藏规则收在 `LibraryService`。

**元数据域 `metadata/`**

- `providers.py` — `DlsiteProvider`（本地 RJ 识别/链接，不联网）与 provider registry/status；`service.py` — 本地识别与绑定。
- `online_sources.py`、`cache.py` — Steam/Bangumi/VNDB/TMDB 在线查询与缓存。
- `dlsite_online.py` — DLsite 公开只读 API 客户端；`dlsite_sync.py` — 新条目批量在线同步（MainWindow 的 DLsite 在线取数开关控制）。
- `models.py`、`covers.py` — 元数据模型与封面处理。

**播放/阅读域 `playback/`**

- `engine.py`、`runtime.py` — libmpv 集成与播放运行时；`positions.py`、`history.py`、`completion.py` — 播放位置/历史/完播。
- `lrc.py`、`lab.py`、`sample_media.py` — 歌词、实验/样例辅助。

**后台任务 `tasks/`**

- `center.py` — TaskCenter（扫描、指纹、元数据、整理等 worker 与取消）；`pending.py` — 待处理任务持久化；`watcher.py` — 目录监视。

**界面 `ui/`（53 个 Python 文件）**

- 外壳/主题：`main_window.py`（状态/业务编排、快捷键、设置持久化、DLsite 开关门控）、`main_window_chrome.py`（侧栏/页眉/工具栏/工具菜单，`HEADER_TITLE_WIDTH/HEIGHT` 读数带锚定）、`theme.py`、`endfield.py`（archive 色板 token）、`endfield_polish.py`（语义 tone/标签字体）、`endfield_style.py`（自绘 QStyle）、`endfield_widgets.py`（ChamferButton/TelemetryBar/SignalBar/AccentTitle/ToneFrame 等）、`paint_kit.py`（字体/测量/基础绘制）、`motion.py`（动效与减少动态效果）。
- 馆藏视图：`library_view.py`（网格卡片、选中动效、封面 LRU、token 画刷）、`formatting.py`。
- 对话框：`dialog_base.py`（`CenteredDialog`/`ToolDialog`、屏幕适配 helper）、`dialog_utils.py`、`settings_dialog.py`（五项目录）、`maintenance_dialog.py`、`import_preview_dialog.py`、`metadata_dialog.py`、`metadata_batch_dialog.py`、`metadata_health_dialog.py`、`collections_dialog.py`、`continue_watching_dialog.py`、`move_dialog.py`、`move_history_dialog.py`、`tag_manager_dialog.py`、`tag_picker_dialog.py`、`game_actions_dialog.py`、`game_history_dialog.py`、`bookmark_dialog.py`、`reader_dialog.py`、`image_viewer.py`、`player_dialog.py`、`player_widgets.py`、`guide_dialog.py`、`roots_dialog.py`。
- `branding.py` — 品牌标记（logo 资产不随 UI 改版变动）。
- 1.16.8 新增功能界面：`ui/features/images/`（图片根/相册）、`ui/features/mixed/`（混合合集页/管理对话框）、`ui/features/storage/`（内嵌 `disk_usage_panel.py`、`duplicates_dialog.py`）；`ui/features/common/card_page.py`（图片页/混合合集页共享卡片网格、空态、缩略图任务）。原 `move_dialog.py`、`move_history_dialog.py` 已恢复用于「未分类」。

**静态资源**

- `assets/branding/` — 现有 logo/图标（`catgirl_icon_rounded_dark.ico`、`catgirl_icon_transparent.png`、`README.md`）。
- `assets/fonts/` — `Saira.ttf` 与 `Saira-OFL.txt`。
- `locales/zh_CN.json`、`locales/en.json` — 中英翻译（1104 keys，测试检查键集一致）。

## 文档 `docs/`

- 发布/变更：`releases/v1.16.5.md`、`CHANGELOG.md`、`PACKAGING.md`（含最新本地测试包哈希与自检结果）。
- 设计/历史：`DECISIONS.md`、`ROADMAP.md`、`IMPROVEMENT_ARCHITECTURE.md`、`BENCHMARK.md`、`CODE_SIGNING.md`、`PUBLIC_RELEASE_AUDIT.md`。
- 领域说明：`DLSITE_BOUNDARY.md`、`DLSITE_TAGS.md`、`METADATA_SOURCES.md`、`THIRD_PARTY.md`。
- 文件导航：本文件 `docs/PROJECT_MAP.md`。
- 截图：`docs/screenshots/`（较旧，部分界面已变化，尚未重拍）。

## 测试 `tests/`

- 以 `test_*.py` 组织（76 个）；覆盖数据库迁移、备份、指纹/体检、扫描/身份、播放/阅读、元数据/在线来源、设置、UI 控件/主题/动效/布局、打包自检等。
- 较新的 UI 专项：`test_ui_typography.py`、`test_ui_motion.py`、`test_style_focus.py`、`test_tone_semantics.py`、`test_ui_palette_cleanup.py`、`test_library_view_polish.py`、`test_ui_shortcuts.py`、`test_ui_p3.py`、`test_ui_header_stability.py`、`test_online_sources_dlsite.py`。
- 运行命令：`.\.venv\Scripts\python.exe -m pytest -q -W error -p no:cacheprovider`。

## 本地交付与清理记录（2026-12-18）

- 当前正式发布包（**v1.16.5 已在 GitHub Releases 发布，未签名**）的本地副本位于 `dist/`：见 `dist/README.md`。`dist/` 只保留 1.16.5 一套正式文件（旧 `-AllowDirty` 候选构建已替换）。
- 已清理的可重建/过时内容：`.mypy_cache/`、`.pytest_cache/`、`.ruff_cache/`、`build/`、`**/__pycache__`、`dist/MediaLibrary/`（PyInstaller 解压产物）、旧便携包 `MediaLibrary-1.15.3-portable.zip` 与 `MediaLibrary-1.16.0-portable.zip`（旧版本仍可从 GitHub Releases 获取）。
- 已清理的旧验证副本：`.local/packaging-verify/`（各旧版本便携解压副本）、`.local/verify-variant/`、`.local/verify-shortcut/`、`.local/verify-home/`、`.local/ui-work/portable-v1165/`、`.local/v9-migration-test/`、`.local/iss-probe/`，合计释放约 **8.9 GB**。
- 仍保留的本地关键内容：`.local/HANDOFF*.md`、`NEXT_VERSION_PLAN.md`、`review_*`、`gapfill-snapshot/`、`backup-v1160-release/`（1.16.0 备份）、`libmpv/`（构建依赖）、`downloads/`、`ui-proposal/`、`ui-work/` 最新日志与截图、其余小型参考/预览资料。
- 提醒：`dist/`、`.local/`、`.venv/`、`.dev-home/` 都不提交；清理不会影响发布 tag；v1.16.5 已于 2026-12-18 发布（tag `v1.16.5`，release commit `faab749`，Release id `487682635`）。
