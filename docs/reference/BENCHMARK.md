# 基准记录

所有基准均使用临时 home 与合成数据，不读取真实媒体、不接触真实安装。服务层 / SQLite 数字不包含 Qt 模型刷新、卡片绘制、缩略图解码或真实磁盘 I/O；Qt 侧数字单独记录在下方「UI / 交互测量」一节（离屏 Qt + 合成数据），同样不代表真实馆藏、真实磁盘或真实显示器上的性能。

环境：Windows 11 AMD64（32 逻辑处理器）、项目 `.venv` Python 3.14.6。脚本：`scripts/benchmark_large_library.py`、`benchmark_v1168.py`、`benchmark_v1170.py`、`benchmark_v1170_large.py`、`benchmark_ui.py`。

> 说明：下文各节的环境是**该次基准采集时**的记录（当时 `.venv` 解释器为 Python 3.14.6）；开发机 `.venv` 当前解释器为 3.14.11，历史记录不改写，新增基准另起小节注明环境。

## UI / 交互测量（PF-6，2026-12-21 基线）

脚本：`scripts/benchmark_ui.py --items 50000 --repeat 2 --startup-samples 3 --cover-count 48 --output <local-evidence>\ui_bench\benchmark_ui_50000.json`；原始 JSON 与日志保留在 `<local-evidence>/ui_bench/`（不提交）。环境：Windows 11 AMD64（32 逻辑处理器）、Python 3.14.6、PySide6 6.11.0、Qt `offscreen`、缩放 1.0、主题 `default`、语言 `zh_CN`。

数据：临时 home 中真实落盘 50,000 个顶层文件夹（游戏 / 番剧 / 视频 / 图片 / 音声各 10,000，每个含 1 个小文件，标题 `作品 00001`–`作品 10000`），每 100 条标记 1 条收藏；首次扫描由真实服务层完成（`scan_indexed = 50000`）。启动采样使用同一已扫描 home，子进程在首帧前禁用自动扫描启动，只测启动 / 构造 / 渲染；卡片绘制使用 48 张 560×420 JPEG 封面；缩略图使用独立 24 张 560×420 JPEG；图片查看器使用 4 张 640×420 PNG。`冷` = 本次运行首次子进程启动（未强制清空 OS 文件缓存）；`热` = 后续子进程 / 缓存命中。

| 指标 | 基线 | 说明 |
|---|---:|---|
| 写入合成文件 | 63.48 s | 50,000 个文件夹 + 小文件，仅测试准备 |
| 首次扫描 | 16.29 s | 真实服务层，50,000 条 |
| 冷启动到首帧 | 4.34 s | 首个探针子进程墙钟（Python + PySide6 导入约 0.94 s，bootstrap 0.12 s，主窗口构造 2.45 s，show→首帧 0.22 s） |
| 热启动到首帧 | 2.97 s（中位 3.13 s） | 后续探针子进程，3 次采样取最快 / 中位 |
| 进程内 bootstrap | 0.20 s | 已扫描库 |
| 主窗口构造 | 1.72 s | 含首次 `_reload_items`、5 万条列表查询与模型填充 |
| show 到首帧（进程内） | 0.71 s | 含 40 ms 事件循环 settle |
| 5 万条模型重置 | 199.5 ms（中位 321.5 ms） | `LibraryListModel.set_items` + 事件处理 |
| 5 万条筛选提交（空查询） | 2.48 s | `_reload_items`：列表查询、徽标、统计、模型重置、选中行 |
| 输入到结果（p95，5 次按键） | 2.91 s（p50 2.53 s） | 输入「作品 00」每个前缀同步刷新，结果 4,995 行；当前每次按键都在 GUI 线程重建 |
| 卡片 paint（冷缓存） | 0.92 ms / 张 | 48 张卡片，228×114 封面区，未命中只画占位并排队 |
| 卡片 paint（热缓存） | 0.68 ms / 张 | 封面解码进内存缓存后 |
| 缩略图生成（冷） | 10.03 ms / 张（24 张合计 240.8 ms） | 560×420 JPEG → 480×270 缓存 |
| 缩略图读取（热） | 0.81 ms / 张 | 命中缩略图文件 |
| 图片查看器打开 | 11.62 ms | 4 张 640×420 PNG |
| 图片查看器翻页 | 4.08 ms / 次 | 8 次翻页中位数（含同步邻图预解码） |
| 窗口就绪后内存 | RSS 401.1 MB / 峰值 412.9 MB | 含 5 万条模型 |
| 绘制与查看后内存 | RSS 412.0 MB / 峰值 421.2 MB | 封面缓存 52 项约 5.12 MiB；缩略图缓存 24 文件约 0.105 MB |

