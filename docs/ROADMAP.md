# 路线图与当前状态

## 当前状态（2026-12-23）

- 版本：**1.17.1**（2026-12-23 正式发布，未签名；GitHub Latest）；安装器、便携包与校验文件见 [v1.17.1 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.1)。上一正式版为 **1.17.0**（2026-12-21），其 tag / Release / 资产保留不变。
- 基线：数据库 schema **v25**、设置 schema **v13**、三语各 **2,028 keys**；186 个源文件（`ui/` 103 个；2026-12-23 结构整理 +6，8B-1 新增 `ui/flow_layout.py`，N-02 新增 `comic_layout.py` / `ui/reader_comic_webtoon.py` / `ui/reader_comic_webtoon_view.py`，阶段 9B-5 N-19 拆出 `ui/reader_comic_options.py`）、125 个测试文件（N-02 基线时为 121 个，阶段 9B 新增 `test_reader_comic_stage9.py` 与 `test_reader_comic_chrome_stage9.py`，阶段 9C 新增 `test_image_canvas_stage9.py` 与 `test_media_border_stage9.py`；另含共享 `tests/comic_fixtures.py`）；阶段 7 基线（`0b92a03`）全量 **1155 passed / 4 skipped**、分支覆盖率 **85.19%**；1.17.1 早期候选（`5732ee6`）全量 **1155 passed / 4 skipped**（453.65s），分支覆盖率 **85.16%**；**2026-12-23 发布基线**全量 **1167 passed / 4 skipped**（`-W error`，341.51s），分支覆盖率 **85.26%**（175 files、41,744 statements / 36,783 covered、10,624 branches / 7,868 covered；13 个关键服务相对 `docs/coverage_baseline.json` 均无回退，backup +0.44）；本地 Ruff / mypy 175 files / `check_release.py` 1.17.1 / quick UI `budgets_ok=true` 通过；真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟合计 1,566 项 0 finding；**N-02 基线 1238 passed / 4 skipped**（`-W error`，437.22s，本地提交 `0e6e2b5`，日志 `.local/v1.17.2/n02/full_pytest_final.log`；Ruff 347 files、mypy 185 source files、`check_release.py` 1.17.1）；**9B 收口最新基线 1336 passed / 4 skipped**（`-W error`，496.53s，代码 `6984a1d`，日志 `.local/v1.17.2/stage9/full_pytest_9b_werror.log`；Ruff 350 files、mypy 186 source files、`check_release.py` 1.17.1、quick UI `budgets_ok=true`）。**发布时 CI 的 mypy 曾失败（本地 Anaconda PySide6 缺 `py.typed` 漏检）；发布后已在 main 修复，最新 CI run `51256558397` attempt 2 全绿。**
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
- 2026-12-23 UI 审阅（第三轮，N-02 完成后，endfield-ui + refactoring-ui Workflow D）：复核 `main @ 17d61c9`（N-02 本地提交 `0e6e2b5` + 文档提交 `17d61c9`，未 push），复跑全量 pytest **1238 passed / 4 skipped**（502.95s，本次审阅未加 `-W error`；4 个 skip 为 3 个 Windows 符号链接权限 + 1 个 POSIX FIFO，与 N-02 `-W error` 基线数量一致）、Ruff check / format（347 files）、`.local/v1.17.1/ci-venv` mypy（185 source files）、`check_release.py` 1.17.1、quick UI 预算（`budgets_ok=true`）均通过。离屏审计（`QT_QPA_PLATFORM=offscreen`、DPR=1、临时 home / 合成 CBZ）+ 运行时几何探针 + 像素采样新增复审待办 **RV-27 至 RV-37**（1 个 P0、6 个 P1、2 个 P2、1 项门禁守卫补齐、1 项文档事实防漂移门禁），归为**阶段 9（9A–9D）**，纳入 **v1.17.2**（延续不单独发补丁），不改 schema v25 结构、不加功能包。**2026-12-23 维护者随后拍板确认：采用方案 A（阶段 9 整体先于 N-03），并拍板 RV-31（Webtoon 下方向 / 页型菜单禁用 + 三语原因 tooltip、勾选值保留为分页偏好）与 RV-32（标准模式提示按控制行实际剩余宽度动态完整显示 / 省略 + 完整 tooltip / 过窄隐藏，替代 `< 960 px` 硬阈值）两项口径**；目标规则已同步至 `DECISIONS.md` §5 与 `DESIGN_SYSTEM.md` §7（标注阶段 9B-5 / 9B-6 待代码落地）。**拍板锁定的是顺序与口径，各工作项开工仍须维护者下达指令，完成一项后停下，不自动连跑、不自动进入 N-03**。9A 文档登记已完成，并顺带修正无争议的当前事实数字漂移（`CONTRIBUTING.md` schema v24 → v25、2,009 → 2,027 keys 并补 main 1238 基线；`DESIGN_SYSTEM.md` §5 2,009 → 2,027 keys；`docs/README.md` 同步清单补 `CONTRIBUTING` 与 `ROADMAP「当前状态」`；ROADMAP 中“其余工作项尚未开始”过时句）；产品代码未改。
- 2026-12-24 阶段 9B（阅读器 P0 与核心 P1：RV-27～RV-32）全部完成并收口验证（各项先写失败测试，经 `d5c5af8` → `11147a9` → `dd5a0bd` → `6fa68a0` → `d2df9c8`（9B-5 前置 N-19 纯移动拆出 `ui/reader_comic_options.py`）→ `830db37` → `6984a1d` 小步本地提交，未 push）：Webtoon 按目标矩形缩放绘制、静置态解码零抖动、显示尺寸缓存 + 128 MiB / 8 页双预算与 resize 尺寸变化重出图、非沉浸底部单行控制与进出沉浸锚点保持、Webtoon 方向 / 页型菜单禁用 + 三语原因 tooltip（新 key 使三语至 **2,028**）、底部提示按剩余宽度 `full` / `elide`（`ElideRight`）/ `hide` 动态切换（960×640 en Webtoon 消除 `label-clipped`）。收口验证：全量 `pytest -q -W error -p no:cacheprovider` **1336 passed / 4 skipped**（496.53s，较 N-02 净增 98 项，日志 `.local/v1.17.2/stage9/full_pytest_9b_werror.log`）、全仓 Ruff check / format（350 files）、`.local` ci-venv mypy（186 source files）、`check_release.py`（1.17.1）、quick UI 预算（`budgets_ok=true`）全部通过；4 张离屏证据截图与采样 JSON（`.local/v1.17.2/stage9/shots/`）目视核对通过且 `audit_layout` 0 finding。版本号保持 `1.17.1`、schema v25 / 设置 v13 不变；按维护者「每推进完一个阶段停下来」指令**已停在 9B 完成边界**，下一子阶段为 **9C（9C-1 · RV-33 → 9C-2 · RV-34 → 9C-3 · RV-35 → 9C-4 · RV-36 → 9C-5 · RV-37）**，开工须维护者明确指令，不自动进入 9C 或 N-03。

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

- 本节是唯一排期依据：整合原「下一阶段待办」「UI / 信息架构优化计划」「持续体验与阅读器工程计划」「性能工程补充」、交接文档的整体审阅建议、2026-12-21 复审发现（RV-1 至 RV-6）、**2026-12-22 UI 审计（RV-7 至 RV-17）**、**2026-12-23 第二轮 UI 审阅（RV-18 至 RV-26，阶段 8）**与 **2026-12-23 第三轮 UI 审阅（RV-27 至 RV-37，阶段 9）**。截至 2026-12-22，阶段 0–7 均已本地提交（阶段 7 为 `0b92a03`）；阶段 7 的实现与验证已完成，下一版本号确定为 **1.17.1**；维护者已确认取消 RV-11、保留 RV-13、v1.17.1 不签名，第二台干净机器验证暂缓。
- 编号沿用既有约定：`P1-n` / `P2-n`（确认的待办）、`UI-n`（UI / 信息架构工作包）、工作包 `A–G`、`PF-n`（性能包）；复审 / 审计发现用 `RV-n`（RV-1–RV-6 为 2026-12-21 复审；RV-7–RV-17 为 2026-12-22 UI 审计，已本地提交 `0b92a03`；RV-18–RV-26 为 2026-12-23 第二轮审阅，阶段 8 已修完；RV-27–RV-37 为 2026-12-23 第三轮审阅，阶段 9 待办）。完成一项勾选或更新状态，并补充测试、基准或人工验收证据。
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

**阶段 9（2026-12-23 第三轮审阅新增；纳入 v1.17.2；2026-12-23 维护者已拍板方案 A：阶段 9 整体先于 N-03）**

| 编号 | 工作项 | 级别 | 状态 | 前置 | 阶段 | 来源 |
|---|---|---|---|---|---|---|
| RV-27 | Webtoon 未按目标矩形绘制（按原图像素 1:1 画出，高分辨率页只见左上裁切） | P0 | 已完成（2026-12-24） | — | 9B-1 | 2026-12-23 第三轮 UI 审阅 |
| RV-28 | Webtoon 预取窗口大于缓存上限引发静止态无限逐出 / 重解码抖动 | P1 | 已完成（2026-12-24） | RV-27（同一管线串行） | 9B-2 | 同上 |
| RV-29 | Webtoon 缓存未缩放原图且无字节预算（8 页 2000×3000 约 183.1 MiB） | P1 | 已完成（2026-12-24） | RV-27、RV-28 | 9B-3 | 同上 |
| RV-30 | 非沉浸漫画控制条位于画布上方，进出沉浸控制条上下跳变 | P1 | 已完成（2026-12-24） | — | 9B-4 | 同上 |
| RV-31 | Webtoon 下选项菜单方向 / 页型仍勾选可改、写入设置但不作用于当前画面 | P1 | 已完成（2026-12-24） | 口径已拍板（2026-12-23：禁用 + 原因 tooltip，目标规则已入 DECISIONS / DESIGN_SYSTEM） | 9B-5 | 同上 |
| RV-32 | en Webtoon 提示在 960×640 临界点被裁（`label-clipped`） | P1 | 已完成（2026-12-24） | 口径已拍板（2026-12-23：动态剩余宽度显示 / 省略 / 隐藏，目标规则已入 DESIGN_SYSTEM） | 9B-6 | 同上 |
| RV-33 | 看图器 640×420 最小窗口画布最小高溢出 18 px、底边像素被裁 | P1 | 已完成（2026-12-24） | —（须先于 2A · N-10） | 9C-1 | 同上 |
| RV-34 | 白底漫画页 / 白图在浅色纸面融边（目标绘制矩形缺 1 px `rule` 描边） | P2 | 已完成（2026-12-24） | 阶段 9 排在 N-03 前，故先于 2A · N-10 的画布复用（已拍板方案 A） | 9C-2 | 同上 |
| RV-35 | 空态「已配置的目录」长路径末行孤字折行 | P2 | 待办 | — | 9C-3 | 同上 |
| RV-36 | 阅读器 / 看图器等布局审计覆盖与 Webtoon 像素 / 缓存门禁盲区补齐 | 门禁 | 待办 | RV-27–RV-34 的回归用例先行落地 | 9C-4 | 同上 |
| RV-37 | 文档「当前事实」同步的自动校验与防漂移门禁 | 门禁 | 待办 | —（纯数字漂移已随 9A 修正） | 9C-5 | 同上 |

### 阶段与批次

阶段 0–7 的交付、验证与退出记录（含当时的全量测试数字与提交哈希）已于 2026-12-23 移入 [ROADMAP_HISTORY.md](ROADMAP_HISTORY.md)；本节保留阶段 8（已完成）与阶段 9（待办）。

**阶段 8 · 审阅修复（2026-12-23 新增；并入 v1.17.2，先于 1B）**

维护者 2026-12-23 决定：**不单独发 1.17.2 补丁**；阶段 8 的审阅修复与原 v1.17.2 的 18 项功能同属 **v1.17.2**，阶段 8 排在 1B / N-02 之前；RV-11 取消决定维持（RV-22 不执行）；**RV-12 遗留选 A**（改实现：仅「全部馆藏」显示整库 Telemetry，排入 8C-5）；**与 endfield-ui 的 4 处取舍全部选 A**（接受为项目例外并写入 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6）。本阶段只改 UI 与测试，不改 schema、不加功能。

