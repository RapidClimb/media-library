# 路线图与当前状态

## 当前状态（2026-12-23）

- 版本：**1.17.1**（2026-12-23 正式发布，未签名；GitHub Latest）；安装器、便携包与校验文件见 [v1.17.1 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.1)。上一正式版为 **1.17.0**（2026-12-21），其 tag / Release / 资产保留不变。
- 基线：数据库 schema **v25**、设置 schema **v13**、三语各 **2,027 keys**；185 个源文件（`ui/` 102 个；2026-12-23 结构整理 +6，8B-1 新增 `ui/flow_layout.py`，N-02 新增 `comic_layout.py` / `ui/reader_comic_webtoon.py` / `ui/reader_comic_webtoon_view.py`）、121 个测试文件（另含共享 `tests/comic_fixtures.py`）；阶段 7 基线（`0b92a03`）全量 **1155 passed / 4 skipped**、分支覆盖率 **85.19%**；1.17.1 早期候选（`5732ee6`）全量 **1155 passed / 4 skipped**（453.65s），分支覆盖率 **85.16%**；**2026-12-23 发布基线**全量 **1167 passed / 4 skipped**（`-W error`，341.51s），分支覆盖率 **85.26%**（175 files、41,744 statements / 36,783 covered、10,624 branches / 7,868 covered；13 个关键服务相对 `docs/coverage_baseline.json` 均无回退，backup +0.44）；本地 Ruff / mypy 175 files / `check_release.py` 1.17.1 / quick UI `budgets_ok=true` 通过；真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟合计 1,566 项 0 finding；**N-02 基线 1238 passed / 4 skipped**（`-W error`，437.22s，本地提交 `0e6e2b5`，日志 `.local/v1.17.2/n02/full_pytest_final.log`；Ruff 347 files、mypy 185 source files、`check_release.py` 1.17.1）。**发布时 CI 的 mypy 曾失败（本地 Anaconda PySide6 缺 `py.typed` 漏检）；发布后已在 main 修复，最新 CI run `51256558397` attempt 2 全绿。**
- 发布证据：`.local/v1.17.0/final-dist/` 保留历史发布产物的原样副本；1.17.1 发布证据在 `.local/v1.17.1/final-dist-release/`（安装器、便携 zip、`SHA256SUMS.txt` 与冻结目录）、`final_frozen_selfcheck.json`、`final_install_verify.log`、`coverage_release.json` 与 UI 审计产物中，不进入仓库；同样的发布字节见 GitHub Release。
- 分发状态：v1.17.1 已发布（未签名、无自动更新；2026-12-22 决定不签名，构建 / 发布脚本不接入签名）；winget 1.17.1 清单与 Scoop 清单已按发布哈希生成并校验；第二台干净机器验证按维护者决定暂缓；`dist/` 仍保留 v1.16.8 / v1.16.5 旧资产，v1.17.1 发布字节保留在 `.local/v1.17.1/final-dist-release/` 与 GitHub Release。
- 提交状态：阶段 0–7、1.17.1 审查提交 `77810d6` 与发布收尾提交 `cf93c38` 均已提交并推送至 main；v1.17.1 已打 annotated tag 并发布 GitHub Release。
- 发布后修复（2026-12-23）：main `c81f359` 已修复 163 个 mypy 错误（含把 `_confirm` 移到 `CenteredDialog`，修复移动历史撤销的 `AttributeError`；`MoveDialog.result` 改名 `move_result`）、SQLite 3.49 重复注册搜索函数、CI 缺 CJK 字体、布局审计触网；CI run `51256558397` attempt 2 全绿。**这些修复不在 `v1.17.1` tag / 已发布安装包中**；下一次 patch 发布需重新构建包含它们，详细原因与硬门禁见 [PACKAGING.md](PACKAGING.md)。
- 2026-12-22 UI 审计与阶段 7：按 endfield-ui + refactoring-ui（Workflow D）复核阶段 6 截图与源码，新增复审项 **RV-7 至 RV-17**（4 个 P0、5 个 P1、2 个 P2 与 1 项审计门禁）；新增待办 **P2-4「优化日语 UI 文本用字」**；阶段 7 重排为 7A（UI 可读性修复）→ 7B（P2-1 → P2-4）。当日已实施 7A 全部 RV-7–RV-17 与 7B 全部 P2-1–P2-4（含 `docs/JAPANESE_UI_TERMINOLOGY.md`），并完成本地验证：全量 **1155 passed / 4 skipped**（418.52s）、分支覆盖率 85.19% + 基线、真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟 1,566 项 0 finding、quick UI 预算通过、`docs/screenshots/` 5 张发布图全部以系统原生 150% 重拍；**已本地提交 `0b92a03`，未 push / 未升版本号**。维护者已接受 P2-4 歧义默认决定；下一版本号确定为 **1.17.1**，并进一步决定：**取消 RV-11**（撤回主操作收口，保留原按钮角色）、**确认执行并保留 RV-13**、**v1.17.1 不签名**（撤回工作树中的签名接入，继续未签名发布）、**第二台干净机器验证暂缓**。后续补齐（2026-12-22，已本地提交 `5732ee6`）：RV-11 已回退，版本号与发布文档升至 1.17.1；候选验证见下方记录，产物为未签名候选。
- 2026-12-22 后续规划：维护者确认将 A1、A2、A4、B1、B2、B5、B4、C1、D3、E1、F 整包（F1 / F2 / F3）、G1、G2、G4、H5、H7、I5、J3 加入待办，并追加图片查看器 Windows 11 布局 / 图形化改造；其余工作项**全部纳入 v1.17.2**，同时把「代码易于维护」列为交付目标。视觉 / 窗口 / 操作口径与排期见下方「v1.17.2 待办与工程规划（2026-12-22 维护者确认）」。N-01 已实现并在 2026-12-23 审查提交中落地（`ui/image_viewer.py` + 新增 `ui/image_canvas.py` + `ui/viewer_icons.py` 及测试；单图保留禁用态箭号、底部缩放条改为画布下方独立停靠栏、修复图标 pressed 态与快捷键回归），**已随 1.17.1 发布**，不再留到 1.17.2。
- 2026-12-23 UI 审阅（第二轮，endfield-ui + refactoring-ui Workflow D）：复核 `main @ d431619`（v1.17.1 发布后提交）的截图与源码，新增复审项 **RV-18 至 RV-26**（1 个 P0、4 个 P1、3 个 P2 与 1 项守卫补齐；RV-22 与已取消的 RV-11 同决定，不执行），并记录 1 项 RV-12 遗留（分类 / 合集页仍显示整库 Telemetry）。维护者 2026-12-23 决定：**不单独发补丁**；**阶段 8 审阅修复（先于 1B）**与原 v1.17.2 的 18 项功能同属 **v1.17.2**，发布后修复 `e038fde` / `c4533a7` / `c81f359` 随该版本一起发布；**RV-11 取消决定维持**；**RV-12 遗留选 A**（改实现：仅「全部馆藏」显示整库 Telemetry，排入 8C-5）；**与 endfield-ui 的 4 处取舍全部选 A**（接受为项目例外并写入 `DESIGN_SYSTEM.md` §6）。文档已登记并同步（2026-12-23），**阶段 8 已完成（8A–8D）：8B-1 · RV-18、8B-2 · RV-19、8B-3 · RV-20、8B-4 · RV-21、8C-1 · RV-23、8C-2 · RV-24、8C-3 · RV-25、8C-4 · RV-26、8C-5 · RV-12 遗留与 8D 验证 / 文档同步均已修复并本地提交；真实 Windows 三语 × 双主题 × 100 / 125 / 150% 布局冒烟 1,566 项 0 finding**。
- 2026-12-23 工程结构与文档整理（本地提交）：文档层将阶段 0–7 交付记录、2026-12-21 / 12-22 复审发现与已完成工作项规格拆到 [ROADMAP_HISTORY.md](ROADMAP_HISTORY.md)（ROADMAP 只留当前状态、待办、阶段 8 与 v1.17.2 规划）；代码层完成 N-19 首批「先拆后改」（`main_window_chrome.py` → `detail_panel.py`、`collections_dialog.py` → `collection_item_picker_dialog.py`、`reader_dialog.py` → 文本 / 漫画 / PDF 视图 mixin，行为不变）；验证：全量 pytest **1167 passed / 4 skipped**（`-W error`，371.91s）、Ruff check / format、mypy 181 files、`check_release.py` 通过。
- 2026-12-23 8B-1 · RV-18（P0）已修复（本地提交 `00f486b`，未 push）：新增 `ui/flow_layout.py`（`FlowLayout` / `FlowRow`），详情面板的徽标行动作、工具按钮行、字段操作行与底部主操作行按可用宽度折行；标题 / 字段容器 / value 标签横向可收缩（`QSizePolicy.Ignored` + `setMinimumWidth(0)`），长路径继续中间省略；显隐或文案变化后刷新折行。新增 `tests/test_flow_layout.py` 与 `tests/test_ui_layout_audit.py::test_detail_page_fits_scroll_viewport_across_languages_and_sizes`（三语 × 1120×680 / 1280×800 × 游戏 / 可读视频 / 书签，断言 `detail_page.width ≤ viewport.width`、key 列与行内 / footer 按钮不裁切）；100% / 125% / 150% 缩放下通过，全量 **1171 passed / 4 skipped**（`-W error`，376.91s），Ruff check / format（342 files）、mypy 182 files、`check_release.py` 通过。RV-26 的通用滚动页 / 多行行高 / 空态与选择条守卫仍待 8C-4。
- 2026-12-23 8C-1 · RV-23（P2）已修复（本地提交 `41a5c89`，未 push）：`MetadataHealthDialog` 列表显式启用 `setWordWrap(True)`、`ElideNone` 与关闭横向滚动，按视口宽度与实际字体计算每条记录行高，并在刷新 / `resizeEvent` / `showEvent` 重算，超长标题与缺失项改为多行完整显示（不再单行省略）；条目 tooltip 包含完整行文本与完整路径。新增 `tests/test_metadata_workflow.py::test_metadata_health_dialog_wraps_long_rows`（三语 × 720×640 / 820×700 6 组参数），100% 与 150% 通过，三语 820×700 离屏截图见 `.local/stage8/rv23/`；全量 **1192 passed / 4 skipped**（`-W error`，406.37s），元数据 / DLsite / 布局审计定向 85 passed，Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。RV-26 的通用列表多行行高守卫仍待 8C-4；下一项为 8C-2 · RV-24（等待维护者指令）。
- 2026-12-23 8C-2 · RV-24（P2）已修复（本地提交 `a437833`，未 push）：`MaintenanceDialog` 指纹进度条默认隐藏，仅在指纹索引运行期间或完成后有实际进度时显示，失败 / 异常 / 候选数为 0 时隐藏；`MetadataBatchDialog` 进度条在「尚未开始」及无可查询项 / 无可用来源提示时隐藏，开始查询后显示并在完成后保留实际进度。新增三语离屏测试 `test_fingerprint_progress_bar_is_hidden_while_idle` 与 `test_batch_metadata_dialog_hides_progress_until_started`（覆盖初始隐藏、运行显示、完成后满格与维护对话框刷新不回落），150% 定向 8 passed；维护 / 元数据 / P3 / 自动指纹 / 撤销 / 布局审计定向 98 passed；三语截图见 `.local/stage8/rv24/`；全量 **1198 passed / 4 skipped**（`-W error`，395.00s），Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。下一项为 8C-3 · RV-25（等待维护者指令）。
- 2026-12-23 8C-3 · RV-25（P2）已修复（本地提交 `583b559`，未 push）：合集独立弹窗保留头部 1 段总说明与成员区 1 句提示，隐藏列表说明与底部删除说明并迁入对应控件 tooltip（合集列表 / 删除按钮 / 成员列表）；嵌入工作区同样复用 tooltip 路径，三语 key 保持 2,009。新增 `tests/test_collections_dialog.py::test_collections_dialog_keeps_only_two_explanations`（三语 × 1120×680 / 1260×860 6 组参数，断言可见说明恰为 2 段、tooltip 文案与布局审计），150% 定向 13 passed；合集 / 布局审计 / 阶段 6 命令 / 选择条定向 89 passed；三语截图见 `.local/stage8/rv25/`；全量 **1204 passed / 4 skipped**（`-W error`，408.70s），Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。下一项为 8C-4 · RV-26（等待维护者指令）。
- 2026-12-23 8C-4 · RV-26（P2）已修复（本地提交 `8ea742d`，未 push）：`tests/ui_layout_audit.py` 新增滚动页内容宽 ≤ 视口（含详情页）、多行 `QListWidgetItem` 行高 ≥ 文本所需高度、空态标签不拉伸、选择条默认宽度单行 / 无孤行且清除按钮贴右四类守卫并接入 `audit_layout`；新增四个合成缺陷回归测试复现 RV-18–RV-21 对应几何缺陷。守卫落地时修复三处真实问题：设置「来源与搜索」页 860×640 内容 624 > 视口 606（TMDB Key 输入最小宽 300→240，现均 606）；`MaintenanceDialog` 多行列表行高按视口动态计算并在刷新 / resize / show 重算；`MetadataDerivationDialog` 规则列表行高按视口动态计算（下限 58 px）。验证：布局审计全量 38 passed；相关对话框定向 99 passed；150% 定向 7 passed；三语截图见 `.local/stage8/rv26/`；全量 **1208 passed / 4 skipped**（`-W error`，426.47s），Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。下一项为 8C-5 · RV-12 遗留（等待维护者指令）。
- 2026-12-23 8C-5 · RV-12 遗留（P1）已修复（本地提交 `d76ebf1`，未 push）：`ui/main_window_catalog.py` 新增 `_telemetry_visible()`，仅在当前分类为「全部馆藏」、整库统计 `total > 0` 且无搜索 / 标签 / 收藏 / 高级筛选时显示顶部整库 Telemetry；`_apply_chrome_visibility()` 与 `_apply_catalog_stats()` 统一使用该判定，`cells()` 仍保留整库 5 项数值。分类、合集、网站书签、未分类、空分类与筛选结果页不再显示整库数字；`docs/DESIGN_SYSTEM.md` §7.3 同步标记已落地。新增 `tests/test_ui_layout_audit.py::test_telemetry_bar_only_visible_on_unfiltered_all_library`（三语 × 双主题 × 全部导航项 / 搜索 / 收藏筛选可见性 + 各审计尺寸 `audit_layout` 0 finding）。验证：布局审计及相关 UI 定向 84 passed；150% 定向 2 passed；全量 **1209 passed / 4 skipped**（`-W error`，420.78s），Ruff check / format（342 files）、mypy 182 files、`check_release.py` 1.17.1 通过。下一项为 8D · 阶段 8 验证与文档同步。
- 2026-12-23 8D · 阶段 8 验证与文档同步（已完成，截图提交 `a5cfe36`，未 push）：真实 Windows 三语 × 双主题 × 100 / 125 / 150% 布局冒烟 `scripts/ui_layout_smoke.py --scales 1,1.25,1.5 --lang all --themes default,dark --output .local/stage8/8d/ui_smoke` 每档 522 个布局、合计 **1,566 项 0 finding**（日志 `.local/stage8/8d/ui_smoke.log`）；全量 pytest **1209 passed / 4 skipped**（`-W error`，431.91s，日志 `.local/stage8/8d/full_pytest.log`）；UI 门禁定向 **77 passed**（95.03s，布局审计 / 阶段 1 守卫 / 字体 / 调色板 / 列表行 / 状态反馈 / i18n）；quick UI 预算 `budgets_ok=true`（`.local/ui_bench/benchmark_ui_quick_stage8.json`；`window_show_to_first_paint_ms=139.9`、`compact_view_switch_ms=23.2`、`compact_sort_main_thread_max_ms=71.4`、`compact_filter_main_thread_max_ms=23.1`、`card_paint_cold/warm=0.79/0.57`）；Ruff check / format（342 files）、`.local/v1.17.1/ci-venv` 的 mypy（182 source files）、`check_release.py` 1.17.1 通过；以系统原生 150% 重拍受影响主界面并更新 `docs/screenshots/default-light.png` / `dark.png`（1920×1200，浅 / 深哈希不同；`settings.png` 重拍后与现有图逐像素一致，保持不变），证据在 `.local/stage8/8d/shots_default_native/` 与 `shots_dark_native/`。阶段 8 全部完成，下一步为 1B 前置动作与 N-02（等待维护者指令）；未 push / 未 tag / 未发布。
- 2026-12-23 1B 前置动作完成（本地提交 `16cb138`，未 push）：① schema v25 一次性迁移 `reading_profiles_lists_game_progress` 落地（`reader_profiles`、`reading_lists` / `reading_list_items`、`game_progress`、`saved_filters` 新列与索引 / 约束），`backup.py` 新表纳入元数据导出，`docs/SCHEMA_V25.md` 记录设计 / 回滚；新增 `test_v25_migration_preserves_v24_data_and_adds_v25_structures`、`test_v25_migration_failure_rolls_back_saved_filters_changes`、`test_v25_constraints_validate_profiles_lists_and_game_progress`，同步全部 schema 24 → 25 断言与迁移前快照 v24 → v25 校验；② `ui/reader_dialog.py` 文本 / 漫画 / PDF 拆分已在前序结构整理 `550924e` 完成（706 行）；③ 新增 `tests/comic_fixtures.py` 合成漫画夹具（单页 / 双页 / 封面偏移 / 奇数尾页 / 宽图跨页 / RTL / 长条 Webtoon / 损坏页 / 非 zip）与 `tests/test_reader.py` 校验。验证：schema / backup / 迁移定向 30 passed，`test_reader.py` 49 passed，全量 pytest **1221 passed / 4 skipped**（`-W error`，453.78s，日志 `.local/v1.17.2/1b_prep/full_pytest.log`），Ruff check / format（344 files）、mypy 182 source files、`check_release.py` 1.17.1 通过。版本号保持 1.17.1；N-02 / N-03 / N-04 功能尚未开始，下一项为 N-02（等待维护者指令）。
- 2026-12-23 N-02 漫画阅读模式完成（本地提交 `0e6e2b5`，未 push）：新增纯逻辑模块 `comic_layout.py`（方向 / 布局 / 适应归一化、宽图判定、单页 / 双页 / 漫画双页配对、RTL 组内视觉页序、适应尺寸与跨页拼接）；`reader.py` 新增 `probe_comic_page_sizes`（只读归档成员头部探测尺寸，避免全量解码）并让 `comic_locator` 仅 Webtoon 记录 `scroll_ratio`；`settings.py`（schema 仍为 13）新增 `reader_comic_direction=ltr` / `reader_comic_layout=single` / `reader_comic_fit=height` / `reader_comic_webtoon=False` 四项全局偏好与校验；三语 locale 各新增 18 key（合计 **2,027**）。`ui/reader_comic_view.py` 扩展为方向 / 布局 / 适应选项菜单、双页跨页与 RTL 按键 / 页码、`QScrollArea` 分页缩放与重缩放；新增 `ui/reader_comic_webtoon.py`（自绘纵滚动画布与滚动视图）与 `ui/reader_comic_webtoon_view.py`（Webtoon mixin：懒加载、每页单飞、失败页占位不阻塞、8 页有界缓存、滚动锚点 / 防抖保存与 `scroll_ratio` 恢复），并将 `reader_comic_view.py` 控制在 959 行、`reader_dialog.py` 786 行，符合 N-19 <1000 行约束；`ui/reader_dialog.py` 接入选项按钮、事件 / 按键 / 进度 / 持久化与关闭取消。测试新增漫画布局配对 / 视觉页序 / 尺寸探测 / locator、单 / 双 / 漫画双页与 LR / RL 遍历、适应宽度 / 原图 / 宽图横向滚动、三语选项菜单持久化、Webtoon 懒加载 / LRU / 关闭取消 / 损坏页、三语 880×620 最小控制行等覆盖。验证：全量 pytest **1238 passed / 4 skipped**（`-W error`，437.22s，日志 `.local/v1.17.2/n02/full_pytest_final.log`），Ruff check / format（347 files）、`.local/v1.17.1/ci-venv` mypy（185 source files）、`check_release.py` 1.17.1 通过；默认 / 双页 / RTL / Webtoon 截图证据在 `.local/v1.17.2/n02/shots/`（`reader_comic__zh_CN__default__n02.png` 等 4 张，审计日志 `.local/v1.17.2/n02/ui_audit_shots.log`）。版本号保持 1.17.1；N-02 已完成，N-03 未开始（等待维护者指令，不得自动进入）。