基线时尚未实现的能力在 JSON 中明确记为不可用：紧凑列表切换（工作项 C，阶段 4）、漫画沉浸翻页（工作项 G4，阶段 5）。后续工作包（PF-2 / PF-3 / P1-2 / UI / 阅读器）先记录同脚本改前数字，再以相同参数验收改后结果。

CI 快速回归使用 `--quick --check-budgets`（300 条、重复 3 次、启动采样 2 次、12 张卡片），预算为宽松退化阈值而非目标，超过即失败：

| 指标 | quick 预算 |
|---|---:|
| 冷启动到首帧 | 15,000 ms |
| 热启动到首帧 | 10,000 ms |
| bootstrap | 3,000 ms |
| 主窗口构造 | 6,000 ms |
| show 到首帧 | 3,000 ms |
| 模型重置 | 500 ms |
| 筛选提交 | 5,000 ms |
| 输入到结果 p95 | 1,500 ms |
| 卡片 paint 冷 / 热 | 25 ms / 25 ms |
| 缩略图冷 / 热 | 800 ms / 50 ms |
| 图片查看器翻页 | 500 ms |
| 漫画分页翻页（N-18） | 3,000 ms |
| Webtoon 跳页（N-18） | 3,000 ms |
| 搜索预览打开（N-18） | 1,500 ms |
| 搜索预览切换结果（N-18） | 1,000 ms |
| 多图对比打开（含解码，N-18） | 5,000 ms |
| 多图对比模式切换（N-18） | 2,000 ms |
| 卡片 ↔ 紧凑列表切换 | 500 ms |
| 紧凑表头排序主线程最长切片 | 500 ms |
| 紧凑视图筛选主线程最长切片 | 500 ms |

`--check-budgets` 同时做缺项判定：预算表里的任一指标在 JSON 中没有数值时记入 `budgets_missing`，`budgets_ok=false` 并退出码 1（不会把缺项静默当成通过）。

### N-18 基准缺口补齐（quick 与 5,000 条中档，2026-12-25）

脚本：`scripts/benchmark_ui.py --quick --check-budgets --output <local-evidence>\v1.17.2\n18\quick_ui_n18.json`（300 条、重复 3、启动采样 2、12 张卡片）与 `scripts/benchmark_ui.py --mid --check-budgets --output <local-evidence>\v1.17.2\n18\mid_5000_n18.json`（5,000 条、重复 2、启动采样 2、24 张卡片；进程总耗时 45.57 s）；原始 JSON 与日志保留在 `<local-evidence>/v1.17.2/n18/`（不提交）。环境：Windows 11 AMD64（32 逻辑处理器）、`.venv` Python 3.14.11、PySide6 6.11.0、Qt `offscreen`、缩放 1.0、主题 `default`、语言 `zh_CN`。`not_available.comic_page_turn_ms` 占位已移除，漫画翻页改为真实 CBZ 夹具测量（12 页 760×1100 PNG）；搜索预览使用 6 条合成命中结果（`PreviewData`），对比视图使用 4 张 640×420 PNG。`--mid` 与 `--quick` / 全量 50k 分开记录，互不复用档位默认值。

