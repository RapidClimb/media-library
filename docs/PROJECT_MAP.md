# 项目文件地图（v1.17.1 已发布）

> 快速定位“某个东西在哪里”。源码 / 测试 / 文档 / 打包 / 脚本是仓库内容；`.local/`、`.venv/`、`dist/`、`.dev-home/` 与缓存是本地目录，不提交。当前源码版本 **1.17.1**（2026-12-23 已发布，未签名；上一正式发布 **1.17.0**，2026-12-21；唯一版本源 `src/media_library/__init__.py`），数据库 schema **v25**，设置 schema **v13**。

## 顶层结构

| 路径 | 内容 |
|---|---|
| `src/media_library/` | 应用源码：当前 203 个 Python 文件（其中 `ui/` 115 个）+ 三语 locale + 字体 / Logo 资源（含 N-01 新增 `ui/viewer_icons.py` / `ui/image_canvas.py`；2026-12-23 结构整理新增 6 个 ui 模块；8B-1 新增 `ui/flow_layout.py`；N-02 新增 `comic_layout.py`、`ui/reader_comic_webtoon.py` 与 `ui/reader_comic_webtoon_view.py`；阶段 9B-5 N-19 新增 `ui/reader_comic_options.py`；N-11 新增 `portable_metadata.py`；N-12 新增 `game_progress.py`、`ui/gamepad_input.py`、`ui/game_fullscreen_cards.py`、`ui/game_fullscreen_dialog.py` 与 `ui/main_window_game_progress.py`） |
| `tests/` | pytest 测试：当前 144 个 `test_*.py`（含阶段 9B 新增 `test_reader_comic_stage9.py` 与 `test_reader_comic_chrome_stage9.py`、阶段 9C 新增 `test_image_canvas_stage9.py`、`test_media_border_stage9.py`、`test_empty_roots_stage9.py` 与 `test_reader_scene_audit_stage9.py`、N-10 新增 `test_image_compare.py` / `test_image_compare_ui.py`、N-11 新增 `test_portable_metadata.py` / `test_portable_metadata_ui.py`、N-12 新增 `test_game_progress.py` / `test_game_progress_ui.py` / `test_game_fullscreen.py`）+ 共享 `ui_layout_audit.py`、`ui_reader_audit_scenes.py`（9C-4 阅读器 / 看图器 / 面板 / 播放器场景审计辅助）、`comic_fixtures.py`（1B 合成漫画夹具）与 fixtures；阶段 7 基线 **1155 passed / 4 skipped**（418.52s，已本地提交 `0b92a03`）；1.17.1 早期候选 **1155 passed / 4 skipped**（453.65s，分支覆盖率 85.16%）；2026-12-23 发布基线 **1167 passed / 4 skipped**（`-W error`，341.51s；分支覆盖率 **85.26%**，175 files，13 个关键服务均无回退；Ruff / mypy 175 files / quick UI `budgets_ok=true`）；阶段 8 基线 **1209 passed / 4 skipped**（`-W error`，431.91s，8D 复跑）；阶段 8 验证：真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟 1,566 项 0 finding、quick UI `budgets_ok=true`、Ruff 342 files / mypy 182 source files、`check_release.py` 1.17.1；分支覆盖基线见 `docs/coverage_baseline.json`（阶段 8 未重采覆盖率，发布基线 85.26% 保留）；1B 前置基线 **1221 passed / 4 skipped**（`-W error`，453.78s，本地提交 `16cb138`；Ruff 344 files / mypy 182 source files / `check_release.py` 1.17.1）；N-02 基线 **1238 passed / 4 skipped**（`-W error`，437.22s，本地提交 `0e6e2b5`，日志 `.local/v1.17.2/n02/full_pytest_final.log`；Ruff 347 files / mypy 185 source files / `check_release.py` 1.17.1）；9B 收口基线 **1336 passed / 4 skipped**（`-W error`，496.53s，代码 `6984a1d`，日志 `.local/v1.17.2/stage9/full_pytest_9b_werror.log`；Ruff 350 files / mypy 186 source files / `check_release.py` 1.17.1 / quick UI `budgets_ok=true`）；9C 收口基线 **1410 passed / 4 skipped**（`-W error`，765.58s，代码 `2e02764`，日志 `.local/v1.17.2/stage9/full_pytest_9c_werror.log`；Ruff 355 files / mypy 186 source files / `check_release.py` 1.17.1 含当前事实校验 / quick UI `budgets_ok=true` / 原生 `--no-show` 冒烟 2,061 布局 0 finding）；9D 收口基线 **1411 passed / 4 skipped**（`-W error`，664.84s，代码 `e544ef8`，日志 `.local/v1.17.2/stage9/closeout_9d/full_pytest_9d_final.log`；Ruff 355 files / mypy 186 source files / `check_release.py` 1.17.1 / quick UI `budgets_ok=true` / 原生 `--no-show` 冒烟 2,061 布局 0 finding） |
| `docs/` | 项目文档、发布说明、变更日志、截图（见下方文档索引） |
| `packaging/` | PyInstaller spec / entry、Inno Setup 脚本、便携说明、安装验证脚本、winget / Scoop 清单 |
| `scripts/` | `release.ps1`、`check_release.py`、基准脚本、UI 截图审计、布局冒烟、清单生成 |
| `.github/` | CI 工作流与 Issue / PR 模板 |
| 根文件 | `README.md` / `README.en.md`、`CONTRIBUTING.md`、`SECURITY.md`、`LICENSE`、`pyproject.toml` |
| `dist/`（忽略） | 既有已发布 `v1.16.8` / `v1.16.5` 本地产物；不要覆盖 |
| `.local/`（忽略） | `libmpv/`、`validation-media/`、`v1.17.0/`（历史发布产物原样副本与证据）与 `v1.17.1/`（1.17.1 发布验证证据：pytest / coverage、布局冒烟、原生 150% 截图、`final-dist-release/` 发布构建与校验文件、隔离安装验证、基准 JSON；早期候选证据保留） |
| `.venv/`、`.dev-home/`（忽略） | 本地 Python 环境与开发运行数据 |