## 版本里程碑

| 版本 | 主题 |
|---|---|
| v1.0.0 | 阶段 1–10 完成：馆藏扫描、内嵌播放、游戏计时、元数据、标签、书签、整理移动、打包与自检 |
| v1.1.0 | 播放器重写（PotPlayer 风格）、安装器默认非系统盘、整理记录 |
| v1.2.x | DLsite 元数据：从自动抓取改为手动触发，最终切换公开只读 API + 可配置代理 |
| v1.3.x | 设置页、浅色 / 深色主题、版本号徽标 |
| v1.4.x–v1.10.x | 任务中心、控制器拆分、备份 / 导出 / 恢复、封面缓存、使用指南、目录监视、后台预取与基准 |
| v1.11.0–v1.13.0 | Endfield 工业风 UI、QSS → QPainter、全面去 QSS、多来源在线元数据 |
| v1.14.x | 猫娘 Logo、批量元数据、持久缓存、FTS5 搜索与高级筛选、标签树 / 别名 / 评分、空态换行修复 |
| v1.15.x | 在线来源开关、凭据迁入 Windows 凭据管理器、公开仓库审计与脱敏、Pillow 安全更新 |
| v1.16.0 | 发布工程基线：动态版本、`release.ps1`、CI 3.12/3.13、诊断包、代码签名评估 |
| v1.16.5 | 虚拟合集、馆藏体检、导入预览、阅读器、Endfield UI 重构 |
| v1.16.8 | 图片管理、混合合集、只读磁盘 / 重复查找、性能优化与代码精简 |
| v1.17.0 | 三语、全文搜索跳转、阅读器与全局版式、本地元数据与派生规则、扫描规则 UI、AVIF/HEIF、手动更新检查、高 DPI UI 收口、10k/30k/50k 合成基准 |