| 指标 | quick 300 条 | 5,000 条中档 | 说明 |
|---|---:|---:|---|
| 冷启动到首帧 | 2,154.5 ms | 3,863.6 ms | 首个探针子进程墙钟 |
| 热启动到首帧 | 2,069.6 ms | 3,174.4 ms | 后续探针子进程取最快 |
| 主窗口构造 | 499.4 ms | 734.9 ms | 含首次目录查询与列表装载 |
| 模型重置 | 6.7 ms | 47.4 ms | `LibraryListModel.set_items` |
| 筛选提交（空查询） | 88.1 ms | 156.5 ms | `_reload_items` 全流程 |
| 输入到结果 p95 | 126.2 ms | 776.6 ms | 输入「作品 00」逐前缀，中档含异步查询 |
| 卡片 paint 冷 / 热 | 0.585 / 0.434 ms | 1.335 / 0.876 ms | 单张卡片均值 |
| 缩略图冷 / 热 | 7.836 / 0.618 ms | 12.859 / 1.113 ms | 560×420 JPEG → 缓存 |
| 图片查看器翻页 | 1.685 ms | 3.081 ms | 4 张 PNG 中位 |
| 分页漫画翻页（`comic_page_turn_ms`） | 13.929 ms | 25.851 ms | 6 / 4 次翻页中位，含后台解码与缩放等待 |
| Webtoon 跳页（`comic_webtoon_jump_ms`） | 6.456 ms | 12.655 ms | 跳至目标页并等待解码完成（缓存 / 懒加载） |
| 搜索预览打开（`search_preview_open_ms`） | 12.929 ms | 37.696 ms | 构造 + 首次渲染 + 显示 |
| 搜索预览切换结果（`search_preview_switch_ms`） | 1.247 ms | 3.128 ms | `set_result` 切换另一条命中并高亮 |
| 多图对比打开（`image_compare_open_ms`） | 42.223 ms | 95.749 ms | 4 图构造 + 显示 + 等 4 张解码完成 |
| 多图对比模式切换（`image_compare_switch_ms`） | 1.995 ms | 4.742 ms | 并排 / 叠加 / 差异循环切换中位 |
| 内存（绘制与各视图测量后 RSS） | 见 JSON `memory_after` | 见 JSON `memory_after` | 仅本次进程读数，不作真机结论 |

两次运行均 `budgets_ok=true`、`budgets_missing=[]`；JSON 记录 `profile`（`quick` / `mid` / `full`）、环境（平台、CPU、Python、PySide6、Qt 平台、缩放、时间戳）、`repeat` 与各测量样本数。以上均为合成数据 + 离屏 Qt 的趋势读数，不外推真实馆藏、真实磁盘或真实显示器的性能结论。

### 阶段 2 改后（P1-2 / P1-3 / PF-1 / PF-2 / PF-3 / PF-4，2026-12-21）

脚本参数与基线相同：`scripts/benchmark_ui.py --items 50000 --repeat 2 --startup-samples 3 --cover-count 48 --output <local-evidence>\ui_bench\benchmark_ui_50000_stage2.json`；原始 JSON 与日志 `<local-evidence>/ui_bench/stage2_50000.log`（不提交）。环境：同机 Windows 11 AMD64、32 逻辑处理器、Python 3.14.6、PySide6 6.11.0、Qt `offscreen`、缩放 1.0。**本次运行准备阶段明显更慢**（写入合成文件 88.98 s vs 基线 63.48 s，约慢 40%），因此把扫描 / 卡片 paint 的小幅变化结合环境波动看待，不据此宣称单点提速或回归。阶段 2 后基准脚本等待异步查询稳定，并新增输入事件阻塞、输入到结果分布、主线程应用切片、徽标 / Qt 模型刷新、加载更多与启动分段指标；`search_result_*` 默认只统计首屏结果，不包含加载更多。