- **8A · 文档登记（2026-12-23 已完成）**：在 ROADMAP 登记 RV-18–RV-26 与阶段 8，更新 HANDOFF、DECISIONS 与 DESIGN_SYSTEM；两项拍板已落文档——RV-12 遗留选 A（改实现，见 8C-5）与 endfield-ui 4 处取舍选 A（写入 `DESIGN_SYSTEM.md` §6「项目接受的例外」）。
- **8B · P0 与 P1（按序，每项先写失败测试）**：RV-18（2026-12-23 已修并本地提交 `00f486b`）→ RV-19（2026-12-23 已修并本地提交 `4a68195`）→ RV-20（2026-12-23 已修并本地提交 `2b53fd1`）→ RV-21（2026-12-23 已修并本地提交 `ab1f7b0`）；按维护者要求完成 8B-4 后暂停，不自动进入 8C-1 · RV-23。
- **8C · P2、守卫与 RV-12 遗留（按序）**：RV-23（2026-12-23 已修并本地提交 `41a5c89`）→ RV-24（2026-12-23 已修并本地提交 `a437833`）→ RV-25（2026-12-23 已修并本地提交 `583b559`）→ RV-26（2026-12-23 已修并本地提交 `8ea742d`；按维护者要求完成 8C-4 后暂停，不自动进入 8C-5 · RV-12 遗留）→ RV-12 遗留（2026-12-23 已修并本地提交 `d76ebf1`）。
- **8D · 验证（2026-12-23 已完成）**：真实 Windows 三语 × 双主题 × 100 / 125 / 150% 布局冒烟 1,566 项 0 finding；全量 pytest **1209 passed / 4 skipped**（`-W error`，431.91s）；UI 门禁定向 **77 passed**；Ruff check / format（342 files）；mypy 用 `.local/v1.17.1/ci-venv`（182 source files）；quick UI 预算 `budgets_ok=true`；系统原生 150% 重拍受影响主界面截图并更新 `docs/screenshots/default-light.png` / `dark.png`；同步 CHANGELOG / ROADMAP / PROJECT_MAP / DESIGN_SYSTEM / HANDOFF。证据在 `.local/stage8/8d/` 与 `.local/ui_bench/benchmark_ui_quick_stage8.json`。
- 退出：RV-18–RV-21、RV-23–RV-26 修复并有回归守卫（RV-26 的守卫能复现 RV-18–RV-21 的问题并转绿）；RV-22 标注与 RV-11 同决定；RV-12 遗留按拍板 A 修复并测试；4 处取舍已写入 `DESIGN_SYSTEM.md` §6。**阶段 8 退出条件已满足（2026-12-23）。**

**阶段 9 · N-02 与看图器审阅收口修复（2026-12-23 第三轮审阅登记；纳入 v1.17.2；9A、9B 已完成，9C–9D 待办）**

依据既有「不单独发补丁、审阅修复并入 v1.17.2」口径，RV-27–RV-37 全部纳入 **v1.17.2** 单一版本；只改 UI、缓存 / 绘制逻辑、测试守卫与文档，**不改 schema v25 表结构、不改设置 schema 13 字段、不新增 N 系功能包、不引入新依赖、不写 QSS**。维护者本轮授权将发现加入待办并完成综合工程规划（9A 登记已完成），**并于 2026-12-23 进一步拍板采用推荐方案 A：阶段 9 整体（9B → 9C → 9D）排在 N-03 之前**，同时拍板 RV-31 与 RV-32 两项推荐口径（见下，目标规则已先写入 `DECISIONS.md` §5 与 `DESIGN_SYSTEM.md` §7，已随 9B-5 / 9B-6 落地并去除「待落地」注记）。**顺序与口径已锁定；各工作项的开工仍须维护者下达指令，完成任一项后按项目既有节奏验证、本地提交、同步文档后停下，不自动进入下一项或 N-03**。