## 工程规划（2026-12-21 整合；2026-12-22 重排）

- 本节是唯一排期依据：整合原「下一阶段待办」「UI / 信息架构优化计划」「持续体验与阅读器工程计划」「性能工程补充」、交接文档的整体审阅建议、2026-12-21 复审发现（RV-1 至 RV-6）、2026-12-21 复审发现（RV-1 至 RV-6）与 **2026-12-22 UI 审计（RV-7 至 RV-17）**，以及 **2026-12-23 UI 审阅（RV-18 至 RV-26，阶段 8）**。截至 2026-12-22，阶段 0–7 均已本地提交（阶段 7 为 `0b92a03`）；阶段 7 的实现与验证已完成，下一版本号确定为 **1.17.1**；维护者已确认取消 RV-11、保留 RV-13、v1.17.1 不签名，第二台干净机器验证暂缓。
- 编号沿用既有约定：`P1-n` / `P2-n`（确认的待办）、`UI-n`（UI / 信息架构工作包）、工作包 `A–G`、`PF-n`（性能包）；复审 / 审计发现用 `RV-n`（RV-1–RV-6 为 2026-12-21 复审；RV-7–RV-17 为 2026-12-22 UI 审计，已本地提交 `0b92a03`）。完成一项勾选或更新状态，并补充测试、基准或人工验收证据。
- 产品范围与边界以 [DECISIONS.md](DECISIONS.md) 为准，目标设计规则以 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) 第 7 节为准；与本规划冲突时先修订文档再动代码。版本号与发布日期由维护者在每次收口时决定。

### 前置约束（实施前冻结）

- **页面类型**：主窗口是控制台（馆藏 + 详情工作区）；设置与对话框是阅读页；不使用展示页的大字标效果。
- **变体卡**：`archive`；浅色暖纸与深色高对比；`signal` 仅做填充；切角只给可点击控件（装饰性容器切角的项目例外见 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6，2026-12-23）；信息密度偏紧凑；短促机械动效；主视觉来自馆藏网格与右侧详情，不新增装饰插画。
- **内容优先级**：当前视图的馆藏与详情 > 搜索 / 筛选 / 播放或阅读 > 继续与视图选项 > 低频工具。每屏只保留一个主操作；危险操作不与主操作竞争。
- **既有 token**：沿用字号 11 / 13 / 15 / 18 / 24 / 30 / 38 与 `SPACE_SCALE = {0,4,8,12,16,24,32}`；只使用现有 `ink / muted / attention / signal / trace` 等颜色；不使用 QSS，不引入新字体、圆角、投影、发光或装饰性渐变。
- **Endfield 约束**：切角语义、危险红范围、控件级黄色面积与标签数据色按 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6「项目接受的例外」（2026-12-23）执行；`signal` 只做填充；编号、日期、计数与快捷键都必须是真实数据；动效只回应操作或状态变化，并遵循减少动态效果。
- **规划基线**（2026-12-21，1120×680 离屏空库测量）：9 个一级导航与“馆藏分类”单组平铺；空库出现 22 个带文字按钮而空态内 0 个按钮；顶部有工具栏、筛选、元数据操作、结果信息 4 排；工具菜单 8 项平铺。目标不是单纯减少控件，而是每个保留项都有单一职责。
- **非目标**：本轮不更换视觉主题、不引入网页 / Tailwind、不新增数据模型；不把删除或批量移动加入卡片右键菜单；不改变现有只读、确认与数据库备份边界（PDF / DOCX 阅读见 [ROADMAP_HISTORY.md](ROADMAP_HISTORY.md) 工作包 G）。

### 工作项索引与统一排期

**已完成（阶段 0–6，均已提交并推送至 main）**

| 编号 | 工作项 | 级别 / 定位 | 状态 | 前置 | 阶段 |
|---|---|---|---|---|---|
| RV-1 | 懒创建工作区补齐 `polish_endfield`（含回归测试） | P1 | 已修（已提交 `9f9b947`） | — | 阶段 0 |
| RV-2 | 元数据对话框字段重叠（滚动区 / 弹性简介 + 兄弟重叠审计 + 重拍截图） | P1 | 已修（已提交 `9f9b947`） | — | 阶段 0 |
| PF-6 | 可复现的 UI 性能基准与预算 | P1（先做） | 已完成（2026-12-21 基线） | — | 阶段 1 |
| P1-1 | 修正“移除目录”的数据语义 | P1 | 已完成（已提交 `d35a6d3`） | schema v24 | 阶段 2 |
| P1-2 | 大库搜索与筛选不阻塞界面 | P1 | 已完成（已提交 `18301bd`） | PF-6 改前基线 | 阶段 2 |
| P1-3 | 让增量索引真正只处理变化 | P1 | 已完成（已提交 `18301bd`） | — | 阶段 2 |
| PF-3 | SQLite 与查询投影降耗 | P2 | 已完成（已提交 `18301bd`） | P1-2 | 阶段 2 |
| PF-2 | 应用级 I/O 调度、优先级与背压（含取消 / 范围预取、RV-3、RV-6） | P1 | 已完成阶段 2 范围（已提交 `18301bd`；B 最小活动入口见阶段 3） | 与 B 同批设计 | 阶段 2–4 |
| PF-4 | 启动与首屏按需初始化 | P2 | 已完成（已提交 `18301bd`） | — | 阶段 2 |
| PF-1 | 绘制路径零 I/O：异步封面与缩略图 | P1 | 已完成（已提交 `18301bd`） | PF-2 收尾；RV-4 / RV-5 | 阶段 2 |
| A | 会话状态与开关（含设置 schema v13） | 体验批次 1 | 已完成（已提交 `c6f94f0`） | — | 阶段 3 |
| UI-1 | 收紧一级与二级入口 | 低风险（先做） | 已完成（已提交 `c6f94f0`） | — | 阶段 3 |
| E | 拖放文件夹到导入预览 | 体验批次 1 | 已完成（已提交 `c6f94f0`） | — | 阶段 3 |
| B | 统一活动中心 | 体验批次 1→2 | 已完成（阶段 3 最小 `c6f94f0`；阶段 4 完整面板 `5c0d339`） | PF-2 同批设计 | 阶段 3（最小）→ 阶段 4（完整） |
| UI-2 | 让操作跟随当前情境 | 中等 | 已完成（已提交 `5c0d339`） | UI-1；P1-2 同批验收 | 阶段 4 |
| D | 批量回执与会话内撤销 | 体验批次 2 | 已完成（已提交 `5c0d339`） | UI-2 选中态操作条 | 阶段 4 |
| C | 卡片 / 紧凑列表视图 | 体验批次 2 | 已完成（已提交 `5c0d339`） | P1-2 完成 | 阶段 4 |
| G1 | 阅读器：可重排文本的字号选择 | 阅读器线 | 已完成（已提交 `b373f8d`） | 14 / 17 / 20 / 24 / 28 / 32 下拉 + A± 同步 | 阶段 5 |
| G2 | DOCX 阅读 | 阅读器线 | 已完成（已提交 `b373f8d`） | 标准库解析、ZIP 上限保护 | 阶段 5 |
| G3 | PDF 只读查看 | 阅读器线 | 已完成（已提交 `b373f8d`） | QtPdf 冻结可行性通过、只读 PdfReaderView | 阶段 5 |
| G4 | 漫画标准 / 沉浸模式与底部控制行 | 阅读器线 | 已完成（已提交 `b373f8d`） | 默认沉浸、2.5 s 自动隐藏、边距 8 | 阶段 5 |
| PF-5 | 大图、漫画与 PDF 的解码异步化 | P2 | 已完成（已提交 `b373f8d`） | 图片 / 漫画有界 worker、PDF 异步就绪 | 阶段 5 |
| UI-3 | 整合工作区与统一命令组件 | 结构 | 已完成（已提交 `630d562`） | UI-1 / UI-2、设计说明更新 | 阶段 6 |
| F | 命令面板与快捷键帮助 | 结构 | 已完成（已提交 `630d562`） | UI-3 的 `CommandSpec` | 阶段 6 |
| RV-3 至 RV-6 | 复审 P2 / P3 跟进 | P2–P3 | 已修（随阶段 2 PF-1 / PF-2；已提交 `18301bd`） | — | 随 PF-1 / PF-2 |

**阶段 7（2026-12-22 重排并实施；7A → 7B；已本地提交 `0b92a03`，未发布；目标版本 1.17.1；RV-11 已取消回退、RV-13 保留）**