| 指标 | 基线（改前） | 阶段 2（改后） | 说明 |
|---|---:|---:|---|
| 写入合成文件 | 63.48 s | 88.98 s | 仅测试准备；本次环境同步偏慢 |
| 首次扫描 | 16.29 s | 24.58 s | 50,000 条走批量搜索索引写入；环境偏慢约 40% |
| 冷启动到首帧 | 4.34 s | 2.97 s | 首个探针子进程墙钟 |
| 热启动到首帧 | 2.97 s（中位 3.13 s） | 2.47 s（中位 2.50 s） | 后续探针子进程，3 次取最快 / 中位 |
| 启动分段（冷，探针） | — | process→bootstrap 0.259 s；bootstrap→window 0.857 s；window→shown 0.058 s；shown→first_frame 0.022 s；合计 1.197 s | 进程→首帧分段计时；热启动中位对应 0.248 / 0.823 / 0.052 / 0.021 s，合计 1.144 s |
| bootstrap（首次 / 进程内二次） | 0.20 s / — | 0.326 s / 0.049 s | 本次环境首次 bootstrap 偏慢；二次短连接快速路径 |
| 主窗口构造 | 1.72 s | 0.93 s | 大库不再在构造时同步装载 5 万条，目录查询延后异步执行 |
| show 到首帧（进程内） | 0.71 s | 0.28 s | 含 40 ms settle；首帧后后台任务启动延时 169 ms（50 ms 定时器 + 事件循环排队） |
| 5 万条模型重置 | 199.5 ms（中位 321.5 ms） | 179.2 ms（中位 185.6 ms） | 直接 `set_items(50000)` 的原始模型成本，仍是 5 万条上限参考 |
| 5 万条筛选提交（空查询） | 2.48 s，结果 50,000 行 | 233.3 ms，首屏 300 / 总数 50,000 行 | 主线程发起调用 0.46 ms；异步查询 + 应用总耗时 |
| 输入阻塞 p50 / p95（5 次按键） | 2.53 s / 2.91 s | 1.84 ms / 3.51 ms | 输入事件处理器（`setText` + 立即事件处理）主线程耗时 |
| 输入到首屏结果 p50 / p95 / 最大 | —（同步路径同上） | 469.5 ms / 2,082.3 ms / 2,082.3 ms | 10 个前缀样本；最慢样本来自 1–2 字 `LIKE` 回退，后台查询字段 p50 399.5 ms；结果首屏 300 / 匹配总数 4,995 |
| 主线程最长应用切片（异步等待期间） | — | 108.9 ms | 筛选等待内 67.7 ms；结果应用、模型重置与绘制事件处理；不阻塞输入 |
| 徽标查询（冷 / revision 缓存 / 当前页应用） | 每次查询重读 | 27.35 ms / 0.008 ms / 0.088 ms | 内置图片合集 / 混合合集徽标集合按 revision 缓存 |
| Qt 模型刷新（`set_items` 中位） | 计入同步总耗时 | 0.24 ms（筛选 0.40 ms） | 每页 300 行；不含查询与 SQL |
| 加载更多（单页追加） | 不适用（无分页） | 1,785.8 ms，追加 300 行 | 延迟统计默认不含加载更多（JSON `search_load_more_included = false`）；单独测量一页 |
| 卡片 paint（冷 / 热） | 0.92 / 0.68 ms | 1.264 / 1.046 ms | 48 张卡片；DPR 路径与本次较慢环境；仍远低于 25 ms quick 预算 |
| 缩略图生成（冷） | 10.03 ms / 张（24 张合计 240.8 ms） | 12.70 ms / 张（合计 308.3 ms） | singleflight 保护同一目标并发 |
| 缩略图读取（热） | 0.81 ms / 张 | 0.883 ms / 张 | 命中缩略图文件 |
| 图片查看器打开 / 翻页 | 11.62 ms / 4.08 ms | 17.58 ms / 3.64 ms | 翻页为 8 次中位数 |
| 窗口就绪后内存 | RSS 401.1 MB / 峰值 412.9 MB | RSS 254.5 MB / 峰值 258.7 MB | 异步分页仅保留当前页模型，内存显著下降 |
| 绘制与查看后内存 | RSS 412.0 MB / 峰值 421.2 MB | RSS 264.3 MB / 峰值 273.5 MB | 封面缓存 54 项约 5.305 MiB（基线 52 项 5.12 MiB）；缩略图 24 文件约 0.105 MB |