- **9A · 文档登记与当前事实同步（2026-12-23 已完成）**：在 ROADMAP 登记 RV-27–RV-37、阶段 9 批次与依赖边界，同步 `DECISIONS.md` §9（注明非执行授权）、本地 `HANDOFF.md`（忽略文件，不提交）与 `CHANGELOG.md` 未发布小节；顺手修正 `CONTRIBUTING.md`（schema v25 / 2,027 keys）、`DESIGN_SYSTEM.md` §5（2,027 keys）与 `docs/README.md` 单一事实同步清单，不改历史归档数字；同时把 N-03 / N-04 / N-05 / N-12 规格段残留的「建议新增表 / 列并迁移到 v25」过时表述对齐已落地的 schema v25（撤销 N-05 与一次性迁移冲突的 `smart_collections` 新表备选、标出 N-04 会话内撤销与 `DESIGN_SYSTEM.md` §7.5 撤销白名单的前置约定）。详细规格见下方「复审发现（2026-12-23 第三轮，UI 审阅 RV-27–RV-37）」。
- **9B · 阅读器 P0 与核心 P1（2026-12-24 全部完成并收口验证，各项先写失败测试后本地小步提交）**：
  - 9B-1 · **RV-27（P0）**：Webtoon 按目标矩形绘制（`QRectF` 目标区域），四象限异色页像素断言先红后绿；本项落地时上屏优先使用与目标尺寸匹配的解码结果。**（2026-12-24 已完成，9B-1 本地提交）**：`ComicWebtoonCanvas` 新增 `target_rect(index)`，`paintEvent` 改为按 `QRectF` 目标矩形绘制并开 `SmoothPixmapTransform`；`_handle_webtoon_decode_finished` 上屏改取缩放解码结果 `scaled`。新增 `tests/test_reader_comic_stage9.py` 四象限单元 6 组合 + 阅读器 `fit="height"` / `"width"` 像素断言（先红 8 败后绿），连同 `test_reader_dialog.py`（45 项）合计 53 项通过。
  - 9B-2 · **RV-28（P1）**：解耦预取集合与缓存保护集合，消除静置态无限逐出 / 重解码抖动；断言静置 500 ms 真实解码回调增量为 0。**（2026-12-24 已完成，9B-2 本地提交）**：`visible_indices` 改为像素闭区间（`padding=0` 不含恰好在视口下边界起算的下一页）；`ComicWebtoonView` 新增 `MAX_PREFETCH_PAGES = 8` 与 `prefetch_page_indices()`（严格可见页全保留优先，其余 ±1 屏邻居按距锚点距离补齐至上限），`request_visible()` 与 `_refresh_webtoon_visible()` 统一走该候选集；`_evict_webtoon_cache` 保护集改为 `visible_page_indices(0) | {anchor}`（受保护页超限只摘缓存字典不撤画布图），**删除末尾 `_refresh_webtoon_visible()`**。测试（20 页 320×120 小页、`fit="original"`、1000×700，标准/沉浸 × 默认/深色四组合）在实现前静置 500 ms 实测回调 +219～+266 / worker 解码 +219～+266，实现后静置与连续滚动后静置增量均为 0。
  - 9B-3 · **RV-29（P1）**：Webtoon 缓存改存显示所需尺寸并引入 `sizeInBytes()` 字节预算（参照 `image_viewer.py` 的 `CACHE_BYTE_LIMIT` 模式），覆盖 `fit="original"` 大图；与 RV-27 / RV-28 串行，避免缓存语义反复返工。**（2026-12-24 已完成，9B-3 本地提交）**：新增 `WEBTOON_CACHE_BYTE_LIMIT = 128 * 1024 * 1024`（128 MiB，与页数上限 `WEBTOON_CACHE_LIMIT = 8` 双重约束，`reader_view_base.py` 同步类型声明）；`_evict_webtoon_cache` 统一按页数 + `sizeInBytes()` 字节双预算逐出非保护 LRU 项，超预算保护页只从缓存字典移出但保留画布已加载图（不触发重解码），单页超字节预算只驻画布短期持有、不进缓存；离屏非保护画布散图同步清理。另修复 `_configure_webtoon_layout` 在槽位目标尺寸 `sizes` 变化（resize / 滚动条出现致视口宽度收敛）时旧尺寸位图与在途任务不清除导致旧图不重出图的问题（现按 `previous_sizes != sizes` 取消在途解码、清缓存与画布已加载图后按新目标重取）。测试覆盖 2000×3000 与 4K `fit="original"` 多页字节恒有界且把页数压到 8 以下、缓存图尺寸与目标尺寸误差 ≤2px、resize 与切 `fit` 后新尺寸重出图且静置 0 额外解码、10 MiB 小额 LRU 与超预算单页不进缓存不空转，61 项测试全过。
  - 9B-4 · **RV-30（P1）**：非沉浸漫画 `_comic_controls` 移到 `_stack` 之后形成底部单行控制，进出沉浸不上下跳变（恢复既有「底部控制行」规则，无需改 DECISIONS）。**（2026-12-24 已完成，9B-4 本地提交）**：① 非沉浸分支幂等按 `[_stack(stretch=1), _stack_spacer(4px), _comic_controls]` 顺序重排 `_root_layout`（同时规范化初始构建在 `_stack` 上方加控制条的旧顺序，进出沉浸共用同一恢复锚点，纵向开销仍为 92 px 不影响 `height/窗口高 ≥ 0.85`）；② 测试额外抓到并修复两个进出沉浸丢锚点缺陷——`_after_comic_layout_changed` 守卫把正常态条件写反（`_message_kind is None` 提前 return 导致 singleShot 后布局刷新与 `_rescale_page` / Webtoon 重配从不在正常页执行，现改为 `_message_kind is not None`），以及 `_configure_webtoon_layout` 的 `preserve_ratio` 原先只按全程 `scroll_ratio` 恢复、视口变高导致 `maximum` 收缩时滚动值被钳到末尾页上一页（现改为保持「锚点页 index + 页内偏移比例」恢复 `bar.value`）。测试（新建 `tests/test_reader_comic_chrome_stage9.py` 25 项，使 `test_reader_comic_stage9.py` 保持在 518 行不膨胀超 600）：4 档尺寸（880×620 / 960×640 / 1100×800 / 1120×680）× 三语 × 分页/Webtoon 共 24 组矩阵 + 绕过按钮直接调 `_apply_comic_layout_mode` 的程序化路径——实现前 25 项全红（`indexOf(controls)=3 < indexOf(stack)=5`）；仅做底部停靠后分页 12/12 通过但 Webtoon 12/12 实测锚点由 2 漂到 1，修完两处锚点根因后全绿。进出沉浸沉浸态与非沉浸控制行 `y` 相等（±1 px）、往返标准模式 `y` 精确相等，`controls.y() >= stack.geometry().bottom()` 且底边不超窗口；分页 `page_index` 与 Webtoon 锚点、`scroll_ratio`（±0.02）不丢。矩阵 `audit_layout` 暂只对 `_comic_hint_label` 的 `label-clipped` 做窄过滤豁免（该 960×640 en Webtoon 裁切属 9B-6 / RV-32 修复对象，其余任何 finding 均失败；无过滤全矩阵 `audit_layout == []` 断言随 9B-6 补齐——已于 9B-6 移除该窄过滤并实测 24 组全矩阵无过滤 `audit_layout == []` 通过）。既有两项 880×620 最小控制行测试未改原样通过，连同 6 个阅读器相关测试文件共 **124 项通过**，Ruff 与 CI venv mypy 通过。
  - 9B-5 · **RV-31（P1，口径已拍板）**：修复 Webtoon 下方向 / 页型菜单「勾选态与画面不符、可点但不生效」。**拍板口径（2026-12-23）**：Webtoon 激活时禁用方向与页型 `QAction` 并附三语禁用原因 tooltip（如「连续纵向滚动固定单列，方向与页型在切回分页后生效」），其勾选值保留为对应的分页偏好不被误写，切回分页后按该偏好生效；`fit` 与 Webtoon 开关在 Webtoon 下保持可用。目标规则已写入 `DECISIONS.md` §5 第 49 条与 `DESIGN_SYSTEM.md` §7。**（2026-12-24 已完成，9B-5 本地提交）**：先按 N-19 纯移动拆出 `src/media_library/ui/reader_comic_options.py`（单独重构提交 `d2df9c8`，无行为变化；`reader_comic_view.py` 由 970 行降到 906 行，`_build_comic_options_menu` 保留同名薄委托），再落地 RV-31：菜单构建时若 `owner._comic_webtoon` 为真，对方向组与页型组全部 `QAction` 执行 `setEnabled(False)` 并按 `EndfieldMenu.add_command` 同款模式设置 `toolTip` / `statusTip` 为 `reader.comic.webtoon_fixed_tooltip` 三语原因文案（`EndfieldMenu` 原生 `setToolTipsVisible(True)`，自绘 `CT_MenuItem` 仅按 `text` 量宽定 34 px 行高，tooltip 不撑宽菜单），`checked` 仍取自 `_comic_direction` / `_comic_layout` 分页偏好，`data()` 元组与 Webtoon 勾选契约完全不变；`fit` 三项与 Webtoon 开关保持可用。新增三语 locale key `reader.comic.webtoon_fixed_tooltip`（zh `连续纵向滚动固定单列显示，阅读方向与页面布局在切回分页后生效` / en `Fixed to a single column during continuous scroll. Reading direction and page layout apply after switching back to paged mode` / ja `連続スクロール中は 1 列に固定されます。読む向きとページ配置は標準に戻ると反映されます`，无 `·`、无占位符），三语键数 2,027 → **2,028**，日语片假名占比实测 **14.31%**（≤20% 守卫）。先写失败测试 4 项（三语参数化 + 直接开关与重开恢复），实现前全红（3 项缺 locale 文案、1 项 `isEnabled() is False` 失败），实现后方向 / 页型禁用与勾选保持、触发不改内存与落盘偏好、`fit="width"` 在 Webtoon 内正常生效且两组仍禁用、切回分页后恢复可用并应用 `rtl` / `double`（`manga_double`）偏好到跨页与画面全部断言通过；连同 `test_reader_dialog.py`、`test_reader_comic_stage9.py`、`test_i18n.py` 共 **100 项通过**（`-W error`），Ruff 与 CI venv mypy 通过。`DECISIONS.md` §5 第 49 条与 `DESIGN_SYSTEM.md` §7 的 RV-31 待落地注记已去除，`CONTRIBUTING.md` / `DESIGN_SYSTEM.md` §5 / `ARCHITECTURE.md` / `PROJECT_MAP.md` 当前事实已同步至 2,028 keys、186 源文件（`ui/` 103）、123 测试文件。
  - 9B-6 · **RV-32（P1，口径已拍板）**：修复 en Webtoon 提示在 960×640 临界点的裁切。**拍板口径（2026-12-23）**：按控制行同行可见控件剩余宽度与 `sizeHint()` / 字体度量动态决定完整显示、右侧省略（`ElideRight`）+ 完整 tooltip / `accessibleDescription`、或过窄（省略后不可读）时隐藏，替代硬编码 `< 960` 阈值。目标规则已写入 `DESIGN_SYSTEM.md` §7；实现时先写 880 / 959 / 960 / 1024 四档失败测试（覆盖三语 × 分页/Webtoon × 双主题），代码验证通过后去除约定文档与本地 `HANDOFF.md` 中的待落地注记并同步本 ROADMAP 状态。**（2026-12-24 已完成，9B-6 本地提交）**：① 先在离屏探针实测 Qt 布局坑——若保留原 `comic_bar` 第 4 槽位的 `addStretch(1)`（stretch 1 弹簧），`Ignored` 策略提示会被压到 **0 px** 宽（自身 `sizeHint` 随已省略空串归零），因此把第 4 槽位改为零宽 `QSpacerItem(Fixed, Minimum)`（stretch 0、保留 8 个 item 原索引不变），底部提示改 `ElidedLabel(mode=Qt.TextElideMode.ElideRight)`（`setMinimumWidth(0)`、`Expanding` 水平策略、`addWidget(hint, 1)` 作唯一 stretch>0 项独占全部弹性剩余宽，`text()` 仍返回完整原文，`QLabel.text(hint)` 为实际绘制的省略/完整串）；② 纯策略函数 `comic_hint_display_mode(available_width, full_text_width)` 放入既有 `ui/reader_comic_options.py`（**不新增源模块**，源文件保持 186），返回 `"full" | "elide" | "hide"`：剩余宽 ≥ 未省略完整原文宽（`text_width`）为 `full`，否则达到 `max(120 px, 原文宽 / 3)` 为 `elide`，再窄为 `hide`；`_update_comic_hint_visibility` 按非提示可见兄弟控件的 `max(minimumWidth, sizeHint().width())` + 固定间距预算算剩余宽（与提示当前是否可见、当前已省略 `sizeHint` 完全无关，天然无反馈震荡），`full` 与 `elide` 均设完整 `toolTip` 与 `accessibleDescription` 并立即 `bar.activate()` 同步完成省略绘制；沉浸态与消息态仍强制隐藏；`_update_comic_hint` 设完文本即调用显隐刷新；③ 红测共 **54 failed / 28 passed**：新增 53 项（纯策略阈值 1、880/959/960/1024 × 三语 × default/dark × 分页/Webtoon 48 组无过滤矩阵、en 960×640 / ja 880×620 Webtoon 省略与完整 tooltip/`accessibleDescription`、6 轮采样显隐与绘制文本零震荡及拉宽恢复完整、调宽兄弟 `minimumWidth` 模拟过窄隐藏再恢复与进出沉浸显隐）全红，同时移除 9B-4 的 `_non_hint_findings` 窄过滤使原 24 组矩阵改跑无过滤 `audit_layout == []`，960×640 en Webtoon 按原缺陷 `[label-clipped] text needs 291px > width 268` 红出；④ 实现后 RV-32 全部转绿，`en` Webtoon 在 880/959/960（剩余宽 180/259/260 px < 原文 291 px 且 ≥120 px）走 `ElideRight` 省略，`1024` 起（剩余宽 324 px）恢复完整显示；连同 `test_reader_comic_stage9.py`、`test_reader_dialog.py`、`test_i18n.py` 及 3 个相邻阅读器测试文件共 **191 项通过**（`-W error`），CI venv mypy **186 source files** 通过，未新增 locale key（三语仍 **2,028**）；`test_reader_comic_chrome_stage9.py` **560 行**、`reader_comic_view.py` 906 → **946 行**（均低于红线），`DESIGN_SYSTEM.md` 与本地 `HANDOFF.md` 的 RV-32 待落地注记已去除。
  - **9B 收口验证（2026-12-24，已完成）**：在 `6984a1d` 代码上独立干净跑全量 `pytest -q -W error -p no:cacheprovider` **1336 passed / 4 skipped**（496.53s，退出码 0；较 N-02 的 1238 净增 98 项，4 skipped 为 3 个 Windows 符号链接权限 + 1 个 POSIX FIFO，日志 `.local/v1.17.2/stage9/full_pytest_9b_werror.log`）；全仓 `ruff check .` / `ruff format --check .`（**350 files**）、`.local/v1.17.1/ci-venv` mypy（**186 source files**）、`scripts/check_release.py`（1.17.1）、`scripts/benchmark_ui.py --quick --check-budgets`（`budgets_ok=true`）全部通过。4 张离屏证据截图（`fit="height"` Webtoon 四象限完整等比铺满、深色非沉浸控制行停靠画布下方且 `audit_layout` 0 finding、960×640 en Webtoon 提示右侧省略且完整 tooltip / `accessibleDescription` 可达且 0 finding、日文深色 Webtoon 菜单方向 / 页型禁用并附原因 tooltip 且勾选保留 `rtl` / `manga_double`）与 `9b_evidence_summary.json` 存于 `.local/v1.17.2/stage9/shots/`，已人工目视核对。按维护者「每推进完一个阶段停下来」约定在 9B 完成边界停下，下一项为 **9C-1 · RV-33**（待维护者指令开工）。
- **9C · 看图器、视觉细节、守卫与文档门禁（已拍板在 N-03 前完成，按序执行）**：9C-1 · RV-33（看图器 640×420 最小尺寸与画布最小高协调，**硬前置：先于 2A · N-10**）→ 9C-2 · RV-34（分页漫画、Webtoon 目标矩形、`ImageViewCanvas` 三处画完图后补 1 px `rule` token 描边；Webtoon 画在 `target` 实际目标矩形而非全宽 `page_rect` 槽位；三处 `ImageViewCanvas` 部分同在 9C 完成，**按已拍板方案 A 先于 N-10**）→ 9C-3 · RV-35（空态长路径改用 `ElidedLabel` 中间省略 + 完整 tooltip / `accessibleDescription`；多目录目录多时按行 / 限高处理，避免长路径断词与末行孤字）→ 9C-4 · RV-36（门禁守卫补齐，整合而非重复 RV-27–RV-34 已落地的回归测试，把覆盖固化到 `tests/ui_layout_audit.py` / `scripts/ui_layout_smoke.py` / `scripts/ui_audit_shots.py` 固定清单）→ 9C-5 · RV-37（在 `scripts/check_release.py` 或由其调用的独立纯函数接入「当前事实」schema / 翻译键自动核对与单测，明确历史小节豁免）。
  - 9C-1 · **RV-33（P1）**（2026-12-24 已完成，本地提交）：`ImageViewCanvas` 固有最小尺寸由 `560×380` 下调为 `160×120`（`ImageViewerDialog` 窗口最小尺寸保持 `640×420` 不变），分离组件最小尺寸与宿主窗口最小尺寸，同时为 N-10 并排 2–4 格小视口解除最小宽 / 高约束；核对 `_fit_zoom`（扣 `2×FIT_PADDING=24`）与 `paintEvent` 居中、`resizeEvent` fit 重算后无需改动。新增 `tests/test_image_canvas_stage9.py` 31 项（组件最小尺寸 1 + 4 档尺寸 640×420 / 800×480 / 1120×680 / 1280×800 × 三语 × default/dark 24 组 + 瘦高 300×1600 图在 640×420 最小窗口与 `zoom_out`→`zoom_to_fit` 重置 6 组）：实现前 **13 failed / 18 passed**（640×420 组全报 `canvas (0,0,640,380) exceeds stage (0,0,640,362)`），实现后连同 `test_image_viewer.py` 共 **49 passed**（`-W error`）；矩阵无过滤 `audit_layout == []`，上下 / 左右留白 ≥11 px、上下对称误差 ≤2 px，底部缩放栏独立在舞台下方；Ruff 与 CI venv mypy（186 source files）通过。修复后 640×420 实拍（`canvas_rect=640×362`、`audit_findings=[]`）在 `.local/v1.17.2/stage9/shots/viewer_min_640x420_zh_default_after_rv33.png` 并已人工目视核对。
  - 9C-2 · **RV-34（P2）**（2026-12-24 已完成，本地提交）：三处画完图后沿**实际图像目标绘制矩形**画 1 px `rule` 描边，取色统一用 `paint_kit.widget_token(self, "rule")`（按 `widget_theme` 解析活动 / 强制主题，主题切换自动更新）：① `ImageViewCanvas.paintEvent` 在 `drawPixmap` 后沿目标矩形画框并新增 `bordered` 属性 / `set_bordered()`（默认 `True`，供 N-10 叠加模式关闭内框）；② `ComicWebtoonCanvas.paintEvent` 有图分支沿 `target_rect(index)` 描边（`painter.save()/restore()` 保护绘制状态），不画在全宽 `page_rect` 槽位；③ 分页新增私有子类 `_ComicPageLabel(QLabel)`（在 `reader_comic_view.py` 内，先 `super().paintEvent` 再按对齐位置沿非空 `pixmap()` 矩形描边，加载 / 错误空 pixmap 不画框，`setPixmap` 与标签尺寸契约完全不变；`reader_comic_view.py` 946 → **978 行**，仍 <1000 行）。新增 `tests/test_media_border_stage9.py` 4 项（实现前 4 failed 全红，边框处实测纯白 `#FFFFFF`）：实现后新增 4 项 + `test_image_canvas_stage9.py`、`test_image_viewer.py`、`test_reader_comic_stage9.py`、`test_reader_comic_chrome_stage9.py` 共 **151 passed**（`-W error`），另与 `test_reader_dialog.py`、`test_reader.py` 合计 106 项通过；白页浅 / 深 6 张重拍证据在 `.local/v1.17.2/stage9/shots/white_*_after_rv34.png` 并已人工目视核对，`DESIGN_SYSTEM.md` 描边待落地注记已去除。
