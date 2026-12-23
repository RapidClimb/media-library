# 更新日志

> 当前源码版本为 **1.17.1**（2026-12-23 已发布，未签名；上一正式发布为 2026-12-21 的 **1.17.0**）。更早的逐版本实测记录已精简为里程碑摘要；当前发布产物哈希与验证证据见 [PACKAGING.md](PACKAGING.md) 与 [releases/v1.17.1.md](releases/v1.17.1.md)、[releases/v1.17.0.md](releases/v1.17.0.md)。

## 未发布（v1.17.2 开发中）

### 阶段 8：审阅修复（进行中）

- **8C-4 · RV-26 布局审计守卫补齐（2026-12-23，本地提交 `8ea742d`）**：`tests/ui_layout_audit.py` 新增 4 类几何守卫并全部接入 `audit_layout`：① `audit_scroll_content_width` 要求关闭横向滚动的 `QScrollArea` 内容宽 ≤ 视口（复现 RV-18，详情页测试同时断言该守卫）；② `audit_multiline_list_rows` 要求多行 `QListWidgetItem` 实际行高 ≥ 字体 / 换行所需高度及 item widget 最小高度（复现 RV-20）；③ `audit_empty_state_geometry` 要求 `EmptyState` 标题 / 描述与详情空态标签不得超过自然文本高度（复现 RV-19）；④ `audit_selection_bar_geometry` 要求默认宽度（≥ 360 px）选择条单行、无孤行、清除按钮贴右且控件不重叠（复现 RV-21）。新增 `tests/test_ui_layout_audit.py` 四个合成缺陷回归测试（`test_audit_helpers_detect_scroll_page_wider_than_viewport`、`test_audit_helpers_detect_multiline_list_item_below_text_height`、`test_audit_helpers_detect_stretched_empty_state_label`、`test_audit_helpers_detect_selection_bar_orphan_rows`），注入缺陷时命中、恢复后归零。守卫落地时暴露并修复三处真实布局问题：设置「来源与搜索」页在 860×640 下内容最小宽 624 px 超过视口 606 px（TMDB Key 输入最小宽 300→240，修复后 content 与 viewport 均 606 px）；`MaintenanceDialog` 根目录 / 缺失 / 历史 / 候选列表的多行条目被默认 30 px 行高裁切（按视口动态计算行高，并在刷新 / resize / show 时重算）；`MetadataDerivationDialog` 规则列表长正则第三行被 58 px 固定行高裁切（按视口动态算高，下限 58 px）。验证：`tests/test_ui_layout_audit.py` 38 passed；相关对话框定向 99 passed；150% 定向 7 passed；全量 pytest **1208 passed / 4 skipped**（`-W error`，426.47s）；Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过；三语离屏截图保存于 `.local/stage8/rv26/`（Settings sources / Maintenance / Derivation）。阶段 8 剩余 8C-5 · RV-12 遗留与 8D 验证 / 文档同步；未 push / 未 tag / 未发布。
- **8C-3 · RV-25 合集弹窗重复说明文字精简（2026-12-23，本地提交 `583b559`）**：合集独立弹窗保留 1 段头部总说明（`collections.description`）与成员区 1 句提示（`collections.members.hint` / 空态文案）；列表说明与底部删除说明不再作为第二、第三段正文显示，改为列表 tooltip（`collections.list.hint`）、删除按钮 tooltip（`collections.hint`）与成员列表 tooltip（`collections.members.hint`），嵌入工作区同样复用该 tooltip 路径。修复前弹窗同时显示 4 段说明，其中多段重复「不移动、改名或删除磁盘文件」；修复后三语仅在头部与成员区保留两段可见说明，其余提示可从对应控件 tooltip 查看。新增 `tests/test_collections_dialog.py::test_collections_dialog_keeps_only_two_explanations`（三语 × 1120×680 / 1260×860 6 组参数，断言可见说明恰为 2 段、tooltip 文案完整、`audit_layout` 0 finding），并更新空态安全提示测试；150% 定向 13 passed；合集 / 布局审计 / 阶段 6 命令 / 选择条定向 89 passed；全量 pytest **1204 passed / 4 skipped**（`-W error`，408.70s）；Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过；三语离屏截图保存于 `.local/stage8/rv25/`。三语 key 仍为 2,009。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8C-2 · RV-24 维护对话框与批量元数据空闲进度条隐藏（2026-12-23，本地提交 `a437833`）**：`MaintenanceDialog` 的指纹进度条默认隐藏，仅在建立 / 更新指纹索引运行期间或完成后有实际进度时显示；失败、异常结果或候选数为 0 时隐藏，运行中仍按真实进度更新。`MetadataBatchDialog` 的进度条在初始「尚未开始」以及「无可查询项 / 无可用来源」提示时隐藏，开始查询后才显示并在完成后保留实际进度。修复前两对话框空闲态均出现 0% 空槽；修复后三语空闲态不再显示空进度槽，运行与完成态显示正常。新增 `tests/test_maintenance_dialog.py::test_fingerprint_progress_bar_is_hidden_while_idle`（三语，覆盖初始隐藏、运行显示、完成后满格、刷新不回落）与 `tests/test_metadata_workflow.py::test_batch_metadata_dialog_hides_progress_until_started`（三语，覆盖初始隐藏、运行显示、完成后满格），150% 定向 8 passed；维护 / 元数据 / P3 / 自动指纹 / 撤销 / 布局审计定向 98 passed；全量 pytest **1198 passed / 4 skipped**（`-W error`，395.00s）；Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过；三语离屏截图保存于 `.local/stage8/rv24/`。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8C-1 · RV-23 元数据完整度长行换行修复（2026-12-23，本地提交 `41a5c89`）**：`MetadataHealthDialog` 的列表显式启用 `setWordWrap(True)`、`ElideNone` 并关闭横向滚动，依据视口宽度与 `fontMetrics().boundingRect` 为每条记录计算行高，在列表刷新 / `resizeEvent` / `showEvent` 重算，使超长标题与缺失项完整换行显示（修复原先单行省略导致缺失项不可见的问题）；条目 tooltip 同时保留完整行文本与完整路径。新增 `tests/test_metadata_workflow.py::test_metadata_health_dialog_wraps_long_rows`（三语 × 720×640 / 820×700 6 组参数，断言换行、无横向滚动、行高覆盖全部文本高度与完整 tooltip），100% 与 150% 通过；三语 820×700 离屏截图保存于本地 `.local/stage8/rv23/`。验证：全量 pytest **1192 passed / 4 skipped**（`-W error`，406.37s）；元数据 / DLsite / 布局审计定向 85 passed；150% 定向 7 passed；Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8B-4 · RV-21 选择操作条单行化与溢出菜单修复（2026-12-23，本地提交 `ab1f7b0`）**：`SelectionActionBar` 在默认窗口宽度下改为单行布局（高 54 px），「取消选择」固定在最右侧；计数最小宽由 72 压到 60 px；可用宽度不足时按「标签 → 标记已看完（仅适用时）→ 加入合集 → 匹配元数据」优先级保留行内动作，其余动作收进复用 `EndfieldMenu` 与既有 `command.more` / `command.more.accessible` 文案键的溢出菜单（`EndfieldMenu` 展示禁用原因 tooltip，菜单项仍触发原按钮信号，按钮对象、enabled / tooltip 契约保持不变）；低于 360 px 的极窄探针宽度保留旧折行回退。修复前三语 × 1120×680 / 1280×800 存在条高 100–146 px 与第二行仅「取消选择」孤行；修复后三语 × 双尺寸 × 游戏 / 视频（含标记已看完后）条高均为 54 px、单行无孤行，栏体仍锚定栈底 12 px（436×54 / 596×54）。新增 `tests/test_ui_stage4_ui2.py::test_stage4_selection_bar_keeps_single_row_without_orphan`（三语 × 双尺寸 × 游戏 / 视频 12 组参数，断言条高、单行几何、右侧固定取消与底边范围）与 `test_stage4_selection_bar_overflow_menu_reaches_hidden_actions`（溢出菜单项、隐藏「标记已看完」触发与禁用原因 tooltip），100% 与 150% 通过。验证：全量 pytest **1186 passed / 4 skipped**（`-W error`，402.39s）；选择条 / 标签 / 撤销 / 收藏 / 紧凑 / 窗口 / 入口 / P3 定向 81 passed；布局审计 34 passed；150% 选择条相关 8 passed；Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8B-3 · RV-20 合集 / 成员列表两行行高修复（2026-12-23，本地提交 `2b53fd1`）**：`CollectionsDialog` 的合集列表与成员列表在填充条目后调用 `list_rows.apply_two_line_row`，由 `TwoLineRowWidget` 分别绘制 13/600 主行与 11/400 次行，`RowWidgetDelegate` 保留条目 `text()` 与选中态同步。修复前探针 `visualItemRect` 高 30 px，次行（条目数 / 评分、分类 / 路径）不可见；修复后三语 × 1120×680 嵌入工作区与 1120×760 模态对话框下两列表行高均为 50 px（主行 y=4 h=21、次行 y=29 h=17），两行完整可见。新增 `tests/test_collections_dialog.py::test_collections_and_member_rows_show_two_lines`（三语 × 对话框 / 工作区 6 组参数，断言两行控件与标签几何、`audit_layout` 0 finding，150% 通过）。验证：全量 pytest **1179 passed / 4 skipped**（`-W error`，390.74s）、定向合集 / 工作区 / 撤销 / 列表行 42 passed、布局审计 34 passed、Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8B-2 · RV-19 整理记录对话框空态修复（2026-12-23，本地提交 `4a68195`）**：`DialogHeader` 文本列增加底部 stretch 并在布局中顶部对齐，避免无记录时眉标 / 标题被纵向拉伸；`MoveHistoryDialog` 新增 `EmptyState`，空态隐藏列表与摘要标签、显示居中空态并禁用撤销，有记录时恢复摘要与列表。修复前探针（980×640）眉标高 130 px、标题高 129 px、摘要 `还没有整理记录。` 占 263 px；修复后眉标 17 px、标题 38 px、摘要隐藏，空态标题垂直中心在 980×640 / 1120×680 分别与容器中心重合（233/233、253/253 px）。新增 `tests/test_phase3_ui.py` 两个离屏测试覆盖空态与有记录态：列表 / 摘要 / 空态显隐、标题居中、头部自然高度及 `audit_layout` 0 finding（1120×680，100% / 150% 通过）。验证：全量 pytest **1173 passed / 4 skipped**（`-W error`，376.54s）、布局审计 34 passed、Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。阶段 8 其余项与 v1.17.2 尚未开始；未 push / 未 tag / 未发布。
- **8B-1 · RV-18 三语详情面板溢出修复（2026-12-23，本地提交 `00f486b`）**：新增 `ui/flow_layout.py` 的 `FlowLayout` / `FlowRow`，让右侧详情面板的徽标行动作、工具按钮行、字段操作行与底部主操作行在 332 px 面板内按可用宽度折行；标题、字段容器与 value 标签设置横向收缩策略（`QSizePolicy.Ignored` + `setMinimumWidth(0)`），长路径继续中间省略，并在显隐 / 文案变化后刷新折行。修复前 en 详情页宽 331 px > 视口 286 px（溢出 45 px）、ja 288 px（溢出 2 px），并可复现 footer 与书签 / 工具行按钮裁切；修复后三语 × 1120×680 / 1280×800 下 `detail_page.width ≤ viewport.width`，key 列与行内 / footer 按钮完整可点。新增 `tests/test_flow_layout.py` 与 `tests/test_ui_layout_audit.py::test_detail_page_fits_scroll_viewport_across_languages_and_sizes`（游戏 / 可读视频 / 书签三场景，100% / 125% / 150% 缩放通过）。验证：全量 pytest **1171 passed / 4 skipped**（`-W error`，376.91s）、定向布局审计 35 passed、Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。阶段 8 其余项与 v1.17.2 尚未开始。