| 编号 | 工作项 | 级别 | 状态 | 前置 | 阶段 | 来源 |
|---|---|---|---|---|---|---|
| RV-7 | 深色主题选中行文字对比度（4 个对话框） | P0 | 已完成（`0b92a03`） | — | 阶段 7A-1 | 2026-12-22 UI 审计 |
| RV-8 | 中文界面按钮 `▾` 缺字（7 个文案键 + 工具按钮） | P0 | 已完成（`0b92a03`） | — | 阶段 7A-1 | 同上 |
| RV-14 | 星评空星对比度不足（浅 1.41:1 / 深 1.30:1） | P1 | 已完成（`0b92a03`） | — | 阶段 7A-1 | 同上 |
| RV-12 | 顶部统计带过重、重复且字号脱刻度 | P1 | 已完成（`0b92a03`） | — | 阶段 7A-1 | 同上 |
| RV-9 | en / ja 详情面板字段与按钮裁切 | P0 | 已完成（`0b92a03`） | — | 阶段 7A-2 | 同上 |
| RV-10 | en / ja 侧栏品牌区与笔记卡裁切 | P0 | 已完成（`0b92a03`） | — | 阶段 7A-2 | 同上 |
| RV-11 | 主操作通胀（同屏多枚主按钮） | P1 | **已取消**（2026-12-22 维护者决定；`0b92a03` 中相关主按钮降级与动态切换已在工作树回退，保留原按钮角色） | — | 阶段 7A-3（不执行） | 2026-12-22 UI 审计 |
| RV-13 | 选中态整块铺黄（面积过大） | P1 | 已完成并保留（`0b92a03`；维护者确认执行推荐方案 A） | 先修订 `DESIGN_SYSTEM` 选中态约定 | 阶段 7A-3 | 同上 |
| RV-15 | 进度条一律 `signal`，容量条与进行中不可区分 | P2 | 已完成（`0b92a03`） | — | 阶段 7A-4 | 同上 |
| RV-16 | `EmptyCanvas` 十字与圆环标记（仅代码可见） | P2 | 已完成（`0b92a03`） | — | 阶段 7A-4 | 同上 |
| RV-17 | 审计门禁补齐：文本适配 + 对比度（三语 × 100%–150%） | P2 | 已完成（`0b92a03`） | RV-7–RV-9 / RV-10 / RV-14 | 阶段 7A-4 | 同上 |
| P2-1 | CI 与发布门禁对齐文档 | P2 | 已完成（`0b92a03`） | — | 阶段 7B | v1.17.0 发布时确认 |
| P2-2 | 中日文短词搜索与查询开销 | P2 | 已完成（`0b92a03`） | —（P1-2 已完成，可直接复用其后台查询与索引改造） | 阶段 7B | v1.17.0 发布时确认 |
| P2-3 | 完整备份与 JSON 导入 | P2 | 已完成（`0b92a03`） | — | 阶段 7B | v1.17.0 发布时确认 |
| P2-4 | 日语 UI 文本用字优化（温和减少片假名 + 术语统一） | P2 | 已完成（`0b92a03`；歧义默认决定已获维护者接受） | 先确认日语术语对照表；文本适配依赖 RV-17 | 阶段 7B | 2026-12-22 新增 |

**阶段 8（2026-12-23 审阅新增；并入 v1.17.2，先于 1B；RV-22 随 RV-11 取消不执行）**

| 编号 | 工作项 | 级别 | 状态 | 前置 | 阶段 | 来源 |
|---|---|---|---|---|---|---|
| RV-18 | en / ja 详情面板仍溢出被裁（RV-9 未闭环） | P0 | 已修（本地提交 `00f486b`） | — | 8B-1 | 2026-12-23 UI 审阅 |
| RV-19 | 整理记录对话框空态塌陷 | P1 | 已修（本地提交 `4a68195`） | — | 8B-2 | 同上 |
| RV-20 | 合集 / 成员列表两行文本被压成单行 | P1 | 已修（本地提交 `2b53fd1`） | — | 8B-3 | 同上 |
| RV-21 | 选择操作条折行 | P1 | 已修（本地提交 `ab1f7b0`） | — | 8B-4 | 同上 |
| RV-22 | 同屏多枚 ink 主按钮 | P1 | **不执行**（与 RV-11 同决定，2026-12-23 确认） | — | — | 同上 |
| RV-23 | 元数据完整度超长行硬裁 | P2 | 已修（本地提交 `41a5c89`） | — | 8C-1 | 同上 |
| RV-24 | 维护对话框空闲进度条空槽 | P2 | 已修（本地提交 `a437833`） | — | 8C-2 | 同上 |
| RV-25 | 合集弹窗重复解释文字 | P2 | 已修（本地提交 `583b559`） | — | 8C-3 | 同上 |
| RV-26 | 布局审计守卫补齐（滚动页宽 / 多行行高 / 空态与选择条） | P2 | 已修（本地提交 `8ea742d`） | — | 8C-4 | 同上 |
| RV-12 遗留 | 分类 / 合集页仍显示整库 Telemetry → 仅在「全部馆藏」显示 | P1 遗留 | 已修（本地提交 `d76ebf1`） | — | 8C-5 | 2026-12-23 审阅复核 |
| 设计取舍 | 与 endfield-ui 固定规则 4 处取舍（切角语义 / 危险红范围 / 黄色面积 / tag 数据色） | 已拍板 | **已拍板**（2026-12-23：全部接受为项目例外，写入 DESIGN_SYSTEM §6） | — | 8A | 同上 |

### 阶段与批次

阶段 0–7 的交付、验证与退出记录（含当时的全量测试数字与提交哈希）已于 2026-12-23 移入 [ROADMAP_HISTORY.md](ROADMAP_HISTORY.md)；本节只保留当前阶段 8。

**阶段 8 · 审阅修复（2026-12-23 新增；并入 v1.17.2，先于 1B）**

维护者 2026-12-23 决定：**不单独发 1.17.2 补丁**；阶段 8 的审阅修复与原 v1.17.2 的 18 项功能同属 **v1.17.2**，阶段 8 排在 1B / N-02 之前；RV-11 取消决定维持（RV-22 不执行）；**RV-12 遗留选 A**（改实现：仅「全部馆藏」显示整库 Telemetry，排入 8C-5）；**与 endfield-ui 的 4 处取舍全部选 A**（接受为项目例外并写入 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6）。本阶段只改 UI 与测试，不改 schema、不加功能。

- **8A · 文档登记（2026-12-23 已完成）**：在 ROADMAP 登记 RV-18–RV-26 与阶段 8，更新 HANDOFF、DECISIONS 与 DESIGN_SYSTEM；两项拍板已落文档——RV-12 遗留选 A（改实现，见 8C-5）与 endfield-ui 4 处取舍选 A（写入 `DESIGN_SYSTEM.md` §6「项目接受的例外」）。
- **8B · P0 与 P1（按序，每项先写失败测试）**：RV-18（2026-12-23 已修并本地提交 `00f486b`）→ RV-19（2026-12-23 已修并本地提交 `4a68195`）→ RV-20（2026-12-23 已修并本地提交 `2b53fd1`）→ RV-21（2026-12-23 已修并本地提交 `ab1f7b0`）；按维护者要求完成 8B-4 后暂停，不自动进入 8C-1 · RV-23。
- **8C · P2、守卫与 RV-12 遗留（按序）**：RV-23（2026-12-23 已修并本地提交 `41a5c89`）→ RV-24（2026-12-23 已修并本地提交 `a437833`）→ RV-25（2026-12-23 已修并本地提交 `583b559`）→ RV-26（2026-12-23 已修并本地提交 `8ea742d`；按维护者要求完成 8C-4 后暂停，不自动进入 8C-5 · RV-12 遗留）→ RV-12 遗留（2026-12-23 已修并本地提交 `d76ebf1`）。
- **8D · 验证（2026-12-23 已完成）**：真实 Windows 三语 × 双主题 × 100 / 125 / 150% 布局冒烟 1,566 项 0 finding；全量 pytest **1209 passed / 4 skipped**（`-W error`，431.91s）；UI 门禁定向 **77 passed**；Ruff check / format（342 files）；mypy 用 `.local/v1.17.1/ci-venv`（182 source files）；quick UI 预算 `budgets_ok=true`；系统原生 150% 重拍受影响主界面截图并更新 `docs/screenshots/default-light.png` / `dark.png`；同步 CHANGELOG / ROADMAP / PROJECT_MAP / DESIGN_SYSTEM / HANDOFF。证据在 `.local/stage8/8d/` 与 `.local/ui_bench/benchmark_ui_quick_stage8.json`。
- 退出：RV-18–RV-21、RV-23–RV-26 修复并有回归守卫（RV-26 的守卫能复现 RV-18–RV-21 的问题并转绿）；RV-22 标注与 RV-11 同决定；RV-12 遗留按拍板 A 修复并测试；4 处取舍已写入 `DESIGN_SYSTEM.md` §6。**阶段 8 退出条件已满足（2026-12-23）。**

### v1.17.2 待办与工程规划（2026-12-22 维护者确认）

本节是 2026-12-22 维护者确认的下一版本待办、整体工程规划与设计决定。**下列工作项统一纳入 v1.17.2 单一版本**（不再拆 v1.18 / v1.19 / v1.20），按批次小步合入、统一验收与发布；N-01 图片查看器改造已随 1.17.1 发布（版本号保持 `1.17.1`，尚未 bump），不再占用 v1.17.2 范围。`v1.17.2` 版本号与发布文档在功能收口时再升，其余工作项尚未开始。2026-12-23 维护者决定**不单独发补丁**：**阶段 8 审阅修复（RV-18–RV-26，先于 1B）也并入 v1.17.2**，发布后修复 `e038fde` / `c4533a7` / `c81f359` 一并随该版本发布；18 项功能的内容与批次顺序不变。

**来源、范围与现状核对**

- **来源**：同类产品对标建议中维护者选中的 A1、A2、A4、B1、B2、B5、B4、C1、D3、E1、**F 整包**、G1、G2、G4、H5、H7、I5、J3；另追加 **N-01 图片查看器 Windows 11 风格图形化改造**（上一张 / 下一张为两侧箭号、全屏 / 关闭图标化、操作逻辑仿照 Windows 11 看图）。
- **B5 已实现，只做验收**：`tagging.py` 已有 `Tag.parent_id` / `aliases`、`tag_aliases` 表、标签树 / 合并与标签管理对话框（v1.14 起），不重复立项；本项只核对三语 UI、筛选、搜索、合并 / 删除联动是否完整，发现缺口再修。
- **F1 / F2 / F3 全部在 v1.17.2 范围内**：F1（本地启动）与 F2 的启动动作、计时、会话历史已在 `games.py` 等模块落地，作为验收基线保留并补齐缺口；F2 新增「游戏完成状态」，F3 新增「大屏 / 全屏模式」。不重写已有启动器与计时。
- **B4 / E1 / G2 基于既有能力扩展**：批量标签分配与选中态操作条已存在，B4 补拖拽打标与批量移除闭环；`backup.export_metadata` / `import_metadata` 已有 JSON 导出与导入，E1 增加 XMP sidecar / 便携元数据包导出（**只读，不写回原文件**）；`availability` 已有 `offline / missing` 状态，G2 补缓冲区分组与自动归位。
- **G1 / G4 复用只读检测**：`storage/duplicates.py`、`storage/similar_images.py` 与 `maintenance.py` 已有只读报告 / 相似图分组入口，新工作只在人工决策流与漫画 / PDF 重复页检测；**全程不自动删除、不移动、不重命名媒体文件**。
- **I5 / J3 与可维护性现状**：`scripts/benchmark_ui.py` 的 `not_available.comic_page_turn_ms` 仍写 `not implemented yet (work item G4, stage 5)` 且缺 5 千条中档档位；源文件中有 15 个达到 1000 行（N-01 已把 `ui/image_viewer.py` 拆至 822 行，具体清单见 N-19），维护者要求 **v1.17.2 同时把「代码易于维护」作为交付目标**，不只是功能清单（见下方「可维护性要求」与扩展后的 N-19）。
- **工程约束**：不引入“明确不做”能力（实时监控、自动整理、媒体服务器、云同步、账号 / 遥测、DRM、自动更新、插件系统、通用自定义字段、macOS / Linux）；不动已有只读 / 确认 / 备份边界；新增数据库结构必须递增 schema（当前 **v25**，v25 一次性迁移已落地并保留 v24 数据升级测试）、写迁移与迁移测试，保留旧库数据可升级；UI 改动继续走三语 × 双主题 × 100%–150% × 1120×680 / 1280×800 的布局与对比度守卫；三语 `locales` 同步。