## 源码模块地图 `src/media_library/`

**入口与基础设施**

- `app.py` — 组装 `AppContext`、bootstrap、后台服务装配；`__main__.py` / `__init__.py` — 入口与版本。
- `database.py` — SQLite 迁移 v1–v25（v24 `recoverable_library_roots`：`library_roots.removed_at` 与仅约束活动根的身份唯一索引；v25 `reading_profiles_lists_game_progress`：阅读配置、有序队列、游戏完成状态与 `saved_filters` 智能合集列，见 [SCHEMA_V25.md](SCHEMA_V25.md)）；`settings.py` — 设置 schema 13（含全局阅读偏好、`remember_window_state`、`library_view_mode`、`reader_comic_immersive` 与 N-02 的 `reader_comic_direction` / `reader_comic_layout` / `reader_comic_fit` / `reader_comic_webtoon`）；`ui_state.py` — 窗口状态 schema 1 存储与屏幕夹取；`paths.py` / `json_store.py` / `credentials.py` — 路径、原子 JSON、Windows 凭据管理器。
- `activity.py` — 活动中心模型（`ActivityRecord` / `ActivityStore` / `ActivityService`、错误脱敏分类、`data/activity.json` 历史与取消 / 重试委托）；`undo.py` — 会话内批量回执与撤销令牌（`OperationReceipt` / `UndoOutcome` / `UndoToken` / `UndoService`，默认仅保留 1 条、无重做；N-12 起含 `game_progress` 状态切换令牌与回执）。
- `backup.py` / `portable_metadata.py` / `diagnostics.py` / `selfcheck.py` — 备份恢复、迁移快照、完整备份包（`.mlfull.zip` + manifest 哈希校验 + 恢复前安全包）与元数据 JSON 导入预览 / 合并（保留手填字段；v25 新表 `reader_profiles` / `reading_lists` / `reading_list_items` / `game_progress` 已纳入元数据导出）；N-11 `portable_metadata.py` 按源根相对路径只读生成 `.xmp` sidecar + `manifest.json`（目录或 ZIP，不修改源文件与 mtime，不写未确认 / 空字段）；脱敏诊断包、`--self-check`。
- `logging_setup.py` / `i18n.py` / `filters.py` / `image_plugins.py` / `update_check.py` — 日志、三语、过滤（含 N-05 智能合集：`SavedFilterService` 读写 `saved_filters` 的 `is_smart` / `sort_order` / `icon` 与 `payload_json` 内可选 `query`，并给出失效条件告警码）、AVIF/HEIF 注册、手动检查更新。