## 最新发布

### v1.17.1：可读性、日语用字、短词搜索、完整备份与图片查看器（2026-12-23，已发布）

- 汇总阶段 7 的 7A（RV-7–RV-17，其中 **RV-11 已按维护者决定取消并回退**，**RV-13 已确认执行并保留**）与 7B（P2-1–P2-4），并纳入 **N-01 图片查看器改造**；版本号由 1.17.0 升至 **1.17.1**；发布构建基于 `77810d6`，以 annotated `v1.17.1` tag 与 [GitHub Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.1) 发布。
- **不做代码签名**：维护者 2026-12-22 决定 v1.17.1 不签名，`packaging/build.ps1` / `scripts/release.ps1` 保持未签名行为，`-Publish` 不要求签名，也不使用自签名；发布继续提供 `SHA256SUMS.txt` 并明示未签名与 SmartScreen 提示（评估见 [CODE_SIGNING.md](CODE_SIGNING.md)）。
- 分发决定：第二台干净机器验证暂缓。
- **N-01 图片查看器**：两侧悬浮切角箭号（单图保留禁用态、多图首尾停止）、右上角全屏 / 关闭图标、画布下方独立缩放停靠栏、全屏空闲自动隐藏；新增 `ui/viewer_icons.py` 的 QPainter 矢量图标与 `ui/image_canvas.py` 的可复用画布，保留异步解码、缓存与已确认的快捷键 / 鼠标操作口径；完整备份 manifest 新增 Windows 盘符、冒号与嵌套 `covers/` 路径拒绝校验及回归测试。
- 发布验证（2026-12-23）：全量 pytest **1167 passed / 4 skipped**（`-W error`，341.51s，`.local/v1.17.1/pytest_coverage_release.log`）；分支覆盖率 **85.26%**（175 files、41,744 statements / 36,783 covered、10,624 branches / 7,868 covered；13 个关键服务相对 `docs/coverage_baseline.json` 均无回退，backup 83.31% / +0.44）；Ruff check / format（333 files）、mypy（175 source files）、`check_release.py`（1.17.1）通过；quick UI 预算 `budgets_ok=true`；真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟合计 1,566 项 0 finding（`.local/v1.17.1/ui_audit_smoke_release/`）。发布构建于 `.local/v1.17.1/final-dist-release/`：安装器 `MediaLibrary-Setup-1.17.1.exe` 94,710,538 B / `7d4b44831837aacef427e82934e01a271c0caad1c696396bb8d6188483f350e5`；便携包 `MediaLibrary-1.17.1-portable.zip` 133,281,353 B / `8a906cb2c129f8da70c1ab543eef214633166602e0bdeee1ddee4dd38bba63c8`；`SHA256SUMS.txt` 195 B / `d33a7e365be83f0447843018283da68b6df50fdc8d91674e8ed3e9415f8d0766`。`--self-check` `ok=true`、`frozen=true`、`app_version=1.17.1`、schema 24、settings 13、2,009 keys、libmpv / AVIF / HEIF / PDF 均通过；隔离安装 → 自检 → 同根重装保留 data → 静默卸载保留 data 与分类目录 `INSTALL VERIFY: PASS`；winget 1.17.1 清单 `winget validate` 通过；Scoop 清单刷新。发布安装器与 `app\MediaLibrary.exe` 为未签名（`Get-AuthenticodeSignature` = `NotSigned`）；GitHub Actions 结果待确认。
- 2026-12-22 早期候选历史验证：全量 pytest 1155 passed / 4 skipped（453.65s，`.local/v1.17.1/pytest_final.log`）；分支覆盖率 85.16%（173 files，13 个关键服务全部 +0.00）；真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟 1,566 项 0 finding；RV-11 回退后 5 张截图以系统原生 150% 重拍；5 万条合成馆藏 UI 基准完成。旧构建与旧哈希只作历史，不用于最终发布。
- 详细发布说明见 [releases/v1.17.1.md](releases/v1.17.1.md)。以下为阶段 7 的原始实现记录。