**工作项索引（N-01 已转入 1.17.1；其余待办）**

| 编号 | 来源 | 工作项 | 级别 | 批次 | 前置 / 依赖 | 状态 |
|---|---|---|---|---|---|---|
| N-01 | 新增 | 图片查看器 Windows 11 布局 / 图形化改造（两侧箭号、全屏 / 关闭图标、底部停靠缩放条、交互按确认口径） | P0 | 1A | 视觉 / 窗口 / 操作口径已确认；底部缩放条不遮挡图片 | 已实现并随 1.17.1 发布（2026-12-23） |
| N-02 | A1 | 漫画阅读模式：RTL、双页跨页、Webtoon 无限滚动、适应高度 / 宽度 / 原图 | P0 | 1B | — | 已实现（本地提交 `0e6e2b5`；未 push） |
| N-03 | A2 | 阅读配置按系列 / 库记忆（方向、布局、缩放、沉浸等） | P1 | 1B | N-02；数据库迁移合并为 schema v25 | 待办 |
| N-04 | A4 | 有序阅读 / 观看队列（跨分类、手动排序、进度联动） | P1 | 1B | 同一 schema v25 迁移 | 待办 |
| N-05 | B1 | 智能合集 / 虚拟书库（基于保存筛选动态归集，联动标签浏览器） | P0 | 1C | 复用 `saved_filters` / `LibraryFilterState` | 待办 |
| N-06 | B2 | 标签浏览器三态过滤（包含 → 排除 → 取消）+ 多选与筛选摘要 | P0 | 1C | 与 N-05 共用筛选状态，先改模型再改 UI | 待办 |
| N-07 | B4 | 拖拽打标与批量增删标签闭环（保留 manual / metadata 只读边界） | P1 | 1C | — | 待办 |
| N-08 | B5 | 标签层级 / 别名一致性验收（已实现，无缺口即关闭） | P2 | 1C | — | 待验收 |
| N-09 | C1 | 搜索结果预览窗格（命中高亮、上一处 / 下一处、路径与元数据） | P0 | 1C | 复用 `fulltext` 命中片段 | 待办 |
| N-10 | D3 | 多图对比视图（并排 / 叠加滑块 / 差异对比，同步缩放平移） | P1 | 2A | N-01 的图标与画布组件 | 待办 |
| N-11 | E1 | 元数据便携导出（XMP sidecar / 可移植元数据包，不写回原文件） | P1 | 2A | 在现有 JSON 导出上扩展 | 待办 |
| N-12 | F | 游戏包：F1 / F2 验收、F2 游戏完成状态、F3 大屏 / 全屏模式 | P1 | 2B | 新表并入 schema v25 | 待办 |
| N-13 | G1 | 重复 / 相似图片成对决策流（分类、撤销上一步、不自动删除） | P0 | 2C | N-10 对比视图 | 待办 |
| N-14 | G2 | 暂不可用缓冲区（离线 / 缺失 / 移动中条目集中展示并自动归位） | P1 | 2C | 复用 `availability` 与根 / 卷状态 | 待办 |
| N-15 | G4 | 漫画 / PDF 重复页检测（只读报告，人工确认，不自动删除） | P2 | 2C | 复用后台任务与取消 | 待办 |
| N-16 | H5 | 每分类视图布局记忆（视图、排序、列宽、详情栏折叠） | P1 | 2D | 扩展 `ui_state.json`（schema 1 → 2） | 待办 |
| N-17 | H7 | 首次启动向导与扫描回执（添加目录 → 扫描摘要 → 查看活动） | P1 | 2D | 复用扫描结果 / `ActivityService` | 待办 |
| N-18 | I5 | 基准缺口补齐（漫画翻页、5 千条中档、预览 / 对比交互） | P1 | 3A | N-02 / N-09 / N-10 落地后统一测量 | 待办 |
| N-19 | J3 | 大文件渐进拆分与可维护性工程（15 个 ≥1000 行文件，触碰时拆） | P2 | 3B | 每步保持行为测试通过；横切全部批次 | 待办 |

**批次 1 · 图片查看器、阅读与检索**

**1A · N-01 图片查看器 Windows 11 布局 / 图形化改造（P0，先做；口径已确认）**

- **已确认视觉与窗口口径**：**保留 Endfield 风格**（切角、纯色、无圆角阴影、无 QSS），只借 Windows 11 看图的布局与交互；**保留原生系统标题栏**，全屏与关闭图标放在画布内（右上角），不做无边框自绘标题栏。
- **目标**：把 `ui/image_viewer.py` 从「头部 + 提示 + 底部文字按钮的对话框」改为「图片优先 + 悬浮图形控件」的查看器：两侧上一张 / 下一张箭号、右上角全屏与关闭图标、底部缩放控制；保留现有多图异步解码、预览 → 全尺寸、192 MiB 缓存与代次取消（PF-5）。
- **2026-12-23 审查修复**：单图也保留左右禁用态箭号；底部缩放条改为画布下方独立停靠栏；把约 300 行 `ImageViewCanvas` 抽到 `ui/image_canvas.py`（`image_viewer.py` 降到约 820 行，满足 <1000 行约束）；移除 `keyPressEvent` 中与 `QShortcut` 重复的按键分支并补齐 `Ctrl+Shift++`；修复 `ViewerIconButton` 悬停时按下态不生效的问题；为完整备份 manifest 增加 Windows 盘符 / 冒号 / 嵌套路径拒绝校验。
- **界面结构**：
  - 移除常驻的 `DialogHeader`、`_hint_label`、文字版上一张 / 下一张与循环提示；快捷键说明改放 `accessibleDescription` / tooltip，不占用图片区域；窗口标题仍保留文件名（`image.window_title`）。
  - 画布铺满可用区域；上一张 / 下一张为左右边缘垂直居中的切角悬浮按钮（QPainter 绘制 chevron），单图保留禁用态、多图按首尾禁用（**到两端停止，不循环**）；窗口模式常显，全屏模式空闲约 2.5 秒自动隐藏，鼠标移动 / 点击 / 键盘操作后重新显示。
  - 右上角悬浮：全屏 / 退出全屏（对角箭头）与关闭（X）；左侧悬浮信息牌显示文件名（中间省略，上限 440 px）与 `index / count`。
  - 底部中央缩放条：缩小、缩放百分比、放大、适应窗口、`100%`，作为画布下方的独立实色停靠栏，**不悬浮、不遮挡图片**；全屏时随悬浮控件自动隐藏；单图 / 坏图 / 缺失图逻辑不变。
  - 新增 `ui/viewer_icons.py` 模块（已落地初版）：QPainter 矢量图标（chevron、close、fullscreen / exit-fullscreen、zoom-in / out、fit）+ 可复用的切角图标按钮 `ViewerIconButton`；**不使用字体 glyph**，提供 default / hover / pressed / focused / disabled 状态、≥40×40 px 命中区、三语 tooltip / `accessibleName`，供后续 N-10 复用。
- **已确认操作逻辑**：
  - **不改**：保留 Ctrl+滚轮缩放（普通滚轮不缩放）；保留 Ctrl+0 适应窗口、Ctrl+1 100%、Ctrl+= / Ctrl+- 缩放；放大后可拖动平移。
  - **不切换**：单击图片不切换「适应窗口 ↔ 100%」。
  - **到两端停止**：← / →、PageUp / PageDown、按钮均在首尾停下，不循环、不再显示循环提示。
  - **保持全屏**：双击画布仍切换全屏；F11 切换全屏；全屏下 Esc 退出全屏，窗口模式 Esc 关闭；Home / End 跳到首尾。
  - 所有解码继续在 `_decode_pool` 后台执行，UI 线程只做显示与控件状态更新。
- **验收**：单图 / 多图 / 坏图 / 缺失图 / 4K 图正常；每个图标按钮有键盘等价路径、可读 tooltip / accessibleName 与禁用态；`tests/test_image_viewer.py` 覆盖导航停在两端、全屏切换、全屏悬浮控件显隐、缩放、异步解码、缓存上限与图标按钮几何；三语 × 浅深主题 × 100 / 125 / 150% × 1120×680 与 1280×800 布局审计 0 finding；重拍查看器截图；图片打开 / 翻页相对 `.local/v1.17.1/benchmark_ui_50000.json`（open 7.26 ms / flip 5.4 ms）不退化。
- **实现位置**：`ui/image_viewer.py`、`ui/image_canvas.py`（新）、`ui/viewer_icons.py`（新）、`tests/test_image_viewer.py`、`tests/test_media_dialogs.py`、`tests/ui_layout_audit.py` 相关断言、`docs/screenshots/`。

**1B · N-02–N-04 阅读与观看队列**

- **N-02 漫画阅读模式（A1，P0）**：扩展 `reader_dialog.py` 漫画视图，在现有标准 / 沉浸两模式与底部悬浮控制行上增加：阅读方向（左→右 / 右→左）、页面布局（单页 / 双页 / 漫画双页）、Webtoon 连续纵向滚动（按页懒加载，复用有界 worker 与缓存）、适应高度 / 宽度 / 原图；左右键语义随 RTL 方向调整，双页跨页时按左右页组合并考虑封面单页偏移。Webtoon 需保持解码取消、内存上限与滚动位置记忆。
  - 验收：LR / RL 与单 / 双页组合翻页不丢页；封面、奇数页尾页、跨页宽图正确配对；Webtoon 连续滚动流畅且不一次性解码全部页；三语控制行在 880×620 与 150% 下不溢出；`tests/test_reader.py` / `test_reader_dialog.py` 扩展并重拍漫画截图。
- **N-03 阅读配置记忆（A2，P1）**：先建立阅读偏好模型：方向、布局、适应方式、Webtoon、沉浸模式等全局默认继续走现有设置；按系列 / 条目保存覆盖值，建议新增 `reader_profiles` 表（`item_id` 或系列标识、profile JSON、updated_at）并迁移到 schema v25；无配置时回落默认。
  - 验收：切换系列 / 条目后自动恢复其方向、布局、缩放与滚动；修改默认不影响已有覆盖项；旧数据库迁移、损坏 JSON 回落、删除条目清理；覆盖「同一条目跨阅读器重开」与三语设置说明。