结论（仅限合成路径）：5 万条馆藏下输入事件主线程阻塞降至毫秒级（p95 3.51 ms），筛选提交从 2.48 s 降至 233 ms，启动与主窗口构造明显缩短，分页使窗口内存下降约 147 MB；首屏结果已分页（300 行）且默认指标不含加载更多。短词（1–2 字）仍走 `LIKE` 回退，使输入到结果 p95 达 2.08 s（仍在后台线程执行），列为阶段 7 P2-2 的优化依据；主线程单次结果应用 / 绘制切片最高约 109 ms，后续 C 紧凑列表与 P2-2 可继续压缩。

### 阶段 4 紧凑列表复测（工作项 C，2026-12-22）

脚本在阶段 2 基础上新增紧凑列表切换 / 表头排序 / 紧凑筛选指标，参数与基线相同：`scripts/benchmark_ui.py --items 50000 --repeat 2 --startup-samples 3 --cover-count 48 --output <local-evidence>\ui_bench\benchmark_ui_50000_stage4.json`；原始 JSON 保留在 `<local-evidence>/ui_bench/`（不提交）。环境：同机 Windows 11 AMD64、32 逻辑处理器、Python 3.14.6、PySide6 6.11.0、Qt `offscreen`、缩放 1.0、主题 `default`、语言 `zh_CN`。本次写入合成文件 73.56 s、首次扫描 19.82 s（仍受磁盘环境波动影响），结果仅作为合成路径趋势证据。

| 指标 | 阶段 4 | 说明 |
|---|---:|---|
| 卡片 → 紧凑列表切换 | 25.0 ms | 两次重复中位；含视图偏好写入、选中 / 详情按 id 恢复、活动视图切换 |
| 紧凑列表 → 卡片切换 | 11.6 ms | 两次重复中位 |
| 紧凑表头排序（单次点击到结果可用） | 375.7 ms（主线程最长切片 98.8 ms） | 异步目录查询首屏 300 / 总数 50,000；点击后主线程只发起查询，应用结果切片不足 100 ms |
| 紧凑视图筛选（输入到首屏结果） | 1,158.1 ms（主线程最长切片 95.2 ms） | 查询「作品 00」含 160 ms 防抖与后台 SQLite 查询；不整表加载 5 万条，主线程不冻结 |
| 紧凑首屏行数 | 300 | 与卡片视图共用分页阈值 1,000 / 页大小 300 |

quick 300 条 `--quick --check-budgets` 通过（`<local-evidence>/ui_bench/benchmark_ui_quick_stage4.json`，`budgets_ok=true`；`compact_view_switch_ms = 23.2 ms`、`compact_sort_main_thread_max_ms = 71.3 ms`、`compact_filter_main_thread_max_ms = 85.5 ms`）。基线时“紧凑列表切换不可用”的记录已从 `not_available` 移除；漫画翻页（G4）已在阶段 5 实现，但尚未纳入基准脚本指标，JSON 中仍记为 `not_available`。

### 阶段 5 快速门禁复测（工作项 G1–G4 / PF-5，2026-12-22）