### 阶段 7：UI 可读性、日语用字、短词搜索与完整备份（2026-12-22，已本地提交 `0b92a03`，未发布；目标版本 1.17.1）

- **7A UI 可读性（RV-7–RV-17）**：RV-8 按钮尾部 `▾` 改由 `EndfieldStyle._draw_push_button` 用 QPainter 自绘三角（`paint_kit.split_button_caret` / `button_caret_extra` 计算宽度），中文界面不再出现缺字方块；RV-7 列表与结果行选中态改为 `chip` 底 + `trace` 左条并按选中态切 `ink` / `ink2` 文字，消除深色白字压黄 1.15:1；RV-14 评分空星改 `ink2` 描边（浅 / 深均 ≥3:1）；RV-12 `TelemetryBar` 收为标题旁 28 px 内联字段条，字号回到 `TYPE_SCALE`（仅非零缺失项垫 `signal` 小块）；RV-9 详情 key 列按语言动态测量（68–132 px）、值 / 按钮可收缩换行；RV-10 侧栏品牌标题按语言缩放（`BRAND_TITLE_SIZES=(18,15,13,11)`），tagline 与 `RailNote` 改用 `WrappedLabel` / `heightForWidth`；RV-11（原按推荐方案 A 实施的主操作收口）已按维护者决定取消并在 v1.17.1 中回退，保留原有按钮角色；RV-13 按 `DESIGN_SYSTEM.md` §6 确认执行并保留（列表 / 搜索结果 `chip` + 4 px `trace` 左条，卡片 `trace` 边框 + 底边 4 px `signal` + `No.001` 小切角块，菜单 / 命令面板 / 侧栏 / 视图切换保留小块 `signal`）；RV-15 静态容量 / 磁盘条改 `ink` / `trace`（达阈值才换 `signal`）；RV-16 删除 `EmptyCanvas` 十字 / 圆环；RV-17 扩展布局审计（普通 / 换行 QLabel 文本适配、`QTextLayout` 缺字探针、主题 contrast 守卫含选中 / 禁用 / 非文本），`tests/test_ui_layout_audit.py` 31 项通过。
- **P2-1 CI 与发布门禁**：`dev` 固定 `coverage==7.18.0`、`mypy==1.20.2`；CI 改为 Windows Python 3.12 / 3.13 / 3.14 矩阵，统一运行 Ruff check / format、`mypy --ignore-missing-imports src\media_library`、`scripts/check_release.py`、pytest（3.14 带分支覆盖率并运行 `scripts/coverage_trend.py` 对照 `docs/coverage_baseline.json`，回退阈值默认 1.0 百分点）与 quick UI 预算；新增 `package-windows` job 通过 `scripts/fetch_ci_libmpv.py` 取滚动 `x86_64-w64-mingw32-lgpl` 资产，`packaging/build.ps1 -Python` 构建到 `.local\ci-dist` 并跑冻结 `--self-check` 冒烟（不发布）；新增 `tests/test_ci_alignment.py` 6 项。
- **P2-2 2 字 CJK 短词搜索**：`search_index.py` / `text_index.py` 新增惰性可重建 FTS5 二元组短词表 `library_search_short` / `library_text_search_short`（SQL 函数 `ml_search_bigrams`），2 字中文 / 日文词（如「同人」「星灯」）走索引；不提升 schema（保持 v24），索引版本写入 `app_meta`（`library_search_index_version=3`、`library_text_search_short_version=1`），`ensure()` 用 O(1) 版本读取替代每次全库计数校验；混合长短词取 trigram 与短词交集；表缺失 / 版本失效自动重建重试，异常回退 `LIKE`；`fulltext_search_dialog.py` 对已索引的 2 字 CJK 不再提示短轮慢扫描（ASCII 2 字仍提示）。新增 `tests/test_short_search_index.py` 5 项与 `scripts/benchmark_search.py`（5k / 20k / 50k 条索引 0.155 / 0.272 / 5.299 ms，对比 `LIKE` 0.853 / 7.656 / 19.352 ms，预算 150 ms，三档 `budget_ok=true`）。
- **P2-3 完整备份与元数据 JSON 导入**：`backup.py` 新增 `backup_full()` / `restore_full_backup()`：`.mlfull.zip` 含 `manifest.json`（format/version/app_version/schema_version/每文件 size+sha256）+ `library.db` + 已有 `config.json` / `playback_volumes.json` + `covers/`；`VACUUM INTO` 临时库、原子落盘；恢复先完整校验版本 / 路径 / 文件 / 哈希 / 数据库，再生成 `full-pre-restore-*.mlfull.zip` 安全备份，用 SQLite backup API 恢复并原子替换设置、音量与封面（`PlaybackVolumeStore.reload()`）。新增 `preview_metadata_import()` / `import_metadata()`：按卷 / 路径匹配条目，手填 `manual` 字段冲突只预览不覆盖，非 manual 字段事务内 upsert 并刷新搜索索引。设置·存储页按钮改为 2 列 4 行栅格，新增「完整备份」「完整恢复」「导入元数据」，三语各新增 20 个 `settings.storage.*` 键（1,989 → 2,009）；新增 `tests/test_full_backup_and_metadata_import.py` 4 项。
- **P2-4 日语 UI 用字**：新增 `docs/JAPANESE_UI_TERMINOLOGY.md`（采用 / 废弃 / 保留 / 备注 + 歧义默认决定 + 2,009 keys 口径说明）；仅改 `ja.json` 值，温和保留常用外来语，按对象拆分 `クリア` 等短语；2,009 keys 口径下含片假名条数 1,299 → 811、总字符 44,197 → 41,751、片假名字符 12,118 → 5,960、占比 27.42% → 14.28%、不同片假名词 321 → 123（原始 1,989 keys 基线 1,278 / 27.5% / 310 词）；`·`（U+00B7）0 命中；`tests/test_i18n.py` 新增「废弃」列 124 词 0 命中与片假名占比 ≤20% 守卫（共 10 项通过）。
- **验证**：全量 pytest **1155 passed / 4 skipped**（`-W error`，418.52s，日志 `.local/stage7/coverage/pytest3.log`）；首次分支覆盖率采集总体 **85.19%**（173 files、41,589 statements、10,584 branches），生成 `docs/coverage_baseline.json`（13 个关键服务：database 95.05、library.service 86.70、search_index 82.56、text_index 85.10、backup 82.87、maintenance 87.00、tagging 87.62、collections 95.57、bookmarks 91.60、metadata.service 88.97、playback.positions 96.58、playback.volumes 87.39、settings 91.82）；Ruff check / format（328 files）、mypy（173 source files）、`git diff --check`（既有 CRLF warning，退出码 0）、`scripts/check_release.py`（1.17.0）通过；quick UI 预算门禁 `budgets_ok=true`（`.local/ui_bench/benchmark_ui_quick_stage7.json`）；三语 × 双主题 × 100% / 125% / 150% 真实 Windows 布局冒烟每档 **522 个布局**（合计 1,566 项）0 finding（`.local/stage7/ui_smoke_full.log`）；短词搜索基准三档 150 ms 预算通过（`.local/stage7/search_bench_*.json`）；`docs/screenshots/` 5 张发布图（default-light / dark / metadata / settings / player）以系统原生 150% 重拍并目视确认；GitHub Actions（3.12–3.14、package-windows）与冻结构建 / 安装器本轮未实跑（待推送 / 发布前验证）。阶段 7 未提升版本号（下一版本号确定为 **1.17.1**）；已本地提交 `0b92a03`，未 push、未打 tag。