- **9D · 统一验证与文档同步（收口时，完成后停下并等待维护者指令是否进入 N-03）**：定向测试 → 全量 `pytest -q -W error -p no:cacheprovider`（预期 ≥1238 passed、4 skipped，以实际新增测试数记录）→ Ruff check / format → `.local/v1.17.1/ci-venv` mypy → `scripts/check_release.py`（含 RV-37 新增的当前事实校验）→ quick UI 预算 `budgets_ok=true` → 三语 × 双主题 × 100 / 125 / 150% 布局审计与重拍受影响阅读器（标准 / 沉浸 × 分页 / Webtoon）、看图器与主窗口空态截图；扩展后的 `scripts/ui_layout_smoke.py` 原生 Windows 冒烟会弹真实窗口，安排在维护者允许桌面弹窗的收口窗口执行（不得用放宽预算 / 阈值掩盖问题）；同步 `CHANGELOG.md`、`ROADMAP.md`、`DECISIONS.md` / `DESIGN_SYSTEM.md`（复核确认 Webtoon 绘制 / 缓存 / RV-31 / RV-32 的「待落地」注记已去除，并9C-2 / RV-34 描边的待落地注记已随 9C-2 去除（9D 复核确认））、`PROJECT_MAP.md` / `ARCHITECTURE.md`（若模块或文件行数变化）与本地 `HANDOFF.md`。`docs/screenshots/` 现有 5 张发布图仅在像素确有变化时按原生 150% 重拍并确认浅深哈希不同。
- **模块规模与测试约束**：`ui/reader_comic_view.py` 现 **978 行**、`ui/reader_dialog.py` **795 行**、`ui/reader_comic_webtoon.py` **314 行**、`ui/reader_comic_webtoon_view.py` **346 行**。新增逻辑优先放 Webtoon mixin、纯函数模块或新 ≤600 行模块；触碰后不得把任一文件推过 1000 行，逼近上限按 N-19 先拆后改。Webtoon 解码 worker 若复用 `_ComicDecodeTask`，注意现有测试 monkeypatch `media_library.ui.reader_comic_view.read_comic_page` 的模块符号路径不得改；`QSizePolicy` / `token_color` 颜色须随主题正确解析（用 `paint_kit.widget_token` 或已验证的 `token_color` 活动主题回落）。

### v1.17.2 待办与工程规划（2026-12-22 维护者确认）

本节是 2026-12-22 维护者确认的下一版本待办、整体工程规划与设计决定。**下列工作项统一纳入 v1.17.2 单一版本**（不再拆 v1.18 / v1.19 / v1.20），按批次小步合入、统一验收与发布；N-01 图片查看器改造已随 1.17.1 发布（版本号保持 `1.17.1`，尚未 bump），不再占用 v1.17.2 范围。`v1.17.2` 版本号与发布文档在功能收口时再升；N-01 已随 1.17.1 发布，N-02 已完成（本地提交 `0e6e2b5`），其余 N 系功能工作项尚未开始。2026-12-23 维护者决定**不单独发补丁**：**阶段 8 审阅修复（RV-18–RV-26，先于 1B）也并入 v1.17.2**，发布后修复 `e038fde` / `c4533a7` / `c81f359` 一并随该版本发布；18 项功能的内容与批次顺序不变。**2026-12-23 第三轮审阅待办 RV-27–RV-37（阶段 9）按同一「不单独发补丁」原则纳入 v1.17.2**（9A 与 9B 已完成（含 9B 收口验证），9C–9D 待办；**2026-12-23 维护者已拍板方案 A：阶段 9（9B → 9C → 9D）整体先于 N-03**，因此 RV-33 / RV-34 也全部先于 2A · N-10；各工作项开工仍须维护者下达指令，见上方「阶段 9」与下方「实施顺序」）。

**来源、范围与现状核对**

- **来源**：同类产品对标建议中维护者选中的 A1、A2、A4、B1、B2、B5、B4、C1、D3、E1、**F 整包**、G1、G2、G4、H5、H7、I5、J3；另追加 **N-01 图片查看器 Windows 11 风格图形化改造**（上一张 / 下一张为两侧箭号、全屏 / 关闭图标化、操作逻辑仿照 Windows 11 看图）。
- **B5 已实现，只做验收**：`tagging.py` 已有 `Tag.parent_id` / `aliases`、`tag_aliases` 表、标签树 / 合并与标签管理对话框（v1.14 起），不重复立项；本项只核对三语 UI、筛选、搜索、合并 / 删除联动是否完整，发现缺口再修。
- **F1 / F2 / F3 全部在 v1.17.2 范围内**：F1（本地启动）与 F2 的启动动作、计时、会话历史已在 `games.py` 等模块落地，作为验收基线保留并补齐缺口；F2 新增「游戏完成状态」，F3 新增「大屏 / 全屏模式」。不重写已有启动器与计时。
- **B4 / E1 / G2 基于既有能力扩展**：批量标签分配与选中态操作条已存在，B4 补拖拽打标与批量移除闭环；`backup.export_metadata` / `import_metadata` 已有 JSON 导出与导入，E1 增加 XMP sidecar / 便携元数据包导出（**只读，不写回原文件**）；`availability` 已有 `offline / missing` 状态，G2 补缓冲区分组与自动归位。
- **G1 / G4 复用只读检测**：`storage/duplicates.py`、`storage/similar_images.py` 与 `maintenance.py` 已有只读报告 / 相似图分组入口，新工作只在人工决策流与漫画 / PDF 重复页检测；**全程不自动删除、不移动、不重命名媒体文件**。
- **I5 / J3 与可维护性现状**：`scripts/benchmark_ui.py` 的 `not_available.comic_page_turn_ms` 仍写 `not implemented yet (work item G4, stage 5)` 且缺 5 千条中档档位；源文件中有 15 个达到 1000 行（N-01 已把 `ui/image_viewer.py` 拆至 822 行，具体清单见 N-19），维护者要求 **v1.17.2 同时把「代码易于维护」作为交付目标**，不只是功能清单（见下方「可维护性要求」与扩展后的 N-19）。
- **工程约束**：不引入“明确不做”能力（实时监控、自动整理、媒体服务器、云同步、账号 / 遥测、DRM、自动更新、插件系统、通用自定义字段、macOS / Linux）；不动已有只读 / 确认 / 备份边界；v1.17.2 既定表与列已全部并入**已落地的 schema v25 一次性迁移**（当前数据库 **v25**、保留 v24 数据升级 / 回滚测试，N-03 / N-04 / N-05 / N-12 **不再递增迁移、不新建平行表**；v1.17.2 之外确需新增数据库结构时再按递增迁移规则并先改约定文档）；UI 改动继续走三语 × 双主题 × 100%–150% × 主窗口 1120×680 / 1280×800 **以及各对话框 / 阅读器 / 看图器自身最小与临界尺寸**（如阅读器 880×620 与 959 / 960 / 1024 宽档、看图器 640×420）的布局与对比度守卫；三语 `locales` 同步。

**工作项索引（N-01 已转入 1.17.1；其余待办）**

| 编号 | 来源 | 工作项 | 级别 | 批次 | 前置 / 依赖 | 状态 |
|---|---|---|---|---|---|---|
| N-01 | 新增 | 图片查看器 Windows 11 布局 / 图形化改造（两侧箭号、全屏 / 关闭图标、底部停靠缩放条、交互按确认口径） | P0 | 1A | 视觉 / 窗口 / 操作口径已确认；底部缩放条不遮挡图片 | 已实现并随 1.17.1 发布（2026-12-23） |
| N-02 | A1 | 漫画阅读模式：RTL、双页跨页、Webtoon 无限滚动、适应高度 / 宽度 / 原图 | P0 | 1B | — | 已实现（本地提交 `0e6e2b5`；未 push） |
| N-03 | A2 | 阅读配置按系列 / 库记忆（方向、布局、缩放、沉浸等） | P1 | 1B | N-02；**阶段 9（9B–9D）全部完成**（2026-12-23 拍板方案 A）；表已在 schema v25 落地 | 待办（排在阶段 9D 后；开工仍需维护者指令，不得自动进入） |
| N-04 | A4 | 有序阅读 / 观看队列（跨分类、手动排序、进度联动） | P1 | 1B | 队列两表已在 schema v25 落地（不再迁移）；队列会话内撤销若做须先拍板扩撤销白名单 | 待办 |
| N-05 | B1 | 智能合集 / 虚拟书库（基于保存筛选动态归集，联动标签浏览器） | P0 | 1C | 复用 `saved_filters.payload_json` / `LibraryFilterState` 与 v25 已加的 `is_smart` / `sort_order` / `icon` 列 | 待办 |
| N-06 | B2 | 标签浏览器三态过滤（包含 → 排除 → 取消）+ 多选与筛选摘要 | P0 | 1C | 与 N-05 共用筛选状态，先改模型再改 UI | 待办 |
| N-07 | B4 | 拖拽打标与批量增删标签闭环（保留 manual / metadata 只读边界） | P1 | 1C | — | 待办 |
| N-08 | B5 | 标签层级 / 别名一致性验收（已实现，无缺口即关闭） | P2 | 1C | — | 待验收 |
| N-09 | C1 | 搜索结果预览窗格（命中高亮、上一处 / 下一处、路径与元数据） | P0 | 1C | 复用 `fulltext` 命中片段 | 待办 |
| N-10 | D3 | 多图对比视图（并排 / 叠加滑块 / 差异对比，同步缩放平移） | P1 | 2A | N-01 的图标与画布组件；RV-33 与 RV-34 已在阶段 9 先于 N-03 完成（故先于 N-10） | 待办 |
| N-11 | E1 | 元数据便携导出（XMP sidecar / 可移植元数据包，不写回原文件） | P1 | 2A | 在现有 JSON 导出上扩展 | 待办 |
| N-12 | F | 游戏包：F1 / F2 验收、F2 游戏完成状态、F3 大屏 / 全屏模式 | P1 | 2B | `game_progress` 表与 5 状态 CHECK 已在 schema v25 落地（不再迁移） | 待办 |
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
- **N-03 阅读配置记忆（A2，P1）**：先建立阅读偏好模型：方向、布局、适应方式、Webtoon、沉浸模式等全局默认继续走现有设置（settings schema 13 已含 N-02 四项与 `reader_comic_immersive`）；按条目 / 系列保存覆盖值，**直接使用 schema v25 已落地的 `reader_profiles` 表**（`item_id` 与 `series_key` 恰好一个非空、`profile_json`、`updated_at`，条目删除级联；条目覆盖优先于系列覆盖，系列键在服务层归一化并与 `COLLATE NOCASE` 唯一索引一致；详见 [SCHEMA_V25.md](SCHEMA_V25.md)），**N-03 不再修改表结构或递增迁移**；无配置时回落默认。Webtoon 下方向 / 布局字段的写入与恢复遵循 9B-5 · RV-31 已定口径。
  - 验收：切换系列 / 条目后自动恢复其方向、布局、缩放与滚动（条目覆盖优先于系列覆盖）；修改默认不影响已有覆盖项；损坏 `profile_json` 回落默认（不抛异常）、删除条目 / 系列规则清理边界正确（系列键无 FK 级联，按服务层约定清理或保留并注明）；覆盖「同一条目跨阅读器重开」与三语设置说明；复跑阶段 9B 修复后的阅读器布局与 Webtoon 缓存 / 绘制回归测试不回归。