仅重跑 quick 档：`scripts/benchmark_ui.py --quick --check-budgets --output <local-evidence>\ui_bench\benchmark_ui_quick_stage5.json`（300 条、重复 3、启动采样 2、12 张卡片；同机、Qt `offscreen`、缩放 1.0、`zh_CN`）。`budgets_ok=true`，全部预算通过：`compact_view_switch_ms = 36.2 ms`、`compact_view_switch_back_ms = 13.4 ms`、`compact_sort_main_thread_max_ms = 87.7 ms`、`compact_filter_main_thread_max_ms = 24.3 ms`、`card_paint_cold / warm = 0.97 / 0.76 ms`、`image_viewer_open / flip = 5.2 / 3.3 ms`（异步解码后该指标只反映发起延迟，不代表实际解码完成时间）、`window_show_to_first_paint_ms = 248.7 ms`、`bootstrap_ms = 216.9 ms`、RSS 145.3 MB（峰值 153.5 MB）。阶段 5 未重跑 5 万条完整档；上表阶段 4 的 5 万条数据仍是最近一次完整复测。漫画异步翻页与沉浸布局的专项证据见 `<local-evidence>/stage5/comic_shots_1` / `comic_shots_1_5` 与 HANDOFF。

### 阶段 7 短词搜索（P2-2，2026-12-22）

`scripts/benchmark_search.py` 在临时库直接写入合成条目（每 100 条 1 条匹配「同人」、每 100 条另 1 条匹配「星灯」，查询「同人」、`include_text=False`），`rebuild()` 后对比 `search_entity_ids()`（短词索引）与 `LIKE` 回退，默认预算 150 ms（`--check-budget` 要求 indexed ≤ budget 且 matched > 0）：

| 合成条目数 | 短词索引 | `LIKE` | 加速 |
|---:|---:|---:|---:|
| 5,000 | 0.155 ms | 0.853 ms | 5.49× |
| 20,000 | 0.272 ms | 7.656 ms | 28.20× |
| 50,000 | 5.299 ms | 19.352 ms | 3.65× |

（2026-12-22 阶段 7 最终验证后单独复跑，`--runs 7`、`--check-budget` 三档均 `budget_ok=true`；原始 JSON 见 `<local-evidence>/stage7/search_bench_{5000,20000,50000}.json`。此前与全量 pytest 并发时的数字为 0.159 / 1.165、0.305 / 10.000、8.721 / 27.444 ms，趋势一致。）

测量为服务层 SQLite 单次查询耗时（同机、临时库、合成数据趋势），不含 UI 线程与异步分页；元数据与全文两路短词表、版本失效回退与混合查询由 `tests/test_short_search_index.py` 覆盖。

### 阶段 7 quick UI 门禁（2026-12-22）

`scripts/benchmark_ui.py --quick --check-budgets --output <local-evidence>/ui_bench/benchmark_ui_quick_stage7.json`（300 条、重复 3、Qt `offscreen`、`zh_CN`）：`budgets_ok=true`。关键指标：`startup_cold_to_first_frame_ms = 1850.8 ms`、`startup_warm_to_first_frame_ms = 1975.7 ms`、`bootstrap_ms = 163.0 ms`、`window_construct_ms = 615.2 ms`、`window_show_to_first_paint_ms = 166.6 ms`、`compact_view_switch_ms = 22.2 ms`（返回 10.3 ms）、`compact_sort_main_thread_max_ms = 77.2 ms`、`compact_filter_main_thread_max_ms = 31.0 ms`、`card_paint_cold / warm = 0.695 / 0.487 ms`、`thumbnail_cold / warm = 8.383 / 0.578 ms`、`search_result_p50 / p95 / max = 80.6 / 89.8 / 126.1 ms`、`catalog_main_thread_block_max_ms = 13.6 ms`。该 JSON 不含 RSS 字段（RSS 记录见阶段 4 / 5 完整档 JSON）。

## v1.17.0 合成大库（10k / 30k / 50k，2026-12-21）

脚本：`benchmark_v1170_large.py --sizes 10000,30000,50000 --repeat 2 --output-dir <local-evidence>\v1.17.0`；原始 JSON 保留为 `<local-evidence>/v1.17.0/bench_large_{10000,30000,50000,all}.json`。