### 阶段 6：统一命令、合集工作区与命令面板（2026-12-22，已本地提交 `630d562`，未发布）

- **UI-3 统一命令模型**：新增 `ui/command_registry.py`（`CommandContext` / `CommandSpec` / `CommandResolution` / `CommandRegistry`：id、标题键、分组、快捷键、关键词、surface、启用 / 禁用原因、勾选状态），搜索按当前语言标题 + 关键词 + id 多 token AND 匹配并排除破坏性命令。
- **Endfield 菜单组件**：新增 `ui/endfield_menu.py`（QPainter / QProxyStyle，无 QSS）：分组标题 + 细线、右侧真实快捷键、勾选方框、禁用原因 tooltip、当前 / 悬浮 `signal` 填充与四角括号；工具菜单、筛选方案菜单、卡片右键、详情“更多”与详情路径标签右键全部改用同一组件与 `item.*` 命令定义，不再保留第三层菜单。
- **卡片右键与详情“更多”同源**：共用 7 个条目命令（播放 / 打开 / 阅读、在文件夹中显示、复制完整路径、收藏、加入合集、标签、标记已看完），动态标题、勾选与可用性一致；删除类动作不进入卡片右键。
- **合集工作区**：新增 `ui/collections_workspace.py`，左侧“合集”成为独立工作区，页内二级页签“虚拟合集 / 混合合集”切换嵌入的 `CollectionsDialog(embedded=True)` 与 `MixedCollectionsPage`；虚拟合集保留创建 / 重命名 / 描述 / 评分 / 成员增删 / 封面 / 删除全部操作，采用 1120×680 紧凑双栏布局，成员与全文搜索结果跳转不再弹模态合集对话框；进入合集工作区时临时隐藏详情栏与折叠按钮以保持全宽，离开恢复偏好。
- **F 命令面板与快捷键帮助**：新增 `Ctrl+K` 命令面板（当前语言搜索、分组、禁用原因、方向键跨组、Enter 执行、Esc 关闭，仅非破坏性命令）与 `F1` 快捷键帮助（直接读取同一注册表分组，不维护第二份列表）；窗口级快捷键共 14 个（Ctrl+1–9、Ctrl+F、Ctrl+,、Ctrl+K、F1、F5），工具按钮 tooltip 补齐 Ctrl+K / F1 提示。
- **三语与验证**：三语 locale 各 1,989 keys；新增 `tests/test_ui_stage6_commands.py`（8 项），全量 pytest **1134 passed / 4 skipped**（354.66s）；Ruff check / format（293 files）、mypy（173 source files）、`git diff --check` 通过；quick UI 预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage6.json`，`budgets_ok=true`）；三语 × 双主题 × 100% / 125% / 150% 阶段 6 布局审计 18 组 × 5 surface = 90 个审计 0 finding（`.local/stage6/layout_audit.jsonl`）；阶段 6 截图见 `.local/stage6/shots/`，主窗口 150% 浅 / 深色截图重拍为 `docs/screenshots/default-light.png` 与 `dark.png`。`scripts/ui_audit_shots.py` 修复 `--lang` 实际建窗语言并新增阶段 6 截图入口；`tests/conftest.py` 新增逐测试清理夹具（分发 `DeferredDelete`、回收隐藏顶层窗口并 GC），避免长会话离屏字体数据库退化。未提升版本号；已本地提交 `630d562`（文档同步 `08c0588`）；未 push、未打 tag。

### 阶段 5：阅读器与异步解码（2026-12-22，已提交 `b373f8d`，未发布）

- **G1 字号预设**：可重排文本（TXT / EPUB / DOCX）新增 14 / 17 / 20 / 24 / 28 / 32 px 字号下拉，当前字号始终可见并随 A− / A+ 微调同步；11–36 边界禁用正确，继续写入全局 `reader_font_size`，PDF / 漫画隐藏字号控件。
- **G2 DOCX 阅读**：标准库解析 ZIP 与 `word/document.xml`，支持标题 / 段落 / 换行 / tab / 列表 / 表格文本、中文与目录章节；条目数、解压体积、单成员与文本总长上限保护，坏包 / 加密 / 缺失主文档返回可读错误；文件选择器、继续阅读与 `.docx` 发现接入，未新增运行时依赖；第一版不保留字体 / 图片 / 批注 / 修订 / 宏，暂未纳入全文索引。
- **G3 PDF 只读查看**：QtPdf / QtPdfWidgets 冻结可行性探针通过；新增只读 `PdfReaderView`（连续滚动、上一页 / 下一页 / 页码、适合整页 / 宽度 / 100% / 125% / 150%、损坏 / 加密错误态，禁用链接 / 表单 / JavaScript）；阅读位置以独立 `pdf` locator 保存页码与滚动比例并接入继续阅读；`--self-check` 新增 `pdf_available` / `qtpdf_version` 必过项，spec 显式收集 QtPdf 及其 DLL；不新增 pip 依赖，暂不支持 PDF 编辑 / 批注 / 全文索引。
- **G4 漫画沉浸模式**：settings v13 `reader_comic_immersive` 落地（默认沉浸），新增“沉浸阅读”开关；标准 / 沉浸外边距均为 8 px，底部单行整合上一页 / 页码 / 下一页 / 进度与模式开关；沉浸顶栏与底部控制悬浮在画布上、空闲 2.5 秒自动隐藏，鼠标 / 点击 / 方向键 / Home / End / 翻页按钮重新显示，隐藏不阻挡翻页与点击；模式切换保留当前页与进度并重新缩放。1100×800 标准 88.5% / 沉浸 98.0%，880×620 标准 85.2% / 沉浸 97.4%，三语 × 双主题 × 最小 / 基线 1.0 与 1.5 缩放截图共 48 张 0 溢出（`.local/stage5/comic_shots_1`、`comic_shots_1_5`）。
- **PF-5 解码异步化**：图片查看器将 Pillow 解码与单邻图预读移入有界 worker，大图先出预览再完成全尺寸，缓存同时限制 5 项 / 192 MiB，请求代次丢弃过期结果；漫画读取 / 解码 / 缩放移入 2 线程有界 worker 并显示载入占位，失败仅影响当前页；PDF 使用 QtPdf 异步就绪状态与载入占位；关闭查看器 / 阅读器取消队列与在途结果。
- **验证**：三语各 1,913 keys；全量 pytest **1126 passed / 4 skipped**（478.67s）；Ruff check / format（296 files）、mypy（167 source files）、`check_release.py` 1.17.0、`git diff --check` 通过；quick UI 预算门禁 `budgets_ok=true`（`.local/ui_bench/benchmark_ui_quick_stage5.json`）；onedir 冻结构建 `.local/stage5/dist/MediaLibrary` 含 `Qt6Pdf.dll` / `Qt6PdfWidgets.dll`，冻结自检 `ok=true`、`pdf_available=true`、`qtpdf_version=6.11.0`。未重跑 5 万条完整基准、Inno 安装器 / 便携 zip 与隔离安装验证（详见 `HANDOFF.md`）。未提升版本号；已本地提交 `b373f8d`；未 push、未打 tag，未改动已发布 v1.17.0 资产。

### 阶段 4：操作与数据量（2026-12-22，已提交 `5c0d339`，未发布）

- **情境操作（UI-2）**：主窗口顶部收敛为搜索 / 全文搜索 / 继续 / 工具 / 扫描与筛选 / 只看收藏 / 排序 / 视图切换；筛选条件以可逐条移除的 chips 呈现并支持清除全部；选中态操作条仅在选中后出现，按适用性启用标签、加入合集、匹配元数据与标记已看完并说明禁用原因；结果计数并入网格标题行，状态与进度只在需要时出现。
- **统一活动中心（B 完整）**：活动面板显示真实耗时、进度、结束摘要与脱敏失败原因；全文索引对话框与元数据完整度对话框（托管 DLsite 同步）成为对应操作入口，扫描 / 元数据 / 指纹 / 全文任务统一可查看、取消与重试。
- **批量回执与会话内撤销（D）**：新增 `OperationReceipt` / `UndoService`、可展开失败与跳过原因的回执条；批量手动标签、加入 / 移出虚拟合集、批量标记 / 取消已看完支持会话内撤销（默认仅最新 1 条、无重做），按领域 revision 检测冲突并拒绝覆盖新数据，标签撤销不改动元数据来源；元数据批处理只提供回执与重试，重启后撤销令牌清空。
- **卡片 / 紧凑列表视图（C）**：`LibraryListModel` 升为七列 `QAbstractTableModel`（标题、分类、状态、评分、收藏、大小、修改时间），新增自定义表头排序指示与行代理，卡片 ↔ 紧凑切换按条目 id 保留筛选、排序、选中与详情并持久化 settings v13 `library_view_mode`；排序键与书签排序扩展，5 万条合成库切换 / 排序 / 筛选仍走异步分页。
- **验证与截图**：全量测试 1106 passed / 4 skipped；三语各 1,894 keys；原生 Windows 100% / 125% / 150% 三语布局冒烟每档 261 个布局 0 finding；以 150% 原生截图重拍 `docs/screenshots/default-light.png` 与 `dark.png`（哈希不同、目视检查）；quick 与 5 万条 UI 基准通过并补充紧凑列表指标。已本地提交 `5c0d339`；未提升版本号、未 push、未打 tag。

### 三语界面、全文搜索、阅读器与 UI 收口（v1.17.0，2026-12-21，已发布）

- **三语界面**：简体中文 / English / 日本語即时切换，三语各 1,699 keys，键集合与占位符一致；日语使用 Windows 系统字体回退。
- **全文搜索**：覆盖 TXT / EPUB 正文、字幕、LRC 与 NFO；后台增量索引、进度、取消与清空；命中结果分组显示。正文命中可打开阅读器定位高亮（v23 `chunk_offsets_json` 保存绝对偏移），字幕 / LRC / NFO 命中展示只读片段对话框。
- **阅读体验**：TXT、无 DRM EPUB、CBZ / ZIP 漫画阅读器；全局阅读偏好（字号 17 / 行距 185 / 版心 640，settings v12）；「继续阅读」展示完整未读完列表；阅读进度按条目 + 相对路径保存。
- **本地元数据**：只读解析条目顶层 NFO / ComicInfo / EPUB OPF / 音频标签 / LRC / 侧车封面，候选确认后写入；文件名正则派生规则与多语言预设名；明确仅顶层文件。
- **扫描规则 UI**：管理目录中按根编辑忽略名称 / 扩展名，复用现有 `ScanRules` 存储并在保存后重扫。
- **图片与媒体**：内置 AVIF / HEIF（`pillow-avif-plugin`、`pillow-heif`）用于馆藏、相册、查看器、缩略图、封面、书签图标与相似图片哈希；手动检查更新（仅点击时读取 GitHub Releases 版本与 SHA-256，不下载安装）。
- **UI 优化与高 DPI 防回归**：按 Endfield / refactoring-ui 审计收口层级、间距、空态、按钮角色与最小窗口 1120×680 详情固定底栏；列表两级行与 `RowWidgetDelegate` 消除重影；状态反馈短时淡入；图片页评分就地更新不再关闭详情；关于页说明在 150% 缩放下完整显示；三语 / 浅深主题 / 100%–150% 布局审计门禁。
- **性能与基准**：10k / 30k / 50k 合成大库基准脚本与结果记录；全文索引与混合 / 图片路径复核（详见 [BENCHMARK.md](BENCHMARK.md)）。
- **数据与稳定**：数据库 schema v23、设置 schema v12；迁移前自动快照；全量测试 1015 passed / 4 skipped；发布产物通过冻结自检、隔离安装 / 升级 / 卸载验证与 winget 清单校验（未签名）。

### 图片管理、混合合集、存储维护与 UI 精简（v1.16.8，2026-12-18，已发布）

- 图片分类新增单图 / 文件夹相册 / 合集相册、逐层浏览、循环翻页、缩放平移与只读详情。
- 新增独立「混合合集」一级目录，可扫描 `混合合集\` 或引用已有馆藏；原「待整理」以「未分类」恢复。
- 设置内嵌只读磁盘统计；工具菜单提供只读重复文件查找（大小 → 头尾哈希 → 完整 SHA-256）与相似图片分组。
- 自然排序缓存、混合 / 图片扫描批量化、列表与卡片徽标查询优化；统一 Endfield 卡片与详情样式；精简重复代码。
- 三语、全文搜索、阅读器与本地元数据的基础版本与高 DPI 修复持续并入 v1.17.0 发布。

### 虚拟合集、馆藏体检、导入预览与阅读器（v1.16.5，2026-12-18，已发布）

- 多对多虚拟合集：描述、评分、封面、成员管理、时长与完成度统计，不移动文件。
- 馆藏体检区分卷未连接与根路径缺失，支持根重定位、指纹索引后台刷新、缺失条目归位与撤销。
- 导入预览只读分析来源目录的根建议、引擎标记、候选条目与建议主程序，确认后写入。
- 新增阅读器（TXT / EPUB / CBZ）、Endfield 风格整体重构与空态 / 列表 / 详情优化。

### 稳定性与发布工程基线（v1.16.0，2026-12-17，已发布）

- 版本唯一来源 `__version__` + 动态 `pyproject.toml`；`check_release.py`、`tests/test_version.py`、`scripts/release.ps1`（默认本地校验构建，`-Publish` 才发布）与 Windows CI 3.12 / 3.13。
- TMDB 凭据迁入 Windows 凭据管理器并自动迁移旧配置；新增脱敏诊断包；设置页缓存异常兜底；代码签名评估。

## 历史版本摘要

- **v1.15.x（2026-12-16）**：在线元数据来源开关与 Provider 状态；公开仓库审计与历史脱敏重建；`v1.15.2` 全仓精简与健壮性修复；`v1.15.3` 升级 Pillow 13.0.0 修复安全告警。
- **v1.14.x（2026-12-16）**：猫娘 Logo；批量元数据、7 天持久缓存、画师 / 声优字段与封面缓存；FTS5 搜索与高级筛选、保存的筛选方案；标签树 / 别名 / 合并、0–5 星评分；`v1.14.1` 空态换行修复。
- **v1.13.0（2026-12-16）**：全量去 QSS，QPainter 自绘；多来源在线元数据（Steam / Bangumi / VNDB / TMDB）。
- **v1.12.0（2026-12-16）**：QSS → QPainter 自绘控件。
- **v1.11.0（2026-12-16）**：Endfield 工业机能风 UI 重构。
- **v1.10.0 / v1.9.0（2026-12-15）**：目录监视、后台缩略图预取、大库基准、自检优化。
- **v1.8.0 / v1.7.0 / v1.6.0 / v1.5.0（2026-12-15）**：设置页版本概要与指南、封面缩略图缓存、备份 / 导出 / 恢复、播放位置记忆。
- **v1.4.x / v1.3.x（2026-12-15）**：任务中心与控制器拆分；元数据缓存、网络设置与失败重试；Steam 风格设置页、浅色 / 深色主题与版本徽标。
- **v1.2.x（2026-12-15）**：DLsite 元数据从自动抓取改为手动触发，最终切换公开只读 API + 可配置代理。
- **v1.1.0（2026-12-15）**：PotPlayer 风格播放器、安装器默认非系统盘、整理记录与安装器写探针。
- **v1.0.0（2026-12-15）**：阶段 1–10 完成——馆藏扫描、内嵌播放、游戏计时、元数据、标签、书签、整理移动、书签 / 备份、打包与自检。