**馆藏与维护**

- `library/models.py` / `service.py` / `volumes.py` — 条目与根模型、扫描列表统计、卷状态；N-12 起 `LibraryItem` 带 `game_status` / `game_updated_at` / `game_last_started_at`，排序新增 `game_status` 与 `game_recent`（SQL 与内存路径一致），筛选新增 `game_status`（`all` / `unset` / 五状态）；`game_progress.py` — N-12 游戏完成状态服务（`GameProgressService` 读写 v25 `game_progress`、`set_status(null)` 删行、前后快照与 `progress_conflict` / `restore_progress_snapshot` 供会话撤销；`FILTER_GAME_STATUSES` / `GAME_PROGRESS_SORT_RANK`）。
- `identity.py` / `path_identity.py` / `filesystem.py` — 身份、路径规范化、自然排序、根内校验、共享目录项 stat 与链接判断。
- `fingerprint_index.py` / `maintenance.py` — 指纹索引与体检、根重定位、归位 / 撤销。
- `import_preview.py` / `scan_rules.py` — 导入预览与按根扫描忽略规则。
- `collections.py` / `inbox.py` / `moving.py` / `tagging.py` / `media_files.py` / `metadata_health.py` / `thumbnails.py` / `online_cache.py` — 虚拟合集、未分类、整理移动与撤销、标签（N-08 起合并标签时在同一事务内改写 `saved_filters` / 智能合集的 `tags` 与 `excluded_tags` 引用并去重）、媒体文件发现、体检、缩略图、持久候选缓存。
- 只读领域：`mixed/`（混合合集）、`images/`（图片与相册）、`storage/`（`inventory.py`、`disk_usage.py`、`duplicates.py`、`similar_images.py`）。
- `tasks/` — `center.py`（统一后台任务）、`jobs.py`（单飞 / 并发 / 进度 / 取消）、`pending.py`、`watcher.py`（目录监视）。
- `ui/main_window_session.py` — 窗口状态加载 / 防抖保存 / 详情栏开合与开关关闭清理；`ui/main_window_drop.py` — 文件夹拖放校验与覆盖提示；`ui/main_window_activity.py` — 活动入口、取消 / 重试路由与完成闪烁；`ui/activity_panel.py` — 活动行耗时 / 摘要 / 脱敏原因、最近记录与日志对话框；`ui/filter_chips.py` / `ui/selection_bar.py` / `ui/receipt_bar.py` — 筛选 chips、选中态操作条（默认宽单行 + 溢出菜单）与批量操作回执条。

**元数据 `metadata/`**

- `models.py` / `providers.py` / `service.py` — 数据契约、Provider 协议与 Registry / Matcher、DLsite 本地识别、绑定与字段合并。
- `online_sources.py` / `cache.py` — Steam / Bangumi / VNDB / TMDB 在线查询与 7 天 SQLite 候选缓存（存储访问在根模块 `online_cache.py`）。
- `dlsite_online.py` / `dlsite_sync.py` / `covers.py` — DLsite 公开只读 API 客户端、手动同步任务、封面校验与缓存。
- `local_sources.py` / `local_service.py` / `derivation.py` — 本地文件只读解析、候选写入、文件名正则派生规则。

**播放、阅读与全文搜索**