数据：每档真实落盘 5 类顶层文件夹（游戏 / 番剧 / 视频 / 图片 / 音声，少量待整理占位），约 60% 条目含文本源（番剧 `story.txt` + `episode.srt`，音声 `notes.txt`），共 6,000 / 18,000 / 30,000 个文本源；扫描与全文索引均走真实服务；每 100 条标记 1 条收藏。列表查询项「雾港档案」在合成目录正文中不存在（0 命中，仅测路径耗时）；全文搜索另测 FTS5「雾港档案」与 `LIKE` 回退「雾港」。`--repeat 2` 的列表 / 热刷新 / 搜索取两次较快值。

| 场景 | 10,000 条 | 30,000 条 | 50,000 条 |
|---|---:|---:|---:|
| 写入合成文件 | 9.79 s | 30.81 s | 51.40 s |
| 首次扫描 | 2.46 s | 9.39 s | 16.49 s |
| 重复扫描 | 2.37 s | 9.56 s | 16.03 s |
| `list_items` 全量（按标题） | 0.2065 s | 0.5948 s | 0.9681 s |
| `list_items` 带查询 + 正文（0 命中） | 0.0184 s | 0.0268 s | 0.0351 s |
| `list_items` 仅收藏 | 0.0155 s | 0.0293 s | 0.0462 s |
| 全文索引冷构建（源 → 分片） | 10.35 s（6,000） | 33.30 s（18,000） | 59.58 s（30,000） |
| 全文索引热刷新（全部未变） | 2.48 s | 9.24 s | 16.99 s |
| 全文索引增量刷新（改 1 个 TXT） | 2.21 s | 9.57 s | 17.26 s |
| FTS5 查询「雾港档案」（limit 60） | 0.0062 s，10 命中 | 0.0067 s，30 命中 | 0.0071 s，50 命中 |
| 短词 `LIKE`「雾港」（limit 60） | 0.0106 s，10 命中 | 0.0234 s，30 命中 | 0.0328 s，50 命中 |
| 数据库体积（db + wal + shm） | 6.99 MB | 17.43 MB | 32.77 MB |
| 进程峰值 RSS | 133.7 MB | 217.0 MB | 302.6 MB |

结论（仅限合成路径）：5 万条 / 3 万文本源上列表全量约 0.97 s、查询路径约 0.03–0.05 s、FTS5 约 7 ms；短词 `LIKE` 随规模线性增长，明显慢于 FTS5；冷索引与热扫描主要耗时在逐源解析与 SQLite 事务，界面需继续依赖后台任务、进度与取消。内存与数据库体积读数仅来自临时合成数据。

### 阶段 2 服务层文本索引与大库列表（50,000 条，2026-12-21）

脚本：`scripts/benchmark_v1170_large.py --sizes 50000 --repeat 1 --output-dir <local-evidence>\ui_bench\stage2_text_50k_final2`；改前基线为同机 `<local-evidence>/v1.17.0/bench_large_50000.json`。同一 50,000 条 / 30,000 文本源合成库（60% 条目含 TXT/SRT：故事文本与字幕各一源），真实扫描与全文索引服务。阶段 2 改后准备数据 44.84 s（基线 51.40 s），绝对耗时仍会随机器负载波动，以下重点看同脚本前后量级。