- **N-04 有序阅读 / 观看队列（A4，P1）**：新增用户命名的队列（如「周末补番」「待读漫画」），可跨分类加入条目、拖拽排序 / 移除、显示当前进度与下一项；从「继续」或合集页进入，队列本身不改写条目状态、不自动播放；**直接使用 schema v25 已落地的 `reading_lists` 与 `reading_list_items` 表**（成员仅存 `list_id` / `item_id` / `sort_order`，不冗余进度；进度由 `reading_positions` / `playback_positions` / `playback_completion` 关联查询；`is_missing` 条目保留成员行作占位），不再迁移，接入回执；若提供队列成员增删 / 排序的会话内撤销，**须先拍板并更新 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §7.5「仅批量手动标签、虚拟合集成员与已看完状态提供撤销」的白名单约定**（沿用最新 1 条令牌、重启清空、无重做，并符合 `DECISIONS.md` §3 撤销总则），未拍板扩展前只做回执、不接入 `UndoService`。
  - 验收：新增 / 重命名 / 删除队列、跨分类成员、排序持久化、条目被移除 / 缺失时占位不崩溃；删除条目级联清理；测试覆盖服务层与 UI（含三语最小窗口）；不触碰现有「虚拟合集」「混合合集」语义。

**1C · N-05–N-09 组织与搜索**

- **N-05 智能合集 / 虚拟书库（B1，P0）**：基于现有 `saved_filters` / `LibraryFilterState` 扩展为可固定在侧栏「整理」的智能合集：保存筛选条件（分类、搜索、标签、评分、年份、可用性、完成状态等）到 `saved_filters.payload_json`，点击即应用并把范围限制到该合集；展示实时计数与失效条件提示。**存储直接使用 `saved_filters` 既有筛选条件列 `payload_json` 与 schema v25 已追加的 `is_smart` / `sort_order` / `icon` 列**（`is_smart = 1` 表示智能合集，旧 `is_smart = 0` 筛选方案原路径不变；见 [SCHEMA_V25.md](SCHEMA_V25.md)），**不再新增迁移，也不另建 `smart_collections` 表**（原「或新表 `smart_collections`」备选与 v25 一次性迁移约定冲突，撤销该备选；确需改表须先由维护者拍板并修订 SCHEMA_V25 / DECISIONS）。不改变手动虚拟合集 / 混合合集。验收：修改标签 / 评分 / 扫描后合集计数自动更新，条件删除后安全降级，三语 UI 与旧 `saved_filters` 数据兼容测试（`is_smart` 默认 0、JSON 损坏回落）通过。
- **N-06 标签浏览器三态过滤（B2，P0）**：先扩展 `LibraryFilterState`（新增 `excluded_tags`，旧 JSON 默认空、保存筛选兼容），再在标签筛选面板实现三态点击：包含 → 排除 → 取消；Ctrl / Shift 多选；chips 区分包含 / 排除；SQL 使用 `NOT EXISTS` 排除，并与 N-05 的智能合集条件互通。验收：包含、排除、任意 / 全部组合结果正确；标签计数、已保存筛选回放、智能合集、三语文案与键盘操作全部覆盖；旧筛选方案读取不回退。
- **N-07 拖拽打标与批量增删（B4，P1）**：提供可见落点（标签管理 / 整理工作区的标签列表或紧凑标签栏），支持将一个或多个已选条目拖到标签行完成批量添加，并在同一入口批量移除；继续遵守 manual / metadata 来源只读规则、回执与 `UndoService`。验收：多选拖拽、取消、重复标签、来自元数据的只读标签与失败原因分组均有测试；不引入自动整理或后台写盘。
- **N-08 标签层级 / 别名验收（B5，P2，待验收）**：核对父子标签在筛选、搜索、合并、重命名、删除、智能合集和导入导出中的联动；核对别名搜索命中原标签与展示；三语提示与可访问性。无缺口即标记完成，有缺口再列修复；不新建平行标签体系。
- **N-09 搜索预览窗格（C1，P0）**：为全文搜索（及馆藏搜索若命中片段可用）增加右侧 / 可折叠预览窗格：选中结果后显示更大字号的命中片段，高亮全部关键词并提供「上一处 / 下一处」，同时显示路径、分类、大小与可用操作（打开、在文件夹中显示、定位全文）；窄窗口时改为结果下方抽屉，不挤压结果列表到不可用。验收：长文本、CJK 与英文混排、多个命中、零命中、损坏文本源、三语与 150% 布局；`fulltext_search_dialog` 现有键盘导航不回归，并有离屏测试与截图。

**批次 2 · 整理、互操作与体验**

- **N-10 多图对比视图（D3，P1）**：新增只读对比对话框（从图片页 / 相似图片结果进入，可选 2–4 张）：并排、叠加滑块、差异三种模式；同步缩放 / 平移、键盘切换、标题显示文件名与尺寸；复用 N-01 的画布与 `viewer_icons` 图标按钮，不写文件。**开工硬前置：阶段 9C-1 · RV-33 已修复（协调 `ImageViewCanvas` 最小高与最小窗口，避免对比小格继承 `560×380` 最小尺寸导致溢出）；按已拍板方案 A，阶段 9（含 RV-34 的 `ImageViewCanvas` 描边）全部先于 N-03 完成，故也先于 N-10，不得跳过未完成的阶段 9 直接开工 N-10。**验收：合成测试图在三种模式下的差异显示、缩放同步、高 DPI 清晰度、对比格最小尺寸（含 2–4 格并排下的小视口）无 `child-overflow`、关闭取消解码；三语布局审计与截图。
- **N-11 元数据便携导出（E1，P1）**：在现有 JSON 导出 / 导入（`backup.py`）上新增「导出可移植元数据包」：按源根相对路径生成 `.xmp` sidecar（标题、标签、评分、备注等可映射字段）+ `manifest.json`，可选打包 zip；**明确只导出副本，不修改源文件与 modification time**，也不写入用户未确认的字段；导入仍走既有 JSON 预览 / 冲突流程。验收：导出目录结构与源一致、源文件 mtime / hash 不变、Unicode 路径安全、XMP 可被常见工具读取（测试断言 XML 结构）；冲突预览与坏包拒绝保持。
- **N-12 游戏包（F1 / F2 / F3，P1，全部在范围内）**：① **F1 验收**：确认现有启动动作（多动作、参数、工作目录、三种跟踪方式）与最近启动能力，缺口补齐但**不重写**；② **F2 完成状态**：在已有会话历史、累计游玩时长基础上使用 **schema v25 已落地的 `game_progress` 表**（`item_id` 主键级联删除，`status` 受 CHECK 约束限定为 `in_progress` / `cleared` / `completed` / `dropped` / `planned` 五值，对应文案进行中 / 已通关 / 已完成 / 放弃 / 计划中；不再迁移或另建等价表），接入详情、筛选 / 排序、卡片标记；**撤销护栏**：`DESIGN_SYSTEM.md` §7.5 白名单字面仅含「已看完状态」，未明确涵盖游戏 `game_progress` 状态切换，若提供会话内撤销须先请维护者拍板扩充该白名单（未扩前只给回执、不接入 `UndoService`）；③ **F3 大屏 / 全屏模式**：大卡片、键盘 / 手柄焦点导航、启动 / 查看记录 / Esc 退出，不自动启动。验收：状态切换与筛选 / 导出 / 迁移测试，全屏模式三语 / 最小窗口 / 150% 布局与焦点测试；不改动游戏文件、不接管 Windows 快捷方式。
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
- **分层与数据**：`ui/` 不直接写 SQL；业务规则留在服务层并带类型注解；v1.17.2 的数据库结构变更**已全部合并进已落地的 schema v25 一次性迁移**（`reader_profiles`、`reading_lists` / `reading_list_items`、`saved_filters` 智能列、`game_progress`），迁移前自动快照、旧库可升级、损坏 `profile_json` / 筛选 payload 回落默认；后续 N-03 / N-04 / N-05 / N-12 只读写既有表，不再新增迁移或平行表。
- **测试与门禁**：每个工作项必须带单元 / 离屏交互测试；自绘位图 / 画布缩放类逻辑必须包含**非纯色、带方位特征图的像素级断言**，不能只断言缓存字典大小或已加载索引；新控件需要 `accessibleName`、tooltip、键盘等价路径、禁用态说明；每批出口复跑 Ruff、mypy、目标测试与受影响全量测试，并在收口时统一复跑全量 pytest、quick UI 预算、三语 × 双主题 × 100 / 125 / 150% 布局审计与截图。
- **清洁度**：不新增无说明的 `# noqa` / `type: ignore`；不留 TODO / FIXME / 注释掉的旧代码；新增或改动文案同步 zh_CN / en / ja 三语（当前基线 **2,028** 键及后续新增键集合、占位符一致）；每项落地同步 `CHANGELOG.md`、`ROADMAP.md` 与必要的 `DECISIONS.md` / `DESIGN_SYSTEM.md` / `PROJECT_MAP.md`。

**实施顺序（全部在 v1.17.2 内合入，小步提交，不拆版本）**

0. **阶段 8（已完成）**：RV-18 → RV-19 → RV-20 → RV-21 → RV-23 → RV-24 → RV-25 → RV-26 → RV-12 遗留（拍板 A：仅「全部馆藏」显示整库 Telemetry）；RV-22 不执行；4 处 endfield-ui 取舍已写入 `DESIGN_SYSTEM.md` §6。只改 UI / 测试 / 文档，未改数据库表结构（schema v25 由后续 1B 前置一次性落地）。
1. **批次 1A（已完成）**：N-01 图片查看器已实现并随 1.17.1 发布（`image_viewer.py` / `image_canvas.py` / `viewer_icons.py` 与测试）。
2. **1B 前置与 N-02（已完成）**：schema v25 一次性迁移、迁移 / 回滚 / 约束测试与 `tests/comic_fixtures.py` 合成夹具已完成（`16cb138`）；N-02 已完成（`0e6e2b5`，文档 `17d61c9`；全量 1238 passed / 4 skipped）。
3. **阶段 9（维护者已于 2026-12-23 拍板采用方案 A，整体先于 N-03）**：
   - **已拍板执行顺序（方案 A，集中收口，沿用阶段 8 模式）**：`阶段 9B（RV-27 → RV-28 → RV-29 → RV-30 → RV-31 → RV-32）→ 阶段 9C（RV-33 → RV-34 → RV-35 → RV-36 → RV-37）→ 阶段 9D 收口验证 → N-03 阅读配置记忆 → N-04`。理由：P0 Webtoon 绘制错误与 P1 缓存抖动 / 大内存属于 N-02 基础正确性；RV-31 决定方向 / 布局在 Webtoon 下的有效语义（N-03 持久化覆盖模型的输入契约，拍板口径已锁定为「禁用 + 原因 tooltip，勾选值仅作分页偏好」）；先修好几何与缓存再让 N-03 读写偏好，避免在错误行为上叠加记忆逻辑并重复调布局测试。
   - **拍板边界与备选处理**：备选方案 B（只要求 9B 先于 N-03、把 9C 后移到 N-10 前或收口前）**未获采用**，仅在此一句留档、不得作为执行分支；若未来维护者要改顺序，须显式变更本拍板并先改本文档。拍板的是排期顺序与口径，不是连续自动执行授权：**阶段 9 内每个工作项及 N-03 的开工仍须维护者下达指令**，完成一项验证、本地提交、同步文档后停下，不自动进入下一项。
   - **硬前置（方案 A 下由阶段 9 顺序全部保证）**：① `RV-27 → RV-28 → RV-29` 同一 Webtoon 绘制 / 缓存管线串行落地；② **阶段 9（9B–9D）全部完成后才允许进入 N-03**；③ **RV-33 与 RV-34（含 `ImageViewCanvas` 描边）均在 9C 完成，先于 N-03 从而先于 2A · N-10**（N-10 复用 `ImageViewCanvas`，不能带着最小高溢出和白图融边问题做多图对比）。