- **N-04 有序阅读 / 观看队列（A4，P1）**：新增用户命名的队列（如「周末补番」「待读漫画」），可跨分类加入条目、拖拽排序 / 移除、显示当前进度与下一项；从「继续」或合集页进入，队列本身不改写条目状态、不自动播放；建议新增 `reading_lists` 与 `reading_list_items` 表（schema v25）并接入回执 / 撤销（会话内）。
  - 验收：新增 / 重命名 / 删除队列、跨分类成员、排序持久化、条目被移除 / 缺失时占位不崩溃；删除条目级联清理；测试覆盖服务层与 UI（含三语最小窗口）；不触碰现有「虚拟合集」「混合合集」语义。

**1C · N-05–N-09 组织与搜索**

- **N-05 智能合集 / 虚拟书库（B1，P0）**：基于现有 `saved_filters` / `LibraryFilterState` 扩展为可固定在侧栏「整理」的智能合集：保存筛选条件（分类、搜索、标签、评分、年份、可用性、完成状态等），点击即应用并把范围限制到该合集；展示实时计数与失效条件提示。建议给 `saved_filters` 增加 `is_smart` / `sort_order` / `icon`（或新表 `smart_collections`），旧筛选方案仍可用；不改变手动虚拟合集 / 混合合集。验收：修改标签 / 评分 / 扫描后合集计数自动更新，条件删除后安全降级，三语 UI 与旧数据迁移测试通过。
- **N-06 标签浏览器三态过滤（B2，P0）**：先扩展 `LibraryFilterState`（新增 `excluded_tags`，旧 JSON 默认空、保存筛选兼容），再在标签筛选面板实现三态点击：包含 → 排除 → 取消；Ctrl / Shift 多选；chips 区分包含 / 排除；SQL 使用 `NOT EXISTS` 排除，并与 N-05 的智能合集条件互通。验收：包含、排除、任意 / 全部组合结果正确；标签计数、已保存筛选回放、智能合集、三语文案与键盘操作全部覆盖；旧筛选方案读取不回退。
- **N-07 拖拽打标与批量增删（B4，P1）**：提供可见落点（标签管理 / 整理工作区的标签列表或紧凑标签栏），支持将一个或多个已选条目拖到标签行完成批量添加，并在同一入口批量移除；继续遵守 manual / metadata 来源只读规则、回执与 `UndoService`。验收：多选拖拽、取消、重复标签、来自元数据的只读标签与失败原因分组均有测试；不引入自动整理或后台写盘。
- **N-08 标签层级 / 别名验收（B5，P2，待验收）**：核对父子标签在筛选、搜索、合并、重命名、删除、智能合集和导入导出中的联动；核对别名搜索命中原标签与展示；三语提示与可访问性。无缺口即标记完成，有缺口再列修复；不新建平行标签体系。
- **N-09 搜索预览窗格（C1，P0）**：为全文搜索（及馆藏搜索若命中片段可用）增加右侧 / 可折叠预览窗格：选中结果后显示更大字号的命中片段，高亮全部关键词并提供「上一处 / 下一处」，同时显示路径、分类、大小与可用操作（打开、在文件夹中显示、定位全文）；窄窗口时改为结果下方抽屉，不挤压结果列表到不可用。验收：长文本、CJK 与英文混排、多个命中、零命中、损坏文本源、三语与 150% 布局；`fulltext_search_dialog` 现有键盘导航不回归，并有离屏测试与截图。

**批次 2 · 整理、互操作与体验**

- **N-10 多图对比视图（D3，P1）**：新增只读对比对话框（从图片页 / 相似图片结果进入，可选 2–4 张）：并排、叠加滑块、差异三种模式；同步缩放 / 平移、键盘切换、标题显示文件名与尺寸；复用 N-01 的画布与 `viewer_icons` 图标按钮，不写文件。验收：合成测试图在三种模式下的差异显示、缩放同步、高 DPI 清晰度、关闭取消解码；三语布局审计与截图。
- **N-11 元数据便携导出（E1，P1）**：在现有 JSON 导出 / 导入（`backup.py`）上新增「导出可移植元数据包」：按源根相对路径生成 `.xmp` sidecar（标题、标签、评分、备注等可映射字段）+ `manifest.json`，可选打包 zip；**明确只导出副本，不修改源文件与 modification time**，也不写入用户未确认的字段；导入仍走既有 JSON 预览 / 冲突流程。验收：导出目录结构与源一致、源文件 mtime / hash 不变、Unicode 路径安全、XMP 可被常见工具读取（测试断言 XML 结构）；冲突预览与坏包拒绝保持。
- **N-12 游戏包（F1 / F2 / F3，P1，全部在范围内）**：① **F1 验收**：确认现有启动动作（多动作、参数、工作目录、三种跟踪方式）与最近启动能力，缺口补齐但**不重写**；② **F2 完成状态**：在已有会话历史、累计游玩时长基础上新增游戏完成状态（进行中 / 已通关 / 已完成 / 放弃 / 计划中，新表 `game_progress` 或等价结构，并入 schema v25），接入详情、筛选 / 排序、卡片标记与撤销；③ **F3 大屏 / 全屏模式**：大卡片、键盘 / 手柄焦点导航、启动 / 查看记录 / Esc 退出，不自动启动。验收：状态切换与筛选 / 导出 / 迁移测试，全屏模式三语 / 最小窗口 / 150% 布局与焦点测试；不改动游戏文件、不接管 Windows 快捷方式。
- **N-13 重复 / 相似图片成对决策流（G1，P0）**：把 `DuplicatesDialog` / `SimilarImagesDialog` 从纯报告升级为逐组 / 逐对整理：每组选主项，其余可标记为「重复候选 / 相似替代 / 无关」，支持撤销上一步、按未处理过滤、显示对比入口（N-10）；**只生成决策与只读清理清单（可导出 JSON / 复制路径），绝不自动删除或移动**。首版决策与会话绑定（不落库），需持久化「已忽略对」时再评估独立表。验收：撤销恢复、组间切换、损坏 / 缺失图片、批量性能、三语文案与布局；测试断言无文件系统写 / 删调用。
- **N-14 暂不可用缓冲区（G2，P1）**：新增「暂不可用」视图 / 区分组，集中列出所在根离线、卷未挂载、条目缺失、移动中的条目，显示原因、最后可见时间、所属根 / 卷与可用操作（重新定位、打开根管理、查看活动）；根 / 卷恢复后自动刷新并让条目归位，保留评分 / 标签 / 合集关系与历史。验收：用可控的根 / 卷 mock 覆盖离线 → 恢复全流程、启动时离线不误报为删除、扫描与合集统计排除 / 恢复正确；无数据丢失。
- **N-15 漫画 / PDF 重复页检测（G4，P2）**：维护工具新增只读「重复页」检查（任务中心可见进度 / 取消）：对 CBZ/ZIP 漫画页与 PDF 页做轻量像素 / 感知哈希比对，输出重复组与页码，不自动删除页面或改写归档；限制页数 / 文件大小 / 解压上限，失败只影响当前文件。验收：含重复页的合成 CBZ 与 PDF、损坏 / 加密 PDF、空页、性能上限与取消；测试断言不改写任何归档 / PDF。
- **N-16 每分类视图布局记忆（H5，P1）**：把 `ui_state.json` 升到 schema 2：按导航分类 / 合集页记录视图模式（卡片 / 紧凑）、排序键与方向、紧凑列宽、详情栏合并状态等；旧 schema 1 自动迁移，损坏 / 未知版本回落默认；设置中关闭「记住界面状态」时一并停止保存并清理。验收：各分类独立恢复、重启与副屏 / DPI 变化、关闭开关清理、迁移与容错测试。
- **N-17 首次启动向导与扫描回执（H7，P1）**：无根目录首次启动显示三步引导（欢迎与实际边界说明 → 添加 / 拖入文件夹 → 扫描结果摘要），可跳过；非首次不打扰。扫描完成用活动任务事件生成可关闭回执：新增 / 更新 / 跳过 / 失败数量、耗时、「查看活动」「打开未分类」；错误只显示脱敏摘要，详细日志留在原入口。验收：空库首启、已有根不触发、部分失败、跳过后再打开、三语与最小窗口 / 150% 布局审计；不引入遥测、不自动扫描未确认路径。

**批次 3 · 性能与可维护性工程**

- **N-18 基准缺口补齐（I5，P1）**：`scripts/benchmark_ui.py` 用真实测量替换 `not_available.comic_page_turn_ms` 占位，增加 5 千条中档档位（与现有 quick / 50k 分开记录），并在 N-02 / N-09 / N-10 落地后增加漫画翻页、搜索预览打开 / 切换、对比视图切换的指标与宽松预算；结果写入 `BENCHMARK.md`，quick 门禁继续通过。验收：脚本可重复、环境 / 次数写入 JSON、`tests/test_benchmark_ui.py` 覆盖新预算与缺项判定；不以合成数据外推真机结论。
- **N-19 大文件渐进拆分与可维护性工程（J3，P2）**：截至 2026-12-23 共 15 个 ≥1000 行文件：`ui/player_dialog.py`（2229）、`ui/reader_dialog.py`（1748）、`library/service.py`（1525）、`reader.py`（1482）、`ui/endfield_widgets.py`（1426）、`ui/settings_dialog.py`（1352）、`import_preview.py`（1289）、`mixed/service.py`（1289）、`tagging.py`（1253）、`ui/import_preview_dialog.py`（1159）、`maintenance.py`（1139）、`ui/library_view.py`（1091）、`ui/collections_dialog.py`（1077）、`games.py`（1066）、`ui/main_window_chrome.py`（1011）。约定「不单独大重构，功能触碰时先拆内聚模块、保行为测试；能抽成可复用组件就抽成独立模块（N-01 已把 `ui/image_viewer.py` 拆到 822 行并抽出 `ui/image_canvas.py`）」：优先候选 `ui/reader_dialog.py`（N-02 触碰时拆文本 / 漫画 / PDF 视图）、`ui/player_dialog.py`（播放选项 / 播放列表控制器）、`library/service.py`（查询构建 / 映射）、`ui/endfield_widgets.py`（按钮 / 遥测 / 空态）、`ui/settings_dialog.py`（分组面板）等。每次拆分只移动代码并保留公开接口与全部测试，提交信息说明范围；不引入新依赖、不在同一提交混入功能改动。2026-12-23 结构整理已完成首批三处「先拆后改」：`ui/main_window_chrome.py` 1011→731（拆出 `ui/detail_panel.py` 313）、`ui/collections_dialog.py` 1077→814（拆出 `ui/collection_item_picker_dialog.py` 297）、`ui/reader_dialog.py` 1748→706（拆出 `ui/reader_text_view.py` 501 / `ui/reader_comic_view.py` 519 / `ui/reader_pdf_view.py` 63 / `ui/reader_view_base.py` 197）；剩余 12 个 ≥1000 行文件继续按功能触碰时拆；N-02 又把 `ui/reader_comic_view.py` 拆出 `ui/reader_comic_webtoon_view.py`（959 / 300 行），未新增 ≥1000 行文件。