| 场景 | 改前基线 | 阶段 2 改后 | 说明 |
|---|---:|---:|---|
| 首次扫描 | 16.49 s | 15.13 s | 新增项批量写入搜索索引 |
| 重复扫描（无变化） | 16.03 s | 3.65 s | 跳过未变化搜索索引写入与未变化目录封面探测 |
| `list_items` 全量（按标题） | 0.9681 s | 0.8896 s | 不慢于基线；全量保留 Python 排序 |
| `list_items` 带查询 + 正文（0 命中） | 0.0351 s | 0.0303 s | 精简计数 / 查询路径 |
| `list_items` 仅元数据查询（0 命中） | 0.0342 s | 0.0285 s | 同上 |
| `list_items` 仅收藏（500 条） | 0.0462 s | 0.0387 s | 同上 |
| `list_items` 仅可用（50,000 条） | 1.0617 s | 0.8991 s | 不慢于基线 |
| 全文索引冷构建（30,000 源） | 59.58 s | 35.24 s | 25 条一批、解析在写事务外、SAVEPOINT 隔离 |
| 全文索引热刷新（全部未变） | 16.99 s | 3.28 s | 目录 mtime 列表缓存 + 轻量发现投影 |
| 全文索引增量刷新（改 1 个 TXT） | 17.26 s | 3.56 s | `indexed=1` / `unchanged=29999`；约为冷索引的 1/10，与无变化热刷新接近，受发现 / 逐文件 stat 主导 |
| FTS5 查询「雾港档案」（50 命中） | 0.0071 s | 0.0090 s | 同量级（毫秒级）波动 |
| 短词 `LIKE`「雾港」（50 命中） | 0.0328 s | 0.0363 s | 同量级；短词优化仍属阶段 7 P2-2 |
| 数据库体积（db + wal + shm） | 32.77 MB | 26.06 MB | 批量写入减少中间膨胀 |
| 进程峰值 RSS | 302.6 MB | 369.8 MB | 索引 / 目录缓存占用上升，仅临时合成数据读数 |

结论（仅限合成路径）：无变化扫描由 16.03 s 降至 3.65 s，只改 1 个 TXT 的增量索引由 17.26 s 降至 3.56 s（冷索引 59.58 → 35.24 s）；热刷新与单源增量耗时接近，剩余成本来自 5 万条目发现与 3 万文件逐个 stat，而不是重解析或重写未变正文。列表查询全部不慢于基线；SQL 排序分页的完整 UI 路径数据见上一节。

> 注（1.17.3 I1）：上表「目录 mtime 列表缓存」为 2026-12-21 阶段 2 当时的实现说明；该仅根目录 mtime 的缓存无法感知嵌套目录新增 / 删除 / 重命名，1.17.3 已移除并改为每次刷新用 `walk_without_links()` 重新遍历目录树，同时继续按大小 / mtime / 终态跳过未变源，不重复提取正文（当前行为见 [ARCHITECTURE.md](../architecture/ARCHITECTURE.md)）。上述历史测量数字未重跑。

## 全文索引 1k 基准（2026-12-20）

`benchmark_v1170.py --items 1000 --repeat 3`：1,000 个番剧文件夹，每项 `story.txt`（约 800 字符）+ `episode.srt`，共 2,000 源；首次增量索引 2.2051 s，热刷新 0.2718 s，FTS5「雾港档案」5.2 ms（40 命中），短词 `LIKE`「雾港」20.6 ms（40 命中），`list_items(include_text=True)` 15.3 ms，清空索引 0.0991 s。分片按 1,600 字符 / 128 字符重叠；该短文本每源 1 个分片，不含大文件解析、EPUB 解压与真实磁盘 I/O。

## 列表与混合 / 图片路径（2026-12-19 / 20 复核）

- 馆藏列表（临时 SQLite，`sort="title"`）：10k 全量约 0.20 s；50k 全量约 0.96 s，带查询约 0.87 s（2026-12-20 复核；此前 12-19 为 0.91 s，同量级波动）。仍是 SQLite 服务层数字，不含模型重置与绘制。
- 混合合集 / 图片（30,000 个混合占位文件 / 200 个合集 + 6,000 张占位图片 / 25 个相册，`benchmark_v1168.py --mixed-files 30000 --images 6000 --folders 200 --repeat 3`）：v1.16.8 优化后首次扫描 1.3701 s、热扫描 1.0774 s、列合集 0.0897 s、图片根 0.0547 s、打开相册 0.0018 s；v1.17.0 复核为同量级或更快（首次 1.0742 s、热扫描 0.8680 s、列合集 0.0734 s、图片根 0.0513 s、相册 0.0016 s），未据此宣称 v1.17.0 额外提速。

## 复测建议

在目标机器与真实磁盘上用同一脚本复测，并额外记录 Qt 列表模型刷新、卡片绘制、缩略图与长文本 / EPUB 索引耗时；合成结果只用于观察趋势与回归。