4. **批次 1B 剩余功能（前置：阶段 9D 完成，且维护者下达 N-03 开工指令）**：N-03 阅读配置记忆（完成后停下，不自动进入下一项）→ N-04 有序阅读 / 观看队列（复用 schema v25 已建表，不再迁移；撤销范围见 N-04 规格前置约定）。
5. **批次 1C**：N-05 → N-06（先扩 `LibraryFilterState`，再上智能合集与标签三态）→ N-07 → N-09 + N-08 验收（N-05 只用 `saved_filters` 既有 `payload_json` 与 v25 已加智能列，不新建表）。
6. **批次 2A–2D**：N-10 + N-11 → N-12 → N-13 + N-14 + N-15 → N-16 + N-17；每完成一项按「可维护性要求」自检；方案 A 下 RV-33 / RV-34 已在阶段 9C 提前完成，本阶段直接复用修复后的 `ImageViewCanvas`。
7. **批次 3A–3B**：N-18 在相关功能落地后统一测量（Webtoon 翻页 / 连续滚动基准须在 RV-27–RV-29 修复后测，避免把当前原图缓存峰值或解码抖动当成基线）；N-19 在每项功能触碰对应大文件时同步做，收口时复跑全部门禁，再升版本号、写 CHANGELOG / release notes 并等待维护者授权打包 / 发布。

**执行看板与收口清单（2026-12-23 审查后整理）**

- **当前进度**：N-01 已随 1.17.1 发布；**阶段 8 全部完成（8A–8D 均已本地提交，退出条件已满足）**；**1B 前置动作已完成**（schema v25 一次性迁移 + 旧库升级 / 回滚 / 约束测试、`tests/comic_fixtures.py`）；**N-02 漫画阅读模式已完成并本地提交 `0e6e2b5`（文档 `17d61c9`）**，但第三轮审阅发现其 Webtoon 绘制 / 缓存与非沉浸布局仍有 1 个 P0 与多项 P1 待收口。第三轮审阅待办 **RV-27–RV-37 已归入阶段 9（9A、9B 已完成——9B-1～9B-6 各项小步提交并完成 9B 收口全量验证 1336 passed / 4 skipped（-W error）与文档同步；9C–9D 待办）**；v1.17.2 其余 17 项 N 系功能仍为待办（B5 仅待验收，N-03 未开始）。**2026-12-23 维护者已拍板顺序（方案 A）：阶段 9（9B → 9C → 9D）整体先于 N-03，并锁定 RV-31 / RV-32 口径；维护者已下达「按项目节奏开始推进，每推进完一个阶段停下来」指令，当前已按该约定在 9B 收口完成后停下汇报，未自动进入 9C；下一子阶段为 9C（从 9C-1 · RV-33 开始），须维护者明确指令后开工**；不同时开多个修改同一阅读器 / 画布文件的功能分支。
- **每批次固定节奏**：**先写失败测试** → 服务层逻辑（涉及迁移的批次先写迁移测试；阶段 9 不改 schema）→ UI 与三语 → 离屏交互测试与布局审计 → Ruff / mypy / 定向 + 受影响全量 pytest → 小步本地提交（未明确授权不 push / tag / release）→ 同步文档后停下，不自动进入下一项。
- **1B 开工前的三个确定动作（阶段 8 的 8D 通过之后）**：① 一次性列出 schema v25 迁移表与回滚 / 旧库升级测试——**已完成**（`16cb138`）；② 先按 N-19 拆 `ui/reader_dialog.py` 的文本 / 漫画 / PDF 视图边界，再改 N-02——**已完成**；③ 先写合成漫画夹具——**已完成**（`tests/comic_fixtures.py`）。N-02 已完成（`0e6e2b5`）；本段为 1B 历史前置记录，**当前后续顺序以本节「实施顺序」第 3 条（已拍板方案 A）与上方「阶段 9」为准**。
- **依赖与并行**：schema v25 一次性迁移已落地，后续功能不得再递增迁移或另建平行表；**已拍板方案 A：阶段 9（9B → 9C → 9D）整体先于 N-03（RV-31 菜单口径已定并写入约定文档，是 N-03 覆盖字段语义前置；RV-27–RV-29 同管线串行）**；**RV-33 与 RV-34（含 `ImageViewCanvas` 描边）均在 9C 完成，先于 N-03 从而先于 N-10**；N-10 复用已抽出的 `ImageViewCanvas` / `viewer_icons`；N-13 依赖 N-10；N-18 必须等 N-02 修复收口、N-09 / N-10 实测后再补基准（Webtoon 缓存基准尤其依赖 RV-27–RV-29）；N-19 横切各批次，不单独攒大重构。`reader_comic_view.py` 若需扩展，优先拆新模块而非继续往 978 行文件堆代码。
- **风险与护栏**：`ui/reader_dialog.py` 当前 **795 行**，`ui/reader_comic_view.py` 当前 **978 行**（选项菜单构建与提示剩余宽策略已拆至 `ui/reader_comic_options.py`，后续增加阅读器分支前仍须守住 1000 行上限并按 N-19 先拆后改）；E1 / G1 / G4 等涉及导出或检测的功能保持只读、不写回源文件；N-12 不改动游戏文件，完成状态只用 `game_progress` 既定 5 个 CHECK 状态值；每项三语键集合与布局守卫同步；v1.17.2 收口前不升版本号、不写 release notes。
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
阶段 8（RV-18–RV-21 → RV-23–RV-26；RV-22 随 RV-11 取消）──→ 1B 前置（schema v25 / 夹具）──→ 1B（N-02，已完成）
阶段 9B（RV-27 → RV-28 → RV-29 串行 → RV-30 → RV-31 → RV-32）──→ 阶段 9C（RV-33 → RV-34 → RV-35 → RV-36 → RV-37）──→ 9D 收口验证 ──→ 1B · N-03（维护者 2026-12-23 拍板方案 A：阶段 9 全部先于 N-03；RV-31 为契约前置）──→ N-04 ──→ 1C / 2A–2D 功能批次
RV-33（ImageViewCanvas 最小尺寸协调，9C-1）──→ 2A（N-10）──→ 2C（N-13）；RV-34（含 ImageViewCanvas 白图描边，9C-2，已随方案 A 先于 N-03）──→ N-10
RV-27–RV-29（Webtoon 绘制与缓存稳定）──→ N-18（漫画翻页 / Webtoon 基准）
RV-26 / RV-36（布局与像素门禁守卫）──→ 后续 UI 工作项复用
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

### 复审发现（2026-12-23 第三轮，UI 审阅 RV-27–RV-37）

2026-12-23 在 N-02 完成后按 endfield-ui 固定规则与 refactoring-ui Workflow D 复核 `main @ 17d61c9`（代码提交 `0e6e2b5` + 文档提交 `17d61c9`，本地领先 `origin/main = d431619` 30 个提交未 push）。审阅全程使用临时 home、合成 CBZ / PNG 夹具与 `QT_QPA_PLATFORM=offscreen`（DPR=1），未触碰真实媒体、真实安装目录与已发布资产，未改产品代码。以下行号均以 `17d61c9` 为准。复跑验证：全量 pytest **1238 passed / 4 skipped**（502.95s，本轮审阅未加 `-W error`；4 个 skip 为 3 个 Windows 符号链接权限 + 1 个 POSIX FIFO，与 N-02 `-W error` 基线数量一致）、Ruff check / format（347 files）、`.local/v1.17.1/ci-venv` mypy（185 source files）、`scripts/check_release.py`（1.17.1）与 quick UI 预算（`budgets_ok=true`）均通过。未重跑原生 Windows 100 / 125 / 150% `scripts/ui_layout_smoke.py`（避免桌面弹窗，且其默认对话框清单本身有下述盲区），列入阶段 9D 收口与 RV-36 扩展范围。

`comic_page_turn_ms` 基准占位已由 **N-18** 排期，本轮不重复立项，仅补充前置关系：Webtoon 连续滚动 / 翻页基准应在 RV-27–RV-29 修复稳定后再测，避免把当前原图缓存峰值与解码抖动当成基准。阶段 9 全部修复不需要数据库迁移（保持 schema v25 结构与设置 schema 13 字段不变）。

**已通过项（实测正常或维持既有拍板，不立项、不改代码）**：无 QSS（`setStyleSheet(` / `style_for(` / `QStyleSheetStyle` 未新增）；4 处容器切角（详情 `CornerPanel` / `EmptyCanvas` / `RailNote`）、移出类动作危险红、控件级黄色面积（侧栏当前项与 `themeChoiceButton`）与标签数据色点均已写入 `DESIGN_SYSTEM.md` §6「项目接受的例外」（2026-12-23 拍板 A），不再误报；RV-22 同屏多枚 ink 主按钮维持与 RV-11 同决定不执行；扁平无阴影风格符合既有约定；禁用按钮底色与正常按钮有区分；`_OverlayBar` 在非浮层（停靠）态已跳过底框绘制；全屏自动隐藏后鼠标 / 按键无法唤回控制层的「焦点死锁」经实测不成立（移动 / 按键均可唤回）；Webtoon 占位框 `token_color("panel")` 等未显式传 `theme` 参数，但 `endfield_tokens(None)` 内部回落 `active_theme()`，实测深色主题占位底色为 `#24221E`（与 dark `panel` 一致），**不是**深色主题串色 bug；`docs/JAPANESE_UI_TERMINOLOGY.md` 的 2,009 已注明为 P2-4 统计口径，属历史基线不改写；`ARCHITECTURE.md` 短词索引条与 `CHANGELOG.md` 中的 v24 / 2,009 keys 均带阶段或版本历史语境，不改写。

