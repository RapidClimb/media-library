# 项目思路与架构

> 面向维护者与接手开发者。本文回答三个问题：Media Library 为什么这样设计、系统由哪些部分组成、数据如何流动。具体文件位置见 [PROJECT_MAP.md](../reference/PROJECT_MAP.md)，已确认决策见 [DECISIONS.md](DECISIONS.md)。

## 1. 项目定位

Media Library 是一个**本地优先的 Windows 桌面媒体馆藏**，服务于个人硬盘上散落的游戏、番剧、视频、图片、音声作品和网站书签。目标不是再做一个下载器或媒体服务器，而是给已有目录建立一个统一、可搜索、可播放、可维护的界面。

核心思路：

1. **不整理也能入库**：以顶层文件 / 文件夹为条目建立索引，不要求重命名、迁移或导入；现有目录结构就是用户的数据组织方式。
2. **索引与媒体分离**：SQLite（`library.db`）保存馆藏、标签、元数据、进度与历史；媒体文件始终留在原处，数据库损坏可由备份恢复。
3. **默认只读，写入需确认**：扫描、体检、去重、相似图片、导入预览只读；元数据候选、整项移动、数据库恢复等写入路径都必须由用户触发并可追溯 / 撤销。
4. **本地优先与隐私**：无账号、无遥测；除用户主动触发的在线元数据与检查更新外不需要联网；凭据进入 Windows 凭据管理器。
5. **保守的文件边界**：不自动重命名、不自动搬移、不覆盖同名文件、不碰 DRM；跨盘移动先复制校验再删除来源。
6. **一套清晰的界面系统**：工业机能风自绘控件 + 浅色 / 深色主题 + 三语，所有状态、空态、错误与高 DPI 都作为产品质量的一部分。

## 2. 领域模型