- `playback/engine.py` / `runtime.py` — libmpv 集成、字幕 / 章节 / ReplayGain / 截图 / 音量；`positions.py`、`history.py`、`completion.py`、`volumes.py`、`lrc.py`、`lab.py`、`sample_media.py`。
- `reader.py` — TXT / EPUB / DOCX / PDF（仅 locator 与扩展名，不解析 PDF）/ CBZ / ZIP 解析与阅读进度，含 N-02 的 `probe_comic_page_sizes`（轻量探测页面尺寸）与仅 Webtoon 追加 `scroll_ratio` 的 `comic_locator`；DOCX 使用标准库 ZIP + XML 解析并限制归档大小 / 条目 / 文本总长；PDF 由 `ui/pdf_reader_view.py` 的 QtPdf 只读视图渲染；`comic_layout.py` — 漫画方向 / 布局 / 适应归一化、宽图判定、单页 / 双页 / 漫画双页配对、RTL 视觉页序与适配尺寸纯逻辑；`reader_profiles.py` — N-03 阅读配置服务：标题推导系列键、条目 / 系列稀疏覆盖读写与合并、清除与损坏 JSON 回落；`reading_lists.py` — N-04 阅读 / 观看队列服务：队列 CRUD、成员增删 / 精确排序快照、进度与下一项关联查询（只读进度表）、缺失占位、会话撤销恢复与冲突校验；`search_index.py` — FTS5 实体搜索（trigram + 2 字 CJK 二元组短词表 `library_search_short`，索引版本写入 `app_meta`，失效回退 `LIKE`）。
- `text_sources.py` / `text_index.py` — 文本解析归一、分片、增量全文索引、绝对偏移与命中；同步维护 `library_text_search_short` 二元组短词表与稳定 chunk rowid。

**界面 `ui/`**