**可维护性要求（横切，v1.17.2 起生效）**

- **模块边界与大小**：新增逻辑优先放入职责单一的模块或纯函数，新增文件目标 ≤600 行；不新增 ≥1000 行的大文件。现有 >1000 行文件只允许按 N-19 在功能触碰时拆分；UI 不得新增 QSS / 字体 glyph 图标，继续走 `paint_kit` / `viewer_icons` 等共享组件。
- **分层与数据**：`ui/` 不直接写 SQL；业务规则留在服务层并带类型注解；v1.17.2 的数据库变更合并为一次 **schema v25** 迁移（阅读配置、阅读队列、智能合集字段、游戏完成状态等），迁移前自动快照、旧库可升级、损坏数据回退默认。
- **测试与门禁**：每个工作项必须带单元 / 离屏交互测试；新控件需要 `accessibleName`、tooltip、键盘等价路径、禁用态说明；每批出口复跑 Ruff、mypy、目标测试与受影响全量测试，并在收口时统一复跑全量 pytest、quick UI 预算、三语 × 双主题 × 100 / 125 / 150% 布局审计与截图。
- **清洁度**：不新增无说明的 `# noqa` / `type: ignore`；不留 TODO / FIXME / 注释掉的旧代码；新增或改动文案同步 zh_CN / en / ja 三语（维持 2,009+ 键完整）；每项落地同步 `CHANGELOG.md`、`ROADMAP.md` 与必要的 `DECISIONS.md` / `PROJECT_MAP.md`。

**实施顺序（全部在 v1.17.2 内合入，小步提交，不拆版本）**

0. **阶段 8（先于全部功能批次）**：RV-18 → RV-19 → RV-20 → RV-21 → RV-23 → RV-24 → RV-25 → RV-26 → RV-12 遗留（拍板 A：仅「全部馆藏」显示整库 Telemetry）；RV-22 不执行；4 处 endfield-ui 取舍已写入 `DESIGN_SYSTEM.md` §6（不改代码）。只改 UI / 测试 / 文档，不触碰 schema v25。
1. **批次 1A**：N-01 图片查看器已实现并随 1.17.1 发布（`image_viewer.py` / `image_canvas.py` / `viewer_icons.py` 与测试；已生成三语 × 双主题 × 1120×680 原生 150% 截图并完成几何断言）。
2. **批次 1B**：N-02 已完成（本地提交 `0e6e2b5`；`comic_layout.py` + `ui/reader_comic_webtoon.py` / `ui/reader_comic_webtoon_view.py`，全量 1238 passed / 4 skipped）→ N-03 → N-04（阅读配置与观看队列共用一次 schema v25 迁移；schema v25 迁移与测试、合成漫画夹具已落地，下一步为 N-03，等待维护者指令，不自动进入）。
3. **批次 1C**：N-05 → N-06（先扩 `LibraryFilterState`，再上智能合集与标签三态）→ N-07 → N-09 + N-08 验收。
4. **批次 2A–2D**：N-10 + N-11 → N-12 → N-13 + N-14 + N-15 → N-16 + N-17；每完成一项按「可维护性要求」自检。
5. **批次 3A–3B**：N-18 在相关功能落地后统一测量；N-19 在每项功能触碰对应大文件时同步做，收口时复跑全部门禁，再升版本号、写 CHANGELOG / release notes 并等待维护者授权提交 / 打包 / 发布。

**执行看板与收口清单（2026-12-23 审查后整理）**

- **当前进度**：N-01 已随 1.17.1 发布；**阶段 8 全部完成（8A–8D：RV-18–RV-21、RV-23–RV-26、RV-12 遗留及 8D 验证 / 文档同步均已本地提交，退出条件已满足）**；**1B 前置动作已完成（schema v25 一次性迁移 `reading_profiles_lists_game_progress` + 旧库升级 / 回滚 / 约束测试、`tests/comic_fixtures.py` 合成漫画夹具；`ui/reader_dialog.py` 已完成文本 / 漫画 / PDF 拆分）**；**N-02 漫画阅读模式已完成并本地提交 `0e6e2b5`**（RTL / 单页 / 双页 / 漫画双页 / Webtoon / 适应高度 / 宽度 / 原图；全量 1238 passed / 4 skipped）；v1.17.2 其余 17 项功能仍为待办（B5 仅待验收），下一步为 **N-03 阅读配置记忆**（等待维护者指令，不得自动进入），之后按序推进 N-04；不同时开多个会触碰 schema v25 的功能分支。
- **每批次固定节奏**：服务层 / 迁移测试先行 → UI 与三语 → 离屏交互测试与布局审计 → Ruff / mypy / 定向 + 受影响全量 pytest → 小步本地提交（未明确授权不 push / tag / release）。
- **1B 开工前的三个确定动作（阶段 8 的 8D 通过之后）**：① 一次性列出 schema v25 迁移表（`reader_profiles`、`reading_lists` / `reading_list_items`、智能合集字段或 `smart_collections`、`game_progress`）与回滚 / 旧库升级测试——**已完成**：`database.py` migration 25 `reading_profiles_lists_game_progress`、`backup.py` 元数据导出、`tests/test_database.py` 升级 / 回滚 / 约束测试与 `docs/SCHEMA_V25.md`；② 先按 N-19 拆 `ui/reader_dialog.py` 的文本 / 漫画 / PDF 视图边界，再改 N-02，避免把 1748 行文件继续做大——**已完成**（前序结构整理 `550924e`：`reader_dialog.py` 706 行，拆出 `reader_text_view.py` / `reader_comic_view.py` / `reader_pdf_view.py` / `reader_view_base.py`）；③ 先写合成漫画夹具（单页、双页、封面偏移、奇数尾页、宽图跨页、RTL、长条 Webtoon、损坏页）——**已完成**：`tests/comic_fixtures.py` + `tests/test_reader.py` 夹具校验。下一步直接进入 N-02（不得自动跨阶段）。**N-02 已完成（`0e6e2b5`）**，下一步为 N-03（等待维护者指令）。
- **依赖与并行**：1B / 1C 的服务层设计可并行评审，但 schema v25 必须合并为一次迁移落地；N-10 复用已抽出的 `ImageViewCanvas` / `viewer_icons`；N-13 依赖 N-10；N-18 必须等 N-02 / N-09 / N-10 实测后再补基准；N-19 横切各批次，不单独攒大重构。
- **风险与护栏**：`ui/reader_dialog.py`（1748 行）先拆后改；E1 / G1 / G4 等涉及导出或检测的功能保持只读、不写回源文件；N-12 不改动游戏文件；每项三语键集合与布局守卫同步；v1.17.2 收口前不升版本号、不写 release notes。
- **已确认**：1.17.1 已包含 N-01 并发布（annotated tag `v1.17.1`、GitHub Release）；`CHANGELOG.md`、`docs/releases/v1.17.1.md`、`PACKAGING.md` 与发布清单已同步。
- **Definition of Done**：功能 + 三语文案 + 单元 / 离屏测试 + schema / 迁移测试（若有）+ 布局审计 0 finding + 文档（ROADMAP / CHANGELOG / PROJECT_MAP / DECISIONS 按需）+ Ruff / mypy 通过 + 提交说明包含范围与验证结果。

**已确认决定（2026-12-22）**

- 图片查看器视觉：**A** — 保留 Endfield 风格（切角、纯色、无圆角阴影），只借 Windows 11 布局与交互。
- 图片查看器窗口：**A** — 保留原生系统标题栏，全屏按钮 / 关闭图标放在画布内。
- 图片查看器操作：**不改**滚轮缩放行为（仅 Ctrl+滚轮）；**不切换**（单击不切换适应 / 100%）；首尾**到两端停止**；双击**保持全屏切换**。
- F 包范围：**F1、F2、F3 全部在范围内**（F1 / F2 已有实现做验收，新增 F2 完成状态与 F3 大屏 / 全屏模式）。
- 版本：**全部纳入 v1.17.2**；同时把「代码易于维护」列为交付目标。

### 依赖图

```text
阶段 0（RV-1 / RV-2 修复 → 拆分提交）──→ 后续全部阶段
PF-6（先测基线）──→ PF-1 收尾 / PF-2 / PF-3 与各 UI 包的改前 / 改后对比
P1-1（移除目录语义）、P1-3（增量索引）独立；P1-2（大库异步查询）──→ C（紧凑列表）
P1-2 与 UI-2 的搜索范围同批验收；PF-3 随 P1-2
UI-1 ──→ UI-2 ──→ UI-3 ──→ F（命令面板 / 快捷键帮助）
UI-1 ──→ A（会话状态，需 settings v13）；E（拖放导入）独立，可并行
UI-2 ──→ D（回执 / 会话内撤销，需选中态操作条）
UI-2 ──→ B 完整面板（移除常驻进度条）；B 最小入口在阶段 3；PF-2 与 B 同批设计
G（阅读器）可独立并行：G1 ──→ G2 / G3（共用格式适配层）；G4 需 settings v13；PF-5 随 G4
RV-8 / RV-7 / RV-14 / RV-12（阶段 7A-1）──→ RV-9 / RV-10（7A-2）──→ RV-13（7A-3，已确认执行；RV-11 已取消）──→ RV-15 / RV-16 / RV-17（7A-4）
RV-7–RV-10 / RV-14 ──→ RV-17（文本适配 + 对比度守卫；固化后同时作为 P2-4 与后续 UI 改动的门禁）
P2-1 ──→ P2-2 ──→ P2-3 ──→ P2-4（阶段 7B 顺序）；P2-3 与 P2-4 无代码依赖，可并行实现、按序验收
阶段 8（RV-18–RV-21 → RV-23–RV-26；RV-22 随 RV-11 取消）──→ 1B（N-02）──→ v1.17.2 功能批次
RV-26（守卫补齐）──→ 后续 UI 工作项复用
```

### 复审发现（2026-12-23，UI 审阅 RV-18–RV-26）

2026-12-23 按 endfield-ui 固定规则与 refactoring-ui Workflow D 复核 `main @ d431619`（v1.17.1 发布后 5 个提交，工作树 clean）：离屏重拍 zh_CN 全量 38 屏、zh_CN 深色与 en 浅色 quick，运行时探针量取几何，token 对比度实算，并跑守卫套件（`test_ui_stage1_guards.py` / `test_ui_typography.py` / `test_ui_palette_cleanup.py` / `test_status_feedback.py` 25 passed；`tests/test_ui_layout_audit.py` 31 passed）。以下行号以 `d431619` 为准。维护者 2026-12-23 决定：不单独发补丁，阶段 8 并入 v1.17.2 并先于 1B；RV-11 取消决定维持（RV-22 不执行）；RV-12 遗留选 A（改实现：仅「全部馆藏」显示整库 Telemetry，排入 8C-5）；4 处 endfield-ui 取舍全部选 A（写入 DESIGN_SYSTEM §6「项目接受的例外」）。