- **RV-27（P0，渲染错误）Webtoon 未按目标矩形绘制，高分辨率页只显示左上角 1:1 裁切**：`ui/reader_comic_webtoon_view.py:293-299` 优先选 worker 返回的 `original`（未缩放原图）而非 `scaled` 放入缓存并 `set_image`；`ui/reader_comic_webtoon.py:138-143` 的 `paintEvent` 虽计算了居中坐标 `x, y` 与目标尺寸 `target`，却调用 `painter.drawImage(QPointF(x, y), image)`，按图像自然像素尺寸 1:1 绘制，完全忽略 `target` 宽高。证据：① 2000×3000 四象限测试页（左上红 / 右上绿 / 左下蓝 / 右下黄）在 `fit="height"`、目标框约 456×684 下，目标框四角采样**全为红色**（只画出了原图左上角一小块）；② N-02 官方交付截图 `.local/v1.17.2/n02/shots/reader_comic_webtoon__zh_CN__default.png`（源页实测自然尺寸 **900×1300**，`fit="width"` 目标画布宽约 1084 px）中图像只铺左侧 900 px、右侧露出约 180 px 背景条且黄色圆底部被裁——缺陷在交付截图里已出现，但被长条页外观掩盖。③ 现有 `tests/test_reader_dialog.py`（约 :1529-1556）Webtoon 测试全用纯色图且只断言 `loaded_indices()` / 缓存字典大小，因此 1238 passed 拦不住。修法：`paintEvent` 改为按目标矩形绘制（`target_rect = QRectF(x, y, target.width(), target.height())`，`painter.drawImage(target_rect, image, QRectF(image.rect()))`，居中用浮点除法避免半像素偏差，按需开 `SmoothPixmapTransform` 并关注滚动帧耗时）；上屏与缓存按 RV-29 使用合适的显示尺寸图（本项先保证任何输入图都正确映射进 `target_rect`）。验收（先写失败测试）：四象限异色页在 `fit="height"` / `"width"` 下目标框四角分别采样为红 / 绿 / 蓝 / 黄、目标框外 2 px 无图像像素；`fit="original"` 按 1:1 原尺寸绘制且不超目标框时居中正确；横图 / 竖图 / 小图放大 / 大图缩小四组合像素断言通过，并用真实宽高比页重拍 Webtoon 截图替换 `.local` 证据（仓库发布图不含 Webtoon 时不强改 `docs/screenshots/`）。
- **RV-28（P1，性能 / 抖动）Webtoon 预取窗口大于缓存上限导致静止态无限逐出—重解码循环**：`ui/reader_comic_webtoon.py:226-231` `visible_page_indices()` 默认按视口上下各扩一屏 padding 返回预取页集合；`ui/reader_comic_webtoon_view.py:173-177` `_refresh_webtoon_visible()` 遍历该集合逐页请求解码；`:238-257` `_evict_webtoon_cache()` 用同一个 `visible = set(view.visible_page_indices())` 作为「保护不逐出」集合，当缓存页全部落在该集合内（缓存上限 `WEBTOON_CACHE_LIMIT = 8` 见 `reader_comic_view.py:265`，预取窗口可达 9 页）时逐出循环找不到候选，走 `:252-256` 兜底强删 `next(iter(cache))` 并在 `:257` 无条件调用 `_refresh_webtoon_visible()`，立刻把刚删掉的页重新请求解码，解码完成又触发 `_evict_webtoon_cache` 形成闭环。证据：20 页 320×150 小页、`fit="original"`、1000×700 视口下，无滚动、无键盘 / 鼠标输入静置，**1.5 秒触发 528 次真实解码完成回调**（完成序列 `8,0,1,2,…,7,8,0…` 循环）。修法：拆分「真实可见页 + 当前锚点页」保护集（不可逐出）与「预取候选集」（仅作加载优先级与可逐出 LRU 候选，逐出后不得在预取集合未变化时立即重取）；`_evict_webtoon_cache` 末尾不直接调用 `_refresh_webtoon_visible`，把补齐预取放在滚动 / 视口尺寸变化事件里；同时约束预取窗口最大页数或使页数上限能容纳真实可见页 + 锚点（并与 RV-29 字节预算共同约束）。验收（先写失败测试）：小页一屏超过 8 页场景静置 500 ms 真实解码回调增量为 **0**（且无持续 worker 排队），连续滚动后可见页仍在预算内正确显示、锚点 / 页码 / `scroll_ratio` 不跳变；后台 CPU 在静置期归零（无周期性解码唤醒）。
- **RV-29（P1，内存预算）Webtoon 缓存未缩放原图且只有页数上限、无字节预算**：`ui/reader_comic_webtoon_view.py:293-299` 把 `original`（2000×3000 RGBA 约 22.9 MiB/页）放进 `self._comic_webtoon_cache` 与画布，仅按 8 页数上限逐出，从不检查 `sizeInBytes()`。证据：2000×3000 原图 8 页驻留约 **183.1 MiB**，而屏幕显示目标只有约 405×608（约 0.95 MiB/页）；`fit="original"` 下更大尺寸页（如 4K）单页即可达数十 MiB。与 `ROADMAP` 1B · N-02 规格「Webtoon 需保持解码取消、内存上限与滚动位置记忆」不符（`image_viewer.py:219` 已有 `CACHE_BYTE_LIMIT = 192 MiB` 与 `sizeInBytes()` 记账先例可参照）。修法：缓存与 `set_image` 使用按当前视口 `fit` 目标尺寸（含必要 DPR 余量）缩放后的 `scaled`（`fit="original"` 按 1:1 显示所需像素处理，窗口 / fit 变化时重缩放或重取显示副本），缓存增加 `sizeInBytes()` 累计记账实行「最大页数 + 最大字节数」双上限；单页超过总字节预算时不进长期缓存（仅当前画布短期持有或即时缩放副本），逐出仍保护真实可见页与锚点（与 RV-28 同一套保护集，两者串行实现）。验收（先写失败测试）：2000×3000 多页与 4K 页场景下 `sum(img.sizeInBytes() for img in cache.values()) <= WEBTOON_CACHE_BYTE_LIMIT` 恒成立，缓存图像像素尺寸与目标显示尺寸匹配（误差 ≤ 约定余量），切换 `fit` 与 resize 后显示清晰且总数 / 字节不超限，静态静置 0 额外解码不回归。
- **RV-30（P1，布局 / 规则违背）非沉浸漫画控制条跳到画布上方，进出沉浸控制条上下跳变**：`ui/reader_dialog.py:436-438` 把 `_comic_controls` 加在 `_stack`（`:455`）之前，`_stack_spacer` 夹在中间；`ui/reader_comic_view.py:458-464` 非沉浸分支把 `_comic_controls` 插入 `_stack_spacer` 所在索引（仍在 `_stack` 上方）。证据：1100×800 非沉浸实测 `header_y=8, controls_y=46, stack_y=84`；点击切沉浸后 `stack_y=8`、控制条变为底部悬浮层 `controls_y=758`；退出沉浸又回到 `controls_y=46`。与 `DECISIONS.md:49`「两种模式都压缩边距并整合底部控制行」、`DESIGN_SYSTEM.md:111`「底部一条控制行容纳上一页、页码、下一页、进度与沉浸阅读开关」直接冲突。修法：非沉浸布局把 `_comic_controls` 放在 `_stack` **之后**（底部停靠，`_stack` 拿纵向 stretch=1），间距由 `_stack_spacer` 或布局 spacing（8 px 网格内）统一处理，非悬浮态 `_comic_controls` 不遮挡 `_stack`；切换沉浸时 `_position_comic_overlays` 与恢复布局路径共用同一插入锚点。验收（先写失败测试）：非沉浸分页与 Webtoon 在 880×620 / 960×640 / 1100×800 / 1120×680 × 三语下满足控制行位于 `_stack` 下方（`controls.y() >= stack.geometry().bottom()`）、控制行底边不超出窗口可视区、`audit_layout` 0 finding；连续切换「标准 → 沉浸 → 标准」后控件回到同一底部 `y` 坐标，当前页 / Webtoon 锚点不丢；现有 `test_comic_menu_modes_fit_minimum_size_without_overflow` 与 `test_comic_modes_fit_minimum_size_and_localize_without_overflow` 更新后通过（880×620 en 底行仍不溢出）。
- **RV-31（P1，状态一致性 / 交互契约）Webtoon 下选项菜单方向与页型仍勾选、可改但当前画面不生效**：`ui/reader_comic_view.py:548-613` `_build_comic_options_menu` 对方向、页型 action 始终 `setEnabled(True)`（默认可用）并勾选 `_comic_direction` / `_comic_layout`；`:623-643` `_set_comic_direction` / `_set_comic_layout` 先改 `self._comic_direction` / `self._comic_layout` 并 `_persist_reader_preferences()`，随后因 `self._comic_webtoon` 为真直接 `return`，不重排当前 Webtoon 视图。证据：Webtoon 模式下打开「选项」菜单同时勾选「左 → 右」与「单页」，用户切换成「右 → 左」或「双页」后菜单勾选态改变、设置落盘，但屏幕仍是同一纵向单列。影响：控件勾选态与所见画面矛盾；且这些字段正是 **N-03 `reader_profiles` 要持久化的覆盖字段**（方向、布局、缩放、沉浸等），语义不定会污染按系列 / 条目保存的配置模型。**口径已由维护者于 2026-12-23 拍板，且目标规则已先行写入 `DECISIONS.md` §5 第 49 条与 `DESIGN_SYSTEM.md` §7（带「阶段 9B-5 待落地」注记）**：Webtoon 激活时禁用 `direction`（方向组）与 `layout`（页型组）全部 action（保持其 `checked` 勾选值反映已保存的分页偏好，不被点击或键盘触发误写），用 `EndfieldMenu` 已支持的三语禁用原因 tooltip 说明「连续纵向滚动固定单列，方向与页型在切回分页后生效」，切回分页（退出 Webtoon）时 action 恢复可用并按保存的方向 / 页型偏好正确作用于画面；`fit`（高度 / 宽度 / 原图在 Webtoon 下仍有效）与 Webtoon 开关自身保持可用。若新增禁用原因 locale key，须三语同步并同步更新 2,027 基线相关当前文档。验收（先写失败测试）：三语下 Webtoon 激活时方向 / 页型 action `isEnabled() == False`、checked 与进入 Webtoon 前的分页偏好一致、禁用原因 tooltip 非空且为三语文本；尝试触发禁用 action 后设置与勾选值不变；切回分页后方向与页型 action 恢复可用、画面正确反映分页偏好；`fit` 与 Webtoon 开关行为不变；实现完成后去除 `DECISIONS.md` / `DESIGN_SYSTEM.md` 中 RV-31 的「待落地」注记。
- **RV-32（P1，文本裁切）英文 Webtoon 底部提示在 960×640 临界点被裁**：`ui/reader_comic_view.py:484-489` `_update_comic_hint_visibility` 写死 `narrow = 0 < root.width() < 960` 隐藏 `_comic_hint_label`（`ui/reader_dialog.py:419-420`）。证据：`audit_layout` 实测 en × default / dark 的 **Webtoon** 在 **960×640** 报 `label-clipped`（提示需要宽 **291 px** > 可用宽 **277 px**，文本为 `Scroll with wheel / ← → jump pages / Esc closes`）；880×620（提示已隐藏）与 1100×800 为 0 finding，zh / ja 与分页模式未报。根因是 `< 960` 在恰好 960 px 不触发隐藏，而 N-02 的 880×620 测试没有覆盖 960 临界点。**口径已由维护者于 2026-12-23 拍板，且目标规则已先行写入 `DESIGN_SYSTEM.md` §7（带「阶段 9B-6 待落地」注记，替代原 `< 960 px` 硬阈值）**：废弃单一 `< 960` 硬阈值，按控制行实际剩余宽度计算——测量同行可见控件最小总宽与 `_comic_hint_label` 的 `sizeHint().width()`（或 `fontMetrics` 文本宽），剩余宽度足够则完整显示，略紧（完整放不下、但省略后仍可辨识且预留合理最小可读宽，如 ≥ 120 px 且不少于原文约三分之一）时右侧省略（`ElideRight`，如使用 `ElidedLabel` 或重设文本前自行做省略并设固定文本的策略，需确保 `label-clipped` 审计不误报：若 `audit_layout` 对固定省略文本仍判超宽，使用项目既有 `ElidedLabel` 并重写 `minimumSizeHint` / `sizeHint` 或在 paint 内自绘省略并确保文本不溢出 label 框）并设完整 tooltip / `accessibleDescription`，剩余宽度不足以可读显示时隐藏；控制行布局与提示尺寸策略不得引发震荡。实现完成后去除 `DESIGN_SYSTEM.md` 与本地 `HANDOFF.md` 中 RV-32 的「待落地」注记。验收（先写失败测试）：补 880 / 959 / 960 / 1024 四档 × 分页 / Webtoon × 三语 × default / dark 离屏 `audit_layout` 0 finding，960×640 en Webtoon 不再 `label-clipped`；走省略分支时断言 `Qt.ElideRight` 且 tooltip / `accessibleDescription` 含完整原文、label 无 `wordWrap` 折行溢出；`880×620` 原两个最小控制行测试保持通过。
- **RV-33（P1，最小尺寸 / 裁切）看图器 640×420 最小窗口画布最小高溢出、底边图像被裁**：`ui/image_viewer.py:259` `setMinimumSize(640, 420)`，但子画布 `ui/image_canvas.py:50` 设 `setMinimumSize(560, 380)`；`image_viewer.py:311-318` 的 `imageStage` 还要给底部独立停靠缩放栏让位（N-01 拍板「底部缩放条为画布下方独立实色停靠栏，不悬浮、不遮挡图片」）。证据：640×420 下舞台 `imageStage` 实际高仅 **362 px**，画布最小高 **380 px** 溢出 **18 px**，三语 `audit_layout` 均报 `[child-overflow] ImageViewCanvas ... 640x380 overflows imageStage 640x362 by 18px`；实测 1200×700 图底边 12 px 留白被裁成 0，瘦高图底边像素也越界被裁约 6 px。800×480 与 1120×680 为 0 finding。该画布将被 **2A · N-10 多图对比**直接复用（并排 2–4 格时每格最小宽远小于 560 px），不修会把溢出复制进 N-10。修法：分离「窗口最小尺寸」与「可复用画布组件最小尺寸」——`ImageViewCanvas` 固有最小尺寸下调（如 `160×120` 或按组件角色参数化），`ImageViewerDialog` 自身最小窗口高度若需保证最小可用舞台（如 360 px 舞台 + 缩放栏 + 边距）则按布局实际最小高度核算后设定（保持 640×420 若调整画布最小高即可容纳，或同步上调窗口最小高并在文档注明新最小尺寸）；同时核对 `_fit_zoom` 与 `paintEvent` 居中 / 平移夹取，确保窗口处于最小尺寸时适应缩放图像完整可见、缩放栏不盖图。验收（先写失败测试）：640×420（或调整后的窗口最小尺寸，若调整须在测试与文档一致注明）、800×480、1120×680、1280×800 三语 × default / dark `audit_layout` 0 `child-overflow`；像素断言 1200×700 测试图适应窗口后底边 12 px 留白完整保留（上下留白对称误差 ≤ 1–2 px）；N-01 既有 `tests/test_image_viewer.py` 缩放栏独立停靠与快捷键断言全部通过。**本项必须先于 N-10 完成。**
- **RV-34（P2，边界可读性）白底漫画页 / 白图在浅色纸面融边，缺少 1 px `rule` 描边**：`ui/image_canvas.py:224-240` 只 `drawPixmap` 不画边框；`ui/reader_comic_webtoon.py:138-146` 的 `rule` 描边只画给未加载 / 损坏占位 `rect`，有图分支 `continue` 跳过描边；`ui/reader_comic_view.py:274-286` 分页 `QScrollArea` 为 `NoFrame` 且 `_page_label` 无描边。证据：纯白页 `#FFFFFF` 对浅色纸面 `#F3F1EA` 的对比度仅 **1.13:1**，三处白页 / 白图外缘几乎与背景融为一体（视觉边界缺失，不应用阴影解决，按扁平系统用 1 px 线框）。修法：三处画完图后沿**实际图像绘制矩形**画 1 px `rule` token 线（使用 `paint_kit.widget_token(widget, "rule")` 或 `token_color("rule", widget_theme(widget))` 保证随控件深浅主题取色）：① `ImageViewCanvas.paintEvent` 在 `drawPixmap` 后沿 `(left, top, width, height)` 目标矩形画外框（可提供 `bordered: bool = True` 属性，便于 N-10 叠加滑块等特殊模式按需关闭内框）；② `ComicWebtoonCanvas.paintEvent` 在有图分支沿 `QRectF(x, y, target.width(), target.height())` 画外框——**不要画在 `page_rect` 槽位框上**（实测槽位宽可达 870 px，而 `fit="height"` 窄页目标宽仅约 405 px，画槽位会把描边画到两侧空白背景上）；③ 分页 `_page_label` 保持 `_page_label.pixmap()` 返回尺寸与内容的兼容契约不变（`HANDOFF` 已声明该契约），通过给 `_page_label` 外层包一层自绘边框容器或子类化 `paintEvent`（先 `super().paintEvent` 再沿实际居中后的 `pixmap()` 绘制矩形描边）实现，不改 pixmap 像素与布局尺寸语义。验收（先写失败测试）：白图在浅色 default 下四边 1 px 像素为 `rule` token 色、内部像素仍为 `#FFFFFF`，深色 dark 下为 dark `rule` 色且随主题切换更新；`_page_label.pixmap().size()` 与既有测试期望完全一致；Webtoon `fit="height"` 窄页描边紧贴 405 px 图像外缘而非 870 px 槽位外缘；重拍白页浅 / 深截图存档 `.local`。
- **RV-35（P2，排版 / 孤字）空态「已配置的目录」长路径末行只剩单字**：`ui/main_window_chrome.py:678-682` `_empty_roots` 使用普通 `QLabel` + 居中 `AlignHCenter` + `setWordWrap(True)` + `setMaximumWidth(600)`。证据：有目录但当前分类为空（如「游戏」分类）时，长 Windows 路径按任意字符断词折行，最后一行只剩一个孤立字符（截图审计目视确认），观感零碎。修法：优先复用项目已有的 `ui/endfield_widgets.py:1334` `ElidedLabel`（`ElideMiddle` 中间省略，内部 `setWordWrap(False)`，且 `text()` 仍返回完整源字符串），多行多目录场景为每个目录使用一个 `ElidedLabel` 或汇总后单行 / 限高省略；完整路径（列表）写入 `setToolTip` 与 `setAccessibleDescription` 保证可读可达。若希望多目录全部可见，备选按路径分隔符断行（不在目录名中间断词）并限制最大行数 + 完整 tooltip。实施时同步检查 `_empty_roots` 的赋值 / 可见性代码与引用 `wordWrap()` / 折行高度的测试。验收（先写失败测试）：长路径（含中文目录名与深盘符路径）三语 × 1120×680 / 1280×800 下末行无单字孤行、标签宽度 ≤ 容器可用宽（过 RV-26 空态 / 滚动宽度守卫），`text()` 与 tooltip / `accessibleDescription` 含完整路径，`test_phase3_ui.py` 与主窗口空态相关测试通过；核对 `docs/screenshots/` 5 张发布图非空态像素不受影响（若有变化按原生 150% 重拍规则处理）。
- **RV-36（门禁，守卫补齐）阅读器 / 看图器等布局审计与 Webtoon 像素、缓存守卫存在结构性盲区**：本轮 P0 能在「全量 1238 passed + 交付截图存在」下漏出，根因是门禁覆盖断裂：① `tests/ui_layout_audit.py:860-935` `dialog_factories` 与 `:938-962` `AUDIT_DIALOG_NAMES` 仅 23 个工具对话框，**不含 `ReaderDialog`、`ImageViewerDialog`、`PlayerDialog`、`CommandPaletteDialog`**；`tests/test_ui_layout_audit.py:290` `test_dialog_layout_audit_across_languages_and_sizes` 只参数化 `AUDIT_DIALOG_NAMES`；`scripts/ui_layout_smoke.py:283-290` 默认 `args.dialogs = list(AUDIT_DIALOG_NAMES)`，且使用 `AUDIT_DIALOG_SIZES = ((1000, 820), (860, 640), (1240, 960))`，既测不到 960×640 临界点，也测不到看图器 640×420 最小窗口（虽有 `max(minimumWidth, ...)` 夹取，仍不覆盖非沉浸 / Webtoon 特定组合）。② `scripts/ui_audit_shots.py` 全文 **0 次调用 `audit_layout`**，`shot()` 仅 `widget.grab().save(...)`；其 `reader` 段（:446-462）只拍默认沉浸分页 `reader_comic` 与文本，不含非沉浸、Webtoon，也不拍 `ImageViewerDialog`；夹具图 `_make_image` 为渐变底 + 单圆 + 底条（:65-83），不足以暴露局部裁切方向。③ Webtoon 行为测试用纯色图 + `loaded_indices()` / 缓存字典大小断言，掩盖绘制矩形、解码抖动和字节占用（RV-27–RV-29）。修法（工程分工，避免与 9B / 9C 单项测试重复）：各功能项先落地各自的失败→转绿回归测试；本项负责**固化覆盖矩阵与门禁接线**——① 将 `ReaderDialog`（至少默认沉浸分页 + 非沉浸分页代表态）与 `ImageViewerDialog` 纳入 `dialog_factories` / `AUDIT_DIALOG_NAMES`（或扩展 `ui_layout_smoke.py` 支持场景名参数），使原生 `scripts/ui_layout_smoke.py` 默认能跑到阅读器与看图器；`PlayerDialog`（强制深色）与 `CommandPaletteDialog`（弹出式）评估以专用场景加入或写专属离屏 `audit_layout` 测试并说明为何不入通用尺寸矩阵；② 在 `tests/ui_layout_audit.py` / `tests/test_ui_layout_audit.py` 新增专门的阅读器矩阵测试（分页 / Webtoon × 标准 / 沉浸 × 三语 × default / dark × `880×620 / 959×640 / 960×640 / 1024×640 / 1100×800`）与看图器矩阵测试（含 `640×420 / 800×480 / 1120×680`），不采用无限膨胀单一 `AUDIT_DIALOG_SIZES` 拖慢全部 23 个对话框的做法；③ `scripts/ui_audit_shots.py` 的 `shot()` 同步执行 `audit_layout(widget)` 并把 finding 数写入日志 / 汇总（提供 `--strict-audit` 或默认非零退出选项供门禁调用），补充非沉浸分页、Webtoon（宽图 / 窄图）、看图器固定场景，并为 Webtoon 增加四象限 / 白页混合测试页使裁切与融边肉眼可见；④ 确认 RV-27 四象限像素、RV-28 静置 0 解码增量、RV-29 `sizeInBytes()` 预算断言已在默认全量 pytest 中执行（不放进需手工开关的脚本）。验收：注入 `drawImage(QPointF...)`、`< 960` 硬阈值、`ImageViewCanvas` 最小高 380 等历史缺陷变体时，对应新门禁测试必失败；恢复后全量与定向 0 finding；原生 `ui_layout_smoke.py` 扩展后记录新的「每档布局数 × 3 档缩放」实际数字（不沿用旧 522 / 1,566 数字）；在维护者允许的窗口完成真实 Windows 100 / 125 / 150% 冒烟。
- **RV-37（门禁，文档事实防漂移）当前 schema / 翻译键同步清单漏项与自动校验缺失**：本轮检查发现 `CONTRIBUTING.md:34-35` 写「当前数据库 schema **v24**、当前各 **2,009 keys**」（实际 v25 / 2,027），`docs/DESIGN_SYSTEM.md:44` 写「当前各 **2,009 keys**」（`docs/README.md` 同步表已列 `DESIGN_SYSTEM §5` 但 N-02 漏同步），根因是 `docs/README.md:33,37` 的 schema 与翻译键「需要同步的位置」清单漏列了 `CONTRIBUTING.md`（schema 清单也未列 `ROADMAP「当前状态」`），且 `check_release.py` 只校验版本号字符串，不校验 schema / 键数。**已随 9A 本次完成的部分**：修正上述当前口径为 v25 / 2,027，补齐 `docs/README.md` 同步清单，并把 ROADMAP 内 N-03 / N-04 / N-05 / N-12 规格段残留的「建议新增表 / 列并迁移到 v25」改为复用已落地表结构（同时撤销 N-05 与一次性迁移冲突的 `smart_collections` 新表备选，标出 N-04 会话内撤销与 `DESIGN_SYSTEM.md` §7.5 撤销白名单的前置约定）。**本项剩余待办**：① 在 `scripts/check_release.py`（或由其调用的独立纯函数 + 单测）加入轻量「当前事实」校验：从 `database` 迁移列表 / 最新版本常量与 `locales/{zh_CN,en,ja}.json` 实际键集合读取权威值，校验 `CONTRIBUTING.md`「当前数据库 schema / 当前各 N keys」、`DESIGN_SYSTEM.md` §5「当前各 N keys」与 `ROADMAP.md`「当前状态」首条基线行中的对应数字一致；校验规则**只锚定带「当前」或指定标记的口径句**，并在测试中明确豁免 `ROADMAP_HISTORY.md`、`CHANGELOG.md` 历史条目、`JAPANESE_UI_TERMINOLOGY.md` 已注明口径段和带日期的历史完成记录，防止逼人往历史记录里改数字；② 在 `docs/README.md` §4 维护约定补一句「修改数据库迁移或 locale key 集合的提交必须通过当前事实校验」；③ 校验锚点可一并覆盖 `ARCHITECTURE.md` §7（已核对当前为 v25 / v13、2,027 keys、N-02 基线 1238 passed，现状无需改数字，纳入自动校验防止后续掉队）。验收：单测用临时目录副本把当前 schema 或键数改错时校验失败、保留历史段落中的 v24 / 2,009 时不误报；仓库当前状态 `check_release.py` 通过，CI 无需新增依赖或联网。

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