- 外壳：`main_window.py` 门面 + `main_window_{chrome,actions,catalog,detail,filters,fulltext,games,metadata,scan,base,session,drop,activity,commands}.py`；N-12 新增 `main_window_game_progress.py`（详情页游戏状态组合框、错误回执与撤销接线）；`detail_panel.py`（右侧详情面板构建，2026-12-23 从 `main_window_chrome.py` 抽出）；`flow_layout.py`（`FlowLayout` / `FlowRow` 折行布局，RV-18 用于详情面板按钮行）；`controllers/catalog_controller.py`、`settings_controller.py`、`metadata_controller.py`。
- 命令与菜单（阶段 6）：`command_registry.py`（`CommandContext` / `CommandSpec` / `CommandResolution` / `CommandRegistry`）、`endfield_menu.py`（QPainter / QProxyStyle 菜单）、`command_palette.py`（`Ctrl+K` 命令面板）、`shortcut_help_dialog.py`（`F1` 快捷键帮助）、`collections_workspace.py`（“合集”工作区与虚拟 / 混合 / 阅读队列三个二级页签，N-04 新增队列页签与队列条目打开信号）。
- 设计系统：`theme.py`、`endfield.py`、`endfield_style.py`、`endfield_widgets.py`、`endfield_polish.py`、`paint_kit.py`、`motion.py`、`list_rows.py`、`status_feedback.py`、`dialog_scaffold.py`、`dialog_base.py`、`dialog_utils.py`、`formatting.py`、`branding.py`。
- 页面与渲染：`library_view.py`（七列 `LibraryListModel` + 卡片 delegate + 紧凑表头 / 行代理 / `LibraryTableView`，N-07 起与网格视图继承 `ItemDragMixin` 支持多选拖拽）、`item_drag.py`（N-07 多选条目拖拽 MIME `application/x-media-library-item-ids` 编解码与 `ItemDragMixin`）、`tag_drop_bar.py`（N-07 主窗口底部紧凑标签投放栏与 chip 拖放 / 点击 / 键盘等价操作）、`cover_loader.py`（异步封面 / 图标加载与内存缓存）、`features/common/card_page.py`、`features/images/image_page.py`、`features/mixed/{mixed_page,mixed_manager_dialog}.py`、`features/storage/{disk_usage_panel,duplicates_dialog,similar_images_dialog}.py`。
- 对话框：`settings_dialog.py`（存储页 2 列 4 行：数据库备份 / 完整备份 / 恢复 / 完整恢复 / 导出元数据 / 导入元数据 / 导出便携元数据包 / 诊断；便携导出按钮调 `BackupService.export_portable_metadata(archive=True)` 并显示 `.xmp` 数量、跳过数量与路径）、`metadata_dialog.py`、`metadata_batch_dialog.py`、`metadata_health_dialog.py`、`local_metadata_dialog.py`、`metadata_derivation_dialog.py`、`fulltext_search_dialog.py`、`search_preview.py`（N-09 搜索结果预览窗格：更大字号命中片段、全部关键词高亮与上一处 / 下一处、路径 / 分类 / 大小与打开 / 显示文件夹 / 定位全文动作）、`fulltext_index_dialog.py`、`fulltext_hit_dialog.py`、`update_check_dialog.py`、`reader_dialog.py`（阅读器外壳、模式分派与位置持久化）、`reader_text_view.py` / `reader_comic_view.py` / `reader_pdf_view.py`（文本 / 漫画 / PDF 视图 mixin 与漫画异步解码 worker；`reader_comic_view.py` 当前 983 行，负责分页跨页 / RTL / 适应与布局切换）、`reader_comic_profile.py`（N-03 阅读配置 mixin：进入时按条目覆盖 > 系列覆盖 > 全局默认恢复、手动改动按系列稀疏写回、清除与设为全局默认）、`reader_comic_options.py`（9B-5 N-19 拆出的漫画选项菜单构建、Webtoon 方向 / 页型禁用 tooltip 规则、N-03 阅读记忆菜单区，及 9B-6 RV-32 底部提示剩余宽显示策略 `comic_hint_display_mode`）、`reader_comic_webtoon.py`（N-02 自绘纵滚动画布 `ComicWebtoonCanvas` 与 `ComicWebtoonView`）、`reader_comic_webtoon_view.py`（N-02 Webtoon 懒加载 / 缓存 / 滚动记忆 mixin，保持原文 1000 行以下）、`reading_queue_panel.py`（N-04 队列面板：队列 CRUD、成员列表进度 / 缺失占位、下一项、拖拽与上下移排序、回执发射）、`reading_queue_dialog.py`（N-04 继续菜单「阅读队列…」模态外壳，接受打开所选条目后由主窗口显式打开）、`reader_view_base.py`（视图 mixin 类型基座与共享辅助）、`pdf_reader_view.py`（QtPdf 只读 PDF 视图）、`continue_reading_dialog.py`、`book_picker_dialog.py`、`player_dialog.py`、`player_widgets.py`、`image_viewer.py`（有界异步解码与字节缓存；N-01 悬浮图形控件与两端停止导航）、`image_canvas.py`（N-01 抽出的缩放 / 平移图片画布 `ImageViewCanvas`，N-10 起含 `view_changed` 与 `apply_view` 同步视图，供查看器与多图对比复用）、`image_compare.py` / `image_compare_parts.py` / `image_compare_state.py`（N-10 多图对比：只读对话框、并排 / 叠加滑块 / 差异渲染部件、解码生命周期与状态 mixin）、`game_fullscreen_dialog.py` / `game_fullscreen_cards.py` / `gamepad_input.py`（N-12 游戏大屏：模态全屏对话框与显式启动 / 历史 / Esc 退出、自绘大卡片与响应式 1–3 列网格、XInput 手柄边沿动作轮询，无 DLL / 无手柄时静默回退）、`viewer_icons.py`（N-01 QPainter 矢量图标与可复用切角图标按钮）、`maintenance_dialog.py`、`import_preview_dialog.py`、`collections_dialog.py`、`collection_item_picker_dialog.py`（合集条目选择器，2026-12-23 从 `collections_dialog.py` 抽出，后者仍重新导出）、`collection_picker_dialog.py`（加入合集选择器）、`continue_watching_dialog.py`、`move_dialog.py`、`move_history_dialog.py`、`tag_manager_dialog.py`（N-08 起列表行可访问文本含原标签名与别名提示，描述为完整 tooltip）、`tag_picker_dialog.py`（N-08 起分配 / 三态筛选复选框带别名 tooltip、`accessibleDescription` 与 `accessibleName`，元数据只读 tooltip 合并元数据说明与别名）、`game_actions_dialog.py`、`game_history_dialog.py`、`bookmark_dialog.py`、`guide_dialog.py`、`roots_dialog.py`、`scan_rules_dialog.py`。