| 领域 | 核心对象 | 说明 |
|---|---|---|
| 馆藏 | `library_roots` / `library_items` | 顶层文件或文件夹为一个条目；按“卷标识 + 相对路径”定位，离线保留历史与封面。六个大类：游戏、番剧、视频、图片、音声、书签。 |
| 虚拟合集 | `collections` / `collection_items` | 多对多逻辑合集，不移动文件；汇总时长、完成度、封面与评分。 |
| 混合合集 | `mixed/` | 独立一级目录，可扫描 `混合合集\` 或引用已有馆藏；成员在原分类隐藏，仍出现在全部馆藏与搜索。 |
| 标签 | `tags` / `item_tags` / `bookmark_tags` | 单父标签树、别名、合并；手动标签与元数据标签分离，重刮不覆盖手动标签；合并标签时同步改写 `saved_filters` / 智能合集中的标签引用，别名提示并带有无障碍名称与说明。 |
| 元数据 | `item_metadata_fields` / `item_metadata_links` | 按字段合并，优先级 `手动 > 本地 > 来源 > 占位`；来源绑定保留置信度与原因。 |
| 播放 / 阅读 | `playback_sessions`、`game_sessions`、`reading_positions` 等 | 播放位置、历史、完播状态、游戏计时与阅读进度；v25 新增 `reader_profiles`（条目 / 系列阅读配置）、`reading_lists` / `reading_list_items`（有序阅读 / 观看队列）与 `game_progress`（游戏完成状态），并为 `saved_filters` 追加智能合集列；v26（v1.17.3 阶段 1）为 `library_items` 追加 `is_ignored` 忽略保留状态，并新增 `operations` / `operation_resources` 持久操作日志（见 [SCHEMA_V26.md](SCHEMA_V26.md)）。 |
| 全文索引 | `text_sources` / `library_text_search` / 短词表 | 从 TXT / EPUB / 字幕 / LRC / NFO 提取文本并分片，FTS5 检索；v23 增加绝对偏移映射用于阅读器定位；阶段 7 为 2 字 CJK 词增加惰性可重建的 `library_text_search_short` / `library_search_short` 二元组短词表，索引版本写入 `app_meta`（不改 schema v24），失效时回退 `LIKE`。 |
| 维护 | 指纹索引、体检、移动历史、重复 / 相似查找、重复页检查、暂不可用缓冲区 | 指纹归位、根重定位、导入预览、扫描规则、可撤销移动；重复 / 相似查找只读；N-14 `unavailable.py` 以只读快照集中列出卷未挂载 / 根路径缺失 / 条目缺失 / 移动中条目并保留原有关联数据，根或卷恢复后自动重扫归位，不误判为永久删除；N-15 `duplicate_pages.py` 对 CBZ / ZIP 漫画页与 PDF 页做只读指纹比对并输出重复组与页码，不删除页面也不改写归档 / PDF。 |
| 基础设施 | 设置、会话与活动状态、备份、诊断、自检、任务、缓存 | `settings.py`（schema 13）、`ui_state.py`、`activity.py`、`backup.py`、`diagnostics.py`、`selfcheck.py`、`tasks/`、`online_cache.py`。`user_data.py` 是 `data/` 下持久资产的唯一声明清单 `USER_DATA_SPECS`（`UserDataSpec` 字段：id、相对路径、文件 / 目录、是否用户资产、完整备份策略及起始版本、恢复策略、是否可选、校验器、敏感级别、清理归属）：新增 `data/` 资产时只需加一条 spec 并由拥有它的服务读写，`backup.py` / `diagnostics.py` / `selfcheck.py` 与书签图标目录均从清单派生，`tests/test_user_data.py` 的覆盖测试会在新增资产未登记时失败。`backup.py` 同时负责完整备份包 `.mlfull.zip`（清单 v2：manifest + 数据库 + 设置 / 音量 + `covers/` + `bookmark_icons/`；仍兼容读取 v1）与带冲突预览的元数据 JSON 导入；`portable_metadata.py`（N-11）负责只读 XMP sidecar + `manifest.json` 便携元数据包导出（目录或 ZIP，不写回源文件）。 |

## 3. 分层架构

```text
┌──────────────────────────────────────────────────────────────┐
│ 表示层 ui/                                                    │
│ MainWindow mixins · 馆藏 / 图片 / 混合页 · 对话框 · 设计系统      │
└───────────────┬──────────────────────────────────────────────┘
                │ 调用服务、订阅信号；不直接写 SQL / 文件
┌───────────────▼──────────────────────────────────────────────┐
│ 应用服务层                                                    │
│ library · metadata · playback · reader · text_index/search    │
│ collections · mixed · images · storage · maintenance · tasks   │
│ activity（观察任务事件流、脱敏历史与取消 / 重试委托）             │
└───────────────┬──────────────────────────────────────────────┘
                │ 领域对象、事务、作业取消 / 进度