已通过项：无 QSS（`setStyleSheet(` / `style_for(` / `QStyleSheetStyle` 0 命中）；无圆角 / 投影 / 渐变（品牌图标除外）；三色条仅 2 处（页首、详情标题下）；Saira 随包 + OFL；编号 / 计数 / 日期均为真实数据；动效 200 / 280 / 160 ms 与减少动态效果；无游戏素材；浅 / 深主题完整；token 对比度实算最低 light `danger/chip` 5.10 / `ink2/chip` 5.21、dark `ink2/chip` 5.44，均 ≥4.5。

- **RV-18（P0，布局 / 溢出；RV-9 未闭环）en / ja 详情面板仍溢出被裁**：`ui/main_window_chrome.py:746` 详情面板固定宽 332，`:778-788` `detail_scroll` 横向滚动关闭、`detail_page` 边距 `0,0,4,0`。探针实测（1280×800）：zh `page_w=286` = 视口 286（key 列 68）正常；**en `page_w=331` > 视口 286，溢出 45 px（key 列 93）**，`Library folder` 值宽 222、x=105、右缘 327，显示为 `C:\Users\33578...efault\hom`；ja `page_w=288`，溢出 2 px。RV-9 的「三语无截断」验收未闭环。修法：详情行容器与 value 标签允许收缩（`QSizePolicy.Ignored` / `setMinimumWidth(0)`，长路径中间省略或换行），key 列与 footer 按钮三语可用；验收：三语 × 1120×680 / 1280×800 × 100%–150% 下 `detail_page.width ≤ viewport.width`（写入 RV-26 守卫）。
- **RV-19（P1，布局 / 空态）整理记录对话框空态塌陷**：`ui/move_history_dialog.py:113-117` 无记录时隐藏列表，剩余 QLabel 被拉伸——空态探针（980×640）眉标高 130 px、标题 y=134 高 129 px、`还没有整理记录。` 占 263 px 高，整屏被拉开；继续阅读 / 继续观看 / 启动历史等同类对话框均已用 `dialog_scaffold.EmptyState`。修法：空态分支改用 `EmptyState`（或等价居中容器），`DialogHeader` 文本区顶部对齐；验收：空态与有记录态在 1120×680 / 150% 布局审计 0 finding 并有离屏测试。
- **RV-20（P1，排版 / 行高）合集 / 成员列表两行文本被压成单行**：`ui/collections_dialog.py:693-709`（`_collection_text`）与 `:388-389`（`_member_text`）用 `\n` 拼两行，`ui/endfield_style.py:173-174` 的 `CT_ItemViewItem` 行高按单行 `max(h+8, 30)` 计算；探针 `visualItemRect` 254×30，渲染为 `周末清单…` / `Clockwork Harbor…`，次行（条目数 / 评分、分类 / 路径）不可见。修法：`sizeFromContents` 按 `\n` 行数计算行高，或改用 `list_rows` 两级行 / 自绘 delegate；验收：三语 × 1120×680 / 150% 下两行完整可见并加测试。
- **RV-21（P1，布局 / 工具栏）选择操作条在默认窗口折行**：`ui/selection_bar.py:200-235`、`ui/main_window_chrome.py:563`。实测：en 1280×800 折成 3+1 行；zh 1280×800（含「标记已看完」）与 1120×680 折行且第二行只剩「取消选择」，条高翻倍多盖 1–2 行卡片。修法：「取消选择」固定在右侧同排，压缩计数最小宽 / 按钮内边距，或窄宽时把低频动作收进溢出菜单；验收：三语 × 1120×680 / 1280×800 无孤行（第二行只剩一个按钮），条高与遮挡范围有测试。
- **RV-22（P1，层级；不执行）同屏多枚 ink 主按钮**：`ui/collections_dialog.py:456, 532, 583`（新建合集 / 保存修改 / 添加条目…）与 `ui/settings_dialog.py:475, 540-541`（立即建立索引 / 保存来源设置）。与 2026-12-22 已取消的 RV-11 完全重叠；2026-12-23 维护者维持取消决定，**不排期、不修改**。
- **RV-23（P2，布局 / 裁切）元数据完整度超长行被硬裁**：`ui/dialog_base.py:172-173` 对列表设 `ElideNone` 且关闭横向滚动；`ui/metadata_health_dialog.py` 长路径 / 缺失项在滚动条处被直接裁掉（`…缺封面 / … / 缺…`），既无省略号也无横向滚动。修法：该列表启用 `ElideRight` 或允许两行换行；验收：长文本 × 三语离屏测试与截图。
- **RV-24（P2，完成度）维护对话框空闲进度条为空槽**：`ui/maintenance_dialog.py:237-243, 543-563` 指纹索引数据为「已建 14 / 共 14 / 待建 0」，空闲时进度条为 0% 空槽，像无意义分隔带；`metadata_batch` 的「尚未开始」同理。修法：空闲时隐藏进度条或按 `stored/total` 填充；仅在运行 / 有进度时显示。
- **RV-25（P2，完成度 / 文案）合集弹窗重复解释文字**：`ui/collections_dialog.py:409-431, 605-613` 独立弹窗有 4 段说明，其中 3 段重复「不移动、改名或删除磁盘文件」，与表单争夺注意力。修法：保留 1 段总说明 + 成员区 1 句提示，其余移入 tooltip / 帮助。
- **RV-26（P2，审计门禁）守卫盲区补齐**：RV-17 守卫（文本宽、`QTextLayout` 缺字、token 对比度）仍拦不住 RV-18（滚动页内容宽 > 视口）、RV-20（`\n` 列表项行高）、RV-19 / RV-21（空态与选择条几何）。补：① 滚动页内容宽 ≤ 视口（含详情页）；② 多行 `QListWidgetItem` 实际行高 ≥ 文本行数所需高度；③ 空态 / 选择条几何断言（无拉伸标签、无孤行）。验收：新增守卫先能复现 RV-18–RV-21 的缺陷、修复后转绿；`tests/test_ui_layout_audit.py` 纳入固定门禁。

**RV-12 遗留（2026-12-23 拍板 A：改实现）**：`ui/main_window_catalog.py:262, 290` 在 `stats.total > 0` 时任何页面都显示 `_telemetry_bar`，内容为整库 `catalog_stats()`（条目 / 可用 / 离线 / 缺失 / 大小）；`docs/DESIGN_SYSTEM.md:89` 写「不在各分类 / 合集页重复整库大数字」。空分类页中心写「这个分类还是空的」，页头却显示「媒体条目 014 / 可用 014 / 总容量 14.1 MB」。**2026-12-23 拍板 A**：改为仅在「全部馆藏」显示（`_apply_catalog_stats` 与 `_apply_chrome_visibility` 的显示条件加入当前分类判断），分类 / 合集 / 空分类 / 筛选页不再显示整库数字；验收：三语 × 双主题 × 100–150% 布局审计 0 finding，新增离屏测试断言非「全部馆藏」页 `_telemetry_bar.isVisible()` 为 False、切回「全部馆藏」后恢复；排入 8C-5。

**设计取舍（2026-12-23 拍板：全部接受为项目例外）**：① 非可点击容器切角——详情 `CornerPanel(cut=18)`（`main_window_chrome.py:744`）、`EmptyCanvas` cut 22（`endfield_widgets.py:1149`）、`RailNote` cut 9（`endfield_widgets.py:1212`）；与前置约束 / endfield 规则「切角只给可点击控件」不一致。② `dangerButton` 用于「移出所选」（`collections_dialog.py:585`）、「移出目录」（`roots_dialog.py:130`）、「移除标签」（`tag_picker_dialog.py:249`），与「红色只用于删除」有张力。③ 黄色面积——侧栏当前项整行填 `signal`（`endfield_widgets.py:485-487`）与设置 `themeChoiceButton` 选中块填 `signal`（`endfield_widgets.py:271-272`）；DESIGN_SYSTEM §6 已允许侧栏当前项与视图切换这类控件级状态，主题选项块是否同样接受待确认。④ 标签色点来自 `TAG_COLOR_CHOICES`（`tagging.py:38-47`，8 个 DLsite 风格色），属来源 / 用户数据，倾向接受。**2026-12-23 拍板 A**：4 处全部写入 `DESIGN_SYSTEM.md` §6「项目接受的例外」，不改代码。

### 已交付工作项规格

已完成阶段 0–7 的工作项规格与验收证据（P1 / P2、UI-1–UI-3、工作包 A–G、PF-1–PF-6、统一验证与门禁）已于 2026-12-23 移入 [ROADMAP_HISTORY.md](ROADMAP_HISTORY.md)。

- 唯一未勾选项仍为 UI-3 子项「设置页分组复审」（可独立延后，详见历史文档 UI-3）。

## 其他候选方向（非承诺）

- **真实大库与目标机器验收**：在目标机器上以真实数万条馆藏复测扫描、列表模型刷新 / 绘制、缩略图与全文索引；根据结果继续评估列表虚拟化、分页与增量渲染。
- **维护与整理工作流**：批量移动预览 / 进度 / 取消、馆藏体检的错误恢复与日志可见性（重复与相似图片的人工决策流程已纳入 v1.17.2 的 N-13）。
- **阅读与搜索细节**：更多阅读格式仅在有明确需求时评估（CBR / RAR、MOBI / AZW3 等）；字幕 / LRC 命中到时间轴定位；大文本搜索体验优化；PDF / DOCX 的全文索引与搜索。
- **分发与工程**：代码签名（v1.17.1 决定不签名，继续评估，见 [CODE_SIGNING.md](CODE_SIGNING.md)；未来可优先考察 SignPath Foundation 等 OSS 免费方案）、第二台干净机器验证（按维护者决定暂缓）、可选依赖审计与打包体积优化。

## 工程护栏（每个版本都适用）

- 每阶段只做可演示、可验收的完整功能；先更新设计 / 边界再动代码。
- 新迁移必须递增并配测试；不重写已发布迁移；迁移前自动快照。
- UI 改动必须通过布局审计、三语 / 浅深主题 / 最小窗口 / 150% 缩放检查，并重拍受影响截图。
- 文案与用字改动必须三语同步（键集合与占位符一致），并通过文本适配与对比度守卫；日语用字以术语对照表为准（P2-4）。
- 文档中的当前事实、截图数量、发布产物哈希与真实验证状态同步更新；不把内部交接文档与本地证据提交。
- 不触碰真实媒体、真实安装目录与既有已发布资产；发布动作需明确授权。

## 明确不做

实时文件监控、自动整理、媒体服务器、云同步、账号 / 遥测、DRM 绕过、自动下载安装更新、插件系统、通用自定义字段、macOS / Linux 支持。