**静态资源**

- `assets/branding/` — `catgirl_icon_rounded_dark.ico`、`catgirl_icon_transparent.png`、来源说明 `README.md`。
- `assets/fonts/` — `Saira.ttf` + `Saira-OFL.txt`。
- `locales/{zh_CN,en,ja}.json` — 当前各 **2,216 keys**（N-02 新增 18 个漫画 key 至 2,027，阶段 9B-5 新增 `reader.comic.webtoon_fixed_tooltip` 至 2,028，N-03 新增 5 个阅读记忆菜单 key 至 2,033，N-04 新增 54 个队列界面 / 回执 / 撤销 key 至 2,087，N-05 新增 24 个智能合集侧栏 / 菜单 / 告警 key 至 2,111，N-06 新增 4 个标签三态 / 排除摘要 key 至 2,115，N-07 新增 13 个标签拖放 / 批量结果分因 key 至 2,128，N-09 新增 21 个搜索预览 key 至 2,149，N-10 新增 25 个多图对比与相似图片对比入口 key 至 2,174，N-11 新增 4 个 `settings.storage.export_portable*` key 至 2,178，N-12 新增 38 个游戏完成状态 / 筛选 / 排序 / 回执 / 全屏大屏 key 至 2,216），键集合与占位符一致；日语用字见 `docs/JAPANESE_UI_TERMINOLOGY.md`（废弃写法 0 命中、片假名字符占比当前 14.42%，P2-4 口径基线 14.28%）。

## 测试地图 `tests/`