┌───────────────▼──────────────────────────────────────────────┐
│ 基础设施与适配器                                               │
│ database(SQLite v26) · settings · paths · json_store · backup  │
│ credentials · logging · i18n · image_plugins · update_check    │
│ libmpv / Windows Job Object / Pillow / 在线 Provider           │
└──────────────────────────────────────────────────────────────┘
```

- **表示层**：`main_window.py` 是门面，按职责拆成 `main_window_*.py` mixin（含会话恢复 `session`、拖放导入 `drop` 与活动入口 `activity`）；重对话框复用 `dialog_scaffold.py`、`list_rows.py` 与 `status_feedback.py`。UI 不直接执行 SQL；大库目录查询经 `CatalogController.query_page` 投递到有界 `JobManager` 后台作业并用信号回主线程，其余后台任务通过 `TaskCenter` / `JobManager` + 信号回到主线程。活动入口只订阅 `TaskCenter.job_event` 并由 `ActivityService` 记录，不另建调度器。漫画阅读器把布局 / 适配纯逻辑放在 `comic_layout.py`，Webtoon 画布与 mixin 分别在 `ui/reader_comic_webtoon.py` / `ui/reader_comic_webtoon_view.py`，分页视图在 `ui/reader_comic_view.py`，选项菜单构建与 Webtoon 方向 / 页型禁用规则在 `ui/reader_comic_options.py`。
- **应用服务层**：领域逻辑与文件访问集中于此；`media_files.py`、`identity.py`、`path_identity.py`、`filesystem.py` 统一路径身份、排序、目录项与链接判断。只读领域（`images/`、`mixed/`、`storage/`）不提供删除 / 清理能力。
- **基础设施层**：`database.py` 负责迁移与连接（N-19 起 v1–v26 迁移定义原样放在 `schema_migrations.py`，`database.py` 为 152 行连接 / 迁移门面）；`paths.py` 决定运行根（冻结态为 exe 上两级，开发态为 `.dev-home/`，可由 `MEDIA_LIBRARY_HOME` 覆盖）；`backup.py` 在迁移前创建并校验快照。
- **外部适配**：`playback/` 封装 libmpv；`games.py` 用 Windows Job Object 跟踪进程树（N-19 起进程跟踪拆到 `game_process.py`）；`image_plugins.py` 容错注册 AVIF / HEIF；`metadata/` 封装本地解析与在线来源。

## 4. 关键数据流

1. **扫描 → 馆藏**：`LibraryService.scan()` 只读遍历活动根目录（`library_roots.removed_at IS NULL`）→ 识别顶层条目与卷状态 → 更新 `library_items`（新增 / 变更 / 缺失保留）；搜索元数据只对新增 / 搜索字段变化 / 删除项分批写入 `library_search`（`insert_items` / `sync_items` / `remove_items`，400 条一批），无变化扫描不重建索引；根内封面发现复用目录列表缓存并跳过未变化文件夹 → 主窗口刷新模型（异步分页）；指纹与全文索引在后台增量刷新。移出目录只标记 `removed_at`，保留条目与关联数据；重新添加同一目录时恢复原根与全部关联数据。启动扫描延后到首帧后的 50 ms 定时器，避免与首屏绘制争资源。
2. **元数据**：查询（手动 / 本地文件 / 在线来源）→ 生成候选 → 用户确认绑定 → 写入 `origin='provider'` 或 `local` 字段 → `MetadataService.effective()` 按优先级合并；封面按 `手动 > 来源 > 本地 > 占位` 缓存，不覆盖手动字段。
3. **全文搜索**：`text_sources.py` 解析并归一文本 → `text_index.py` 按轻量投影发现变化、25 条一批写入 FTS5 并保存绝对偏移；解析在写事务外完成，单源失败用 SAVEPOINT 隔离，取消保留已提交批次并可在下次续接；写入时同步维护 2 字 CJK 二元组短词表 `library_text_search_short`，索引版本记录在 `app_meta`，缺表或版本失效时重建重试，查询异常安全回退 `LIKE` → 用户搜索（后台线程、可取消）→ 命中后：TXT / EPUB 打开阅读器定位高亮；字幕 / LRC / NFO 打开只读片段对话框；文件缺失给出提示。元数据搜索同理：`search_index.py` 的 trigram 表服务 ≥3 字查询，惰性 `library_search_short` 短词表服务 2 字 CJK 词（ASCII 2 字仍走慢扫描 / 提示），混合查询对两者结果取交集；`ensure()` 以 `app_meta` 版本号做 O(1) 校验而不在每次查询做全库计数。
4. **整理与维护**：导入预览只读分析 → 用户确认后写入；馆藏体检基于指纹查找同分类候选 → 用户确认归位，可撤销；整理移动同盘重命名、跨盘复制校验后删除来源，全程写 `move_history`。
5. **播放 / 阅读**：播放器成功载入后开始会话，结束 / 切换 / 退出时结算；游戏通过 Job Object 统计活动进程数归零时结束会话；阅读进度按“条目 + 相对路径”保存，全局版式偏好（含漫画方向 / 布局 / 适应 / Webtoon）写入全局设置；漫画 Webtoon 位置额外保存 `scroll_ratio`，分页 locator 保持 `{"kind":"comic","index":n}`。
6. **备份与自检**：迁移前自动生成并校验 `library-pre-migration-*.db`；完整备份 `backup_full()` 先通过 `VACUUM INTO` 生成临时库并把设置 / 音量 / 封面 / 书签图标全部复制到私有临时快照，再仅从快照计算清单 `manifest.json`（每文件 size / sha256）并打包为 `.mlfull.zip`（当前版本 v2；v1 只含数据库 / 设置 / 音量 / 封面；日志、缩略图、截图与导出不纳入），创建端复用恢复端结构校验、检查 manifest 序列化大小 / 条目数 / 2 GiB 上限，写后重新打开 ZIP 逐项校验条目、大小与哈希后原子落盘；`restore_full_backup()` 先完整校验版本、路径、文件、哈希与清单校验器，再生成 `full-pre-restore-*.mlfull.zip` 安全备份，最后用 SQLite backup API 恢复数据库并原子替换设置 / 音量 / 封面；元数据 JSON `preview_metadata_import()` / `import_metadata()` 先匹配条目与字段，手填 `manual` 字段冲突只预览不覆盖，事务内 upsert 后刷新搜索索引；`--self-check` 在隔离 home 中检查版本、schema、翻译完整性、清单有效性、libmpv、AVIF / HEIF 与数据库完整性，输出 `data/self-check.json`；脱敏诊断包按清单输出 `user_data` 摘要（只含 id、策略与存在性 / 普通目录文件数，不输出路径、文件名或敏感资产内容）。
7. **目录查询与绘制**：馆藏 ≤1000 条同步刷新以保持低延迟；超过阈值时输入防抖 160 ms，在后台按 SQL 排序 / 分页查询（`CatalogPageQuery`，每页 300），过期或取消的结果直接丢弃，结果在主线程应用并保留选中与滚动；根解析结果与合集 / 混合合集徽标集合按 revision 缓存，计数查询跳过投影专用 JOIN。`LibraryCardDelegate.paint()` 只读内存封面缓存，未命中按稳定 key 与设备像素比排入 `CoverArtLoader` 的 `JobManager`（最新请求优先、全局 `cover_art=2`）；缩略图生成按目标路径单飞，失败 / 取消不写 `(0,0)` 负缓存。
8. **会话与活动**：开启“记住窗口状态”时，`UiStateStore` 读写 `data/ui_state.json`（schema 2，窗口几何 / 最大化 / 屏幕，并按导航分类与混合合集页分别记忆视图模式（卡片 / 紧凑）、排序键与方向、7 列紧凑列宽与详情栏开合；顶层 `detail_panel_collapsed` 保留为旧数据 / 缺失分类 fallback）；旧 schema 1 自动迁移并重写，坏条目按字段清洗、根损坏或未知版本安全回退；布局改动 / 详情栏开合 / 列宽拖动防抖或立即保存，屏幕越界夹取后自定义列宽仍保持；关闭开关停止保存并清除该文件。`ActivityService` 观察 `TaskCenter.job_event`（含 `JobManager` 的 queued / started / progress / finished / failed / cancelled 事件），把活动与最近 50 条结束摘要写入脱敏的 `data/activity.json`，仅在主线程更新活动面板；取消 / 重试委托既有任务入口，启动时把遗留未完成任务标记为上次运行中断。

## 5. 工程护栏

- **线程与取消**：长任务（扫描、混合扫描、全文索引、指纹、元数据、在线查询、相似图片、封面解码）走后台 `JobManager`，支持进度、取消、去重与单飞；进程级门控保证 `heavy_disk=1`、`cover_art=2` 跨所有 `JobManager` 生效，单队列待执行上限 128，取消保留安全任务的已完成结果；过期结果丢弃。
- **事务与恢复**：跨表写入用事务；备份 / 恢复与 JSON 导出 / 导入独立于 UI；完整恢复先校验完整包再生成安全备份，失败不修改现有数据库 / 设置 / 封面；迁移失败不继续启动。
- **失败隔离**：单个在线 provider 或图片插件失败只记录日志和状态，不影响其他功能；所有外部文本按上限截断。
- **测试分层**：服务层单元 / 迁移 / 集成测试 + 离屏 Qt 布局审计 + 真机多 DPI 冒烟 + 隔离安装 / 自检 / 升级 / 卸载验证；合成基准区分服务层 / SQLite 与离屏 Qt 交互测量（`scripts/benchmark_ui.py`），只衡量趋势。
- **发布纪律**：版本唯一来源为 `__version__`；`CHANGELOG.md`、`releases/vX.Y.Z.md`、清单哈希与文档一致；未获授权不改写 Git 历史、不发布。

## 6. 非目标与边界

- 不做实时文件监控（启动 / 手动扫描已足够），不做自动整理 / 定时移动。
- 不绕过 DRM、登录、年龄确认或验证码；不抓取 DLsite 商品页面。
- 不做媒体服务器、云同步、账号体系或遥测。
- 不自动检查更新、不自动下载安装更新；不做插件系统。代码签名**不纳入 v1.17.1**（2026-12-22 维护者决定，继续未签名；评估见 [CODE_SIGNING.md](../guides/CODE_SIGNING.md)）。
- 不支持 macOS / Linux、CBR / RAR、MOBI / AZW3；PDF 仅只读查看（无编辑 / 批注 / 表单 / JavaScript / 全文搜索，见 ROADMAP G3）。

## 7. 当前基线

| 项目 | 值 |
|---|---|
| 版本 / 状态 | 源码 `1.17.2`（2026-12-26 已正式发布，未签名；annotated tag `v1.17.2` → `a4ff250`，[GitHub Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.2) / GitHub Latest）；上一正式发布 `1.17.1`（2026-12-23，未签名；annotated tag `v1.17.1`，发布构建基于 `77810d6`）；再早 `1.17.0`（2026-12-21） |
| 数据库 / 设置 schema | v26 / v13 |
| 翻译 | `zh_CN` / `en` / `ja` 当前各 2,372 keys（P2-4 片假名优化基线 2,009 keys / 14.28%，N-02 至 2,027，阶段 9B-5 新增 `reader.comic.webtoon_fixed_tooltip` 至 2,028，N-03 新增 5 个阅读记忆菜单 key 至 2,033，N-04 新增 54 个队列界面 / 回执 / 撤销 key 至 2,087，N-05 新增 24 个智能合集侧栏 / 菜单 / 告警 key 至 2,111，N-06 新增 4 个标签三态 / 排除摘要 key 至 2,115，N-07 新增 13 个标签拖放 / 批量结果分因 key 至 2,128，N-09 新增 21 个搜索预览 key 至 2,149，N-10 新增 25 个多图对比与相似图片对比入口 key 至 2,174，N-11 新增 4 个便携元数据包设置 key 至 2,178，N-12 新增 38 个游戏完成状态 / 筛选 / 排序 / 回执 / 全屏大屏 key 至 2,216，N-13 新增 44 个重复 / 相似图片决策与只读清理清单 key 至 2,260，N-14 新增 39 个暂不可用缓冲区 / 根状态 / 在途移动 key 至 2,299，N-15 新增 36 个 `duplicate_pages.*` / `tools.duplicate_pages*` / `activity.task.comic_pages` key 至 2,335，N-16 无新增 key，复用并更新 `settings.session.hint` / `remember` / `remember_hint` 文案（仍 2,335），N-17 新增 36 个 `onboarding.*` 启动向导 / 扫描回执 key 至 2,371；当前片假名占比见 `docs/architecture/JAPANESE_UI_TERMINOLOGY.md`） |
| 源码 / 测试 | 文件计数见 [STATUS.md](../STATUS.md) 的自动生成指标（以下沿革数字均为当时快照；RV-38–RV-42 未新增源文件：标签增量搜索索引同步、零引用死代码与失效 noqa 清理（启用 `RUF100`）、排序键 / 设置 setter / 播放属性 helper 收口、位置选择器 `PositionPickerDialog` 与决策对话框 `DecisionDialogBase` 基类、`list_items` / `mixed.scan` / `text_index.refresh` / `settings.load` 拆分，`pyproject.toml` 新增 `[tool.mypy] check_untyped_defs = true`；N-18 无新源文件（只改 `scripts/benchmark_ui.py` 与 `docs/reference/BENCHMARK.md`）；N-19 拆出 52 个内聚模块：`schema_migrations`、`game_process`、`import_{models,discovery,commit}`、`reader_{models,epub,docx,comic,positions}`、`tag_{models,base,catalog,links}`、`maintenance_{common,relocate,undo}`、`mixed/service_{common,scan,read,write}`、`library/service_{common,queries,rows}`、`ui/endfield_{buttons,chrome,labels,telemetry}`、`ui/player_dialog_{build,options,playback,media,extras,common}`、`ui/settings_dialog_{build,widgets,actions,storage,common}`、`ui/main_window_filter_state` / `ui/main_window_selection` / `ui/main_window_tag_filter`、`ui/maintenance_dialog_{build,populate,actions,common}`、`ui/main_window_catalog_{view,empty,common}`、`ui/import_preview_dialog_build`、`ui/library_grid_view` / `ui/library_table_delegates`，拆后全仓无 ≥1000 行源文件、最大 `ui/reader_comic_view.py` 983 行；2026-12-23 结构整理 +6，8B-1 新增 `ui/flow_layout.py`，N-02 新增 `comic_layout.py` / `ui/reader_comic_webtoon.py` / `ui/reader_comic_webtoon_view.py`，阶段 9B-5 N-19 拆出 `ui/reader_comic_options.py`，N-03 新增 `reader_profiles.py` 与 `ui/reader_comic_profile.py`，N-04 新增 `reading_lists.py` / `ui/reading_queue_panel.py` / `ui/reading_queue_dialog.py`，N-07 新增 `ui/item_drag.py` 与 `ui/tag_drop_bar.py`，N-09 新增 `ui/search_preview.py`，N-10 新增 `ui/image_compare.py` / `ui/image_compare_parts.py` / `ui/image_compare_state.py`，N-11 新增 `portable_metadata.py`，N-12 新增 `game_progress.py` / `ui/gamepad_input.py` / `ui/game_fullscreen_cards.py` / `ui/game_fullscreen_dialog.py` / `ui/main_window_game_progress.py`，N-13 新增 `storage/decisions.py` / `ui/features/storage/decision_flow.py` / `ui/features/storage/cleanup_list_dialog.py`，N-14 新增 `unavailable.py` / `ui/unavailable_page.py` / `ui/main_window_unavailable.py`，N-15 新增 `duplicate_pages.py` / `ui/features/storage/duplicate_pages_dialog.py`，N-17 新增 `onboarding.py` / `ui/scan_receipt.py` / `ui/first_run_wizard.py` / `ui/main_window_onboarding.py`，N-18 无新测试文件（`test_benchmark_ui.py` 新增 2 项），N-19 无新测试文件（仅同步 5 个既有测试的补丁点 / 守卫白名单））；当前测试文件计数见同一指标（2026-12-27 审阅修复新增 `test_filesystem.py`；N-02 时 121 个，阶段 9B 新增 2 个阅读器测试文件，阶段 9C 新增 4 个，N-03 新增 `test_reader_profiles.py` 与 `test_reader_profiles_ui.py`，N-04 新增 `test_reading_lists.py` 与 `test_reading_queue_ui.py`，N-05 新增 `test_smart_collections.py` 与 `test_smart_collections_ui.py`，N-06 新增 `test_tag_tri_state_filter.py`，N-07 新增 `test_tag_drag_drop.py`，N-09 新增 `test_search_preview.py`，N-08 新增 `test_tag_hierarchy_alias_acceptance.py`，N-10 新增 `test_image_compare.py` 与 `test_image_compare_ui.py`（另含辅助 `tests/image_compare_helpers.py`），N-11 新增 `test_portable_metadata.py` 与 `test_portable_metadata_ui.py`，N-12 新增 `test_game_progress.py` / `test_game_progress_ui.py` / `test_game_fullscreen.py`，N-13 新增 `test_cleanup_decisions.py` / `test_cleanup_decision_ui.py`，N-14 新增 `test_unavailable.py` / `test_unavailable_ui.py`，N-15 新增 `test_duplicate_pages.py` / `test_duplicate_pages_ui.py`（另含辅助 `tests/duplicate_page_fixtures.py`），N-16 新增 `test_layout_memory.py`（未新增源文件），N-17 新增 `test_first_run_wizard.py`）；阶段 7 基线 1155 passed / 4 skipped（418.52s，覆盖率 85.19%）；1.17.1 早期候选（`5732ee6`）1155 passed / 4 skipped（453.65s，覆盖率 85.16%）；2026-12-23 发布基线 **1167 passed / 4 skipped**（`-W error`，341.51s；分支覆盖率 **85.26%**，175 files，13 个关键服务相对基线均无回退）；关键服务基线见 `docs/coverage_baseline.json`；1B 前置基线 **1221 passed / 4 skipped**（`-W error`，453.78s，本地提交 `16cb138`）；N-02 基线 **1238 passed / 4 skipped**（`-W error`，437.22s，本地提交 `0e6e2b5`；Ruff 347 files、mypy 185 source files、`check_release.py` 1.17.1）；9B 收口基线 **1336 passed / 4 skipped**（`-W error`，496.53s，代码 `6984a1d`；Ruff 350 files、mypy 186 source files、`check_release.py` 1.17.1、quick UI `budgets_ok=true`）；9C 收口基线 **1410 passed / 4 skipped**（`-W error`，765.58s，代码 `2e02764`；Ruff 355 files、mypy 186 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；9D 收口基线 **1411 passed / 4 skipped**（`-W error`，664.84s，代码 `e544ef8`；Ruff 355 files、mypy 186 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-03 收口基线 **1457 passed / 4 skipped**（`-W error`，634.52s，代码 `b01f94f`；Ruff 359 files、mypy 188 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-04 收口基线 **1482 passed / 4 skipped**（`-W error`，711.46s，代码 `b45056e`；Ruff 364 files、mypy 191 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-05 收口基线 **1492 passed / 4 skipped**（`-W error`，631.36s，代码 `f2cd08b`；Ruff 366 files、mypy 191 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-06 收口基线 **1497 passed / 4 skipped**（`-W error`，899.65s，代码 `10c3369`；Ruff 367 files、mypy 191 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-07 收口基线 **1502 passed / 4 skipped**（`-W error`，999.97s，代码 `b69fb5d`；Ruff 370 files、mypy 193 source files、`check_release.py` 1.17.1 含当前事实校验、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟 2,061 布局 0 finding）；N-09 快速门禁基线（2026-12-25，代码 `a344a56`，按小模块口径未跑全量）：定向 36 passed、Ruff 372 files、mypy 194 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed、`QT_SCALE_FACTOR=1.5` 离屏 6 passed、离屏截图 6 张（`.local/v1.17.2/n09/`）；N-08 / 批次 1C 收口最新基线 **1510 passed / 4 skipped**（`-W error`，677.01s，代码 `5721053`，日志 `.local/v1.17.2/1c_close/full_pytest_1c.log`；Ruff 373 files、mypy 194 source files、`check_release.py` 1.17.1、quick UI `budgets_ok=true`、原生 `--no-show` 冒烟三档各 687 / 合计 2,061 布局 0 finding；N-08 未新增源文件，194 source / 2,149 keys 不变）；N-10 快速门禁基线（2026-12-25，代码 `a71bc35`，按小模块口径未跑全量）：新增 `test_image_compare.py` + `test_image_compare_ui.py` 14 passed；定向回归（看图器 / 画布 / 描边 / 图片页 / 相似图片 / 布局审计 / i18n）通过，其中 `test_viewer_icons.py` 合并运行时 1 项 `underMouse` 受既有测试顺序影响（HEAD 可复现），单独运行 9 passed；布局审计 / UI 回归 64 passed；Ruff 379 files、mypy 197 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed；三语三模式离屏截图 12 张（`.local/v1.17.2/n10/shots/`）；N-11 快速门禁基线（2026-12-25，代码 `5131607`，按小模块口径未跑全量）：新增 `test_portable_metadata.py` + `test_portable_metadata_ui.py` 7 passed；定向回归与 `test_ui_layout_audit.py` 40 passed；Ruff 382 files、mypy 198 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed；设置存储区离屏截图 4 张（`.local/v1.17.2/n11/shots/`）；N-12 快速门禁基线（2026-12-25，代码 `15a5597`，按小模块口径未跑全量）：新增 `test_game_progress.py` / `test_game_progress_ui.py` / `test_game_fullscreen.py` 13 passed；定向回归 135 passed、详情布局审计 4 passed、多图对比 / 相似图片 UI 11 passed；原生 `windows` 全屏对话框 1 / 1.25 / 1.5 × 三语 × 760×600 / 1120×760 共 18 组 0 finding；Ruff 390 files、mypy 203 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed；全屏截图 18 张（`.local/v1.17.2/n12/shots_final/`）；N-13 快速门禁基线（2026-12-25，代码 `829a668`，按小模块口径未跑全量）：新增 `test_cleanup_decisions.py` / `test_cleanup_decision_ui.py` 15 passed；定向回归（存储 / P3 / 对比 / 相似图片 / 重复 / i18n / 字体 / 阶段 1 守卫等 12 文件）95 passed；Ruff 395 files、mypy 206 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed；N-14 快速门禁基线（2026-12-25，代码 `0e930de`，按小模块口径未跑全量）：新增 `test_unavailable.py` / `test_unavailable_ui.py` 32 passed + `test_collections_dialog.py` 新增 1 项；UI / i18n / 守卫 50 passed、定向回归 15 文件 201 passed、主窗与合集布局审计 3 passed；Ruff 400 files、mypy 209 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed）；N-15 快速门禁基线（2026-12-25，代码 `fd1bd2d`，按小模块口径未跑全量）：新增 `test_duplicate_pages.py` 8 passed + `test_duplicate_pages_ui.py` 5 passed（含 3 语 × 双主题 × 2 尺寸布局审计）、UI / 守卫 / 定向回归通过、Ruff 405 files、mypy 211 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed）；N-16 快速门禁基线（2026-12-25，代码 `c4cfb1f`，按小模块口径未跑全量）：新增 `test_layout_memory.py` 12 passed、受影响 16 文件联合回归 175 passed（`-W error`，离屏）、Ruff 406 files、mypy 211 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed）；N-17 快速门禁基线（2026-12-25，代码 `197f00c`，按小模块口径未跑全量）：新增 `test_first_run_wizard.py` 15 passed + 150% 布局审计 3 passed、onboarding / i18n / 排版 38 passed、`test_empty_roots_stage9.py` 14 passed、定向 UI 回归 85 passed、5 文件联合 65 passed（`-W error`）、Ruff 411 files、mypy 215 source files、`check_release.py` 1.17.1、`tests/test_version.py` 18 passed；批次 3 收口基线（2026-12-25，代码 `aa76ef7`，全量）：**1635 passed / 4 skipped**（`-W error`，727.90s，日志 `.local/v1.17.2/3_close/full_pytest_3.log`；较 1C 的 1510 净增 125 项）、Ruff 463 files、mypy 267 source files、`check_release.py` 1.17.1 含当前事实校验、`tests/test_version.py` 18 passed、quick UI `budgets_ok=true`（`budgets_missing=[]`）、原生 `--no-show` 冒烟三档各 687 / 合计 2,061 布局 0 finding） |
| 平台 | Windows 10/11 x64，Python 3.14+（CI 仅验证 3.14），PySide6 6.12.1，libmpv 1.0.8 |

后续方向见 [ROADMAP.md](../ROADMAP.md)，发布与构建见 [PACKAGING.md](../guides/PACKAGING.md)。