- 基础设施：`test_database.py`、`test_settings.py`、`test_settings_v13.py`、`test_ui_state.py`、`test_stage3_activity.py`、`test_backup.py`、`test_full_backup_and_metadata_import.py`、`test_portable_metadata.py` / `test_portable_metadata_ui.py`（N-11 便携元数据包：目录 / ZIP 结构、XMP 字段与源文件指纹不变、Unicode 路径与跳过项、三语设置入口）、`test_game_progress.py` / `test_game_progress_ui.py` / `test_game_fullscreen.py`（N-12 游戏包：状态服务与撤销冲突、筛选 / 排序与便携导出、详情 / 筛选 / 混合合集 / 三语 UI、全屏键盘 / 手柄焦点与三语布局审计）、`test_ci_alignment.py`、`test_diagnostics.py`、`test_selfcheck.py`、`test_version.py`、`test_i18n.py`、`test_credentials.py`。
- 馆藏 / 维护：`test_library.py`、`test_root_removal.py`、`test_incremental_indexing.py`、`test_identity.py`、`test_maintenance.py`、`test_fingerprint_index.py`、`test_import_preview.py`、`test_scan_rules_dialog.py`、`test_moving.py`、`test_collections.py`、`test_mixed_collections.py`、`test_image_catalog.py`、`test_storage_inventory.py`、`test_similar_images.py`。
- 元数据：`test_metadata.py`、`test_metadata_providers.py`、`test_online_metadata.py`、`test_online_sources_dlsite.py`、`test_dlsite_online.py`、`test_dlsite_sync.py`、`test_local_metadata.py`、`test_local_metadata_ui.py`。
- 播放 / 阅读 / 搜索：`test_playback*.py`、`test_reader.py`、`test_reader_dialog.py`（含 G1 字号、G2 DOCX、G3 PDF、G4 漫画双模式与异步解码、N-02 跨页 / RTL / 适应 / 选项菜单 / Webtoon 懒加载与位置恢复）、`test_reader_profiles.py` / `test_reader_profiles_ui.py`（N-03 服务与阅读器 UI 记忆）、`test_reading_lists.py` / `test_reading_queue_ui.py`（N-04 队列服务、进度联动、会话撤销与队列界面 / 布局审计）、`test_image_viewer.py`（含 PF-5 异步 / 预览 / 字节缓存 / 关闭取消 / N-01 悬浮控件与两端停止）、`test_image_compare.py` / `test_image_compare_ui.py`（N-10 多图对比三模式、同步缩放平移、差异与叠加像素断言、关闭取消解码、三语三主题最小尺寸布局审计与图片页 / 相似图片入口，辅助 `image_compare_helpers.py`）、`test_viewer_icons.py`（矢量图标绘制与按钮状态）、`test_media_dialogs.py`、`test_fulltext_stage6.py`、`test_search_preview.py`（N-09 搜索预览、关键词循环、响应式抽屉、动作路由与三语布局审计）、`test_short_search_index.py`（P2-2 二元组短词表与安全回退）、`test_continue_reading_dialog.py`、`test_book_picker_dialog.py`、`test_playback_volumes.py`。
- UI 与设计守卫：`test_ui_stage1_guards.py`、`test_ui_stage4_ui2.py`、`test_ui_stage6_commands.py`、`test_undo_receipts.py`、`test_compact_view.py`、`test_ui_typography.py`、`test_ui_layout_audit.py` + `ui_layout_audit.py`、`test_flow_layout.py`、`test_ui_list_rows.py`、`test_status_feedback.py`、`test_window.py`、`test_window_chrome.py`、`test_ui_entry_tightening.py`、`test_import_drop.py`、`test_stage3_activity.py`、`test_library_view_polish.py`、`test_catalog_async.py`、`test_cover_loader.py`、`test_benchmark_ui.py`、`test_empty_state_layout.py`、`test_phase3_ui.py`、`test_phase7_*.py`、`test_workflow_ui.py`、`test_tag_drag_drop.py`（N-07 拖拽打标与失败原因分组）、`test_tag_hierarchy_alias_acceptance.py`（N-08 标签层级 / 别名在筛选、搜索、合并、重命名、删除、智能合集、导入导出与备份中的联动及三语 UI 无障碍验收）。
- 打包：`test_packaging_installer.py`。

## 打包、脚本与文档

- `packaging/`：`build.ps1`（PyInstaller onedir + libmpv / 许可 / 便携 zip + Inno）、`media_library.spec`、`entry.py`、`MediaLibrary.iss`（UTF-8 BOM）、`verify_install.ps1`、`README-PORTABLE.txt`、`winget/` 与 `scoop/` 清单。
- `scripts/`：`release.ps1`（校验 / 测试 / 构建 / 可选发布）、`check_release.py`（版本一致性 + RV-37 数据库 / 设置 schema 与三语键数「当前事实」锚点校验）、`benchmark_ui.py`（PF-6 UI / 交互基准与 quick 预算门禁）、`benchmark_search.py`（P2-2 短词索引 vs LIKE）、`coverage_trend.py`（关键服务覆盖率趋势与回退门禁）、`fetch_ci_libmpv.py`（CI 打包冒烟取 libmpv 运行库）、`benchmark_large_library.py`、`benchmark_v1168.py`、`benchmark_v1170.py`、`benchmark_v1170_large.py`、`ui_audit_shots.py`（`shot()` 内嵌 `audit_layout`、支持 `--only` 与 `--strict-audit` 失败非零退出及审计汇总 JSON）、`ui_layout_smoke.py`（默认含 23 个工具对话框 + RV-36 场景，`--dialogs` 可选工具 / 场景名，支持 `--no-show` 原生零弹窗冒烟并输出汇总 JSON）、`generate_package_manifests.py`。
- 文档索引：
  - 文档总索引与维护约定：[README.md](README.md)（分层、权威顺序、单一事实来源与更新触发条件）
  - 项目思路：[ARCHITECTURE.md](ARCHITECTURE.md)；决策：[DECISIONS.md](DECISIONS.md)；路线：[ROADMAP.md](ROADMAP.md)；已交付历史：[ROADMAP_HISTORY.md](ROADMAP_HISTORY.md)
  - 设计：[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)；日语术语：[JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)；开发流程：[../CONTRIBUTING.md](../CONTRIBUTING.md)
  - 覆盖率基线：[coverage_baseline.json](coverage_baseline.json)（CI `scripts/coverage_trend.py` 对照）
  - 元数据：[METADATA.md](METADATA.md)；打包：[PACKAGING.md](PACKAGING.md)；基准：[BENCHMARK.md](BENCHMARK.md)
  - 变更：[CHANGELOG.md](CHANGELOG.md)、[releases/v1.17.1.md](releases/v1.17.1.md)、[releases/v1.17.0.md](releases/v1.17.0.md)
  - 合规：[../SECURITY.md](../SECURITY.md)、[../LICENSE](../LICENSE)、[THIRD_PARTY.md](THIRD_PARTY.md)、[CODE_SIGNING.md](CODE_SIGNING.md)
  - 内部交接（本地忽略，不提交）：`docs/HANDOFF.md`

## 本地发布证据（`.local/`，不提交）

- `.local/v1.17.0/final-dist/`：已发布 v1.17.0 产物的原样副本（安装器 `MediaLibrary-Setup-1.17.0.exe` 94,241,874 B / `6b838dd3…842b46`；便携包 `MediaLibrary-1.17.0-portable.zip` 132,752,538 B / `4b5bd959…ccd18f`；`MediaLibrary/` 目录；`SHA256SUMS.txt`），与 GitHub Release 资产一致。
- `.local/v1.17.0/` 最终证据：`final_build.log`、`final_full_pytest.log`、`final_frozen_selfcheck.json`、`final_source_selfcheck.json/.log`、`final_install_verify.log`、`final_variant_compile.log`、`final_winget_validate.log`、`final_shots_dark_rerun.log`、`layout_smoke_win_all.log`、`bench_large_{10000,30000,50000,all}.json` 与 `ui_audit/` 六套纯 PNG 截图；`final-verify-variant/` 与 `make_verify_variant_final.py` 保留用于复现隔离安装验证。
- `.local/v1.17.1/`：1.17.1 已发布（未签名）验证证据：`pytest_coverage_release.log`、`coverage_release.json`、`ui_smoke_release.log` / `ui_audit_smoke_release/`、`viewer_final_shots/`、`final_build_20261223.log` + `final-dist-release/`（安装器、便携 zip、`SHA256SUMS.txt`、冻结目录）、`final_frozen_selfcheck.json`、`final-verify-variant/` + `final_install_verify.log` + `install-verify-release/`（隔离安装验证 PASS）、`benchmark_ui_takeover_quick.json`；早期候选的 `final-dist/`、`pytest_final.log`、`coverage_final.json`、`ui_smoke.log` + `ui_audit_smoke/`、`verify-variant/` + `install-verify/`、`benchmark_ui_50000.json` 与原生 150% 截图保留为历史。`final-dist-release/` 是 GitHub Release 发布字节的本地副本。
- `.local/libmpv/`：libmpv 运行库与许可；`.local/validation-media/`：合成测试媒体。
- `.local/stage5/`：阶段 5 证据（onedir 冻结构建 `dist/MediaLibrary` 与 `build_verify.log`、冻结自检 home、`capture_comic.py` 与 `comic_shots_1` / `comic_shots_1_5` 共 48 张截图、全量测试日志）；`.local/ui_bench/benchmark_ui_quick_stage5.json`；`.local/pdf_probe/`（QtPdf PyInstaller 探针）。
- `.local/stage6/`：阶段 6 证据（`shots/<lang>_<theme>_<tag>/` 12 组截图、`layout_audit.jsonl` 与临时 `audit_stage6.py`、全量测试日志 `full_pytest_pass.txt`）。
- 已清理：旧 `final-dist-prev`、阶段报告 / 设计简报、旧日志、一次性脚本、历史构建副本与审计 `home/_work` 目录。
