# 路线图与当前状态

## 当前状态（2026-12-22）

- 版本：**1.17.0**（2026-12-21 正式发布，未签名；仍为 GitHub Latest）；安装器、便携包与校验文件见 [v1.17.0 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.0)。当前源码已升至 **1.17.1**（候选，已本地提交 `5732ee6`，未 push / 未发布），发布准备中。
- 基线：数据库 schema **v24**、设置 schema **v13**、三语各 **2,009 keys**；173 个源文件（`ui/` 91 个）、119 个测试文件；阶段 7 基线（`0b92a03`）全量 **1155 passed / 4 skipped**、分支覆盖率 **85.19%**；当前 1.17.1 候选（已本地提交 `5732ee6`）全量 **1155 passed / 4 skipped**（453.65s），分支覆盖率 **85.16%**（173 files、41,572 statements / 36,592 covered、10,580 branches / 7,821 covered），13 个关键服务相对 `docs/coverage_baseline.json` 全部 +0.00（`docs/coverage_baseline.json` 保留阶段 7 基线）。
- 发布证据：`.local/v1.17.0/final-dist/` 保留已发布产物的原样副本；冻结自检、隔离安装验证、基准 JSON 与审计截图保留在 `.local/v1.17.0/`，不进入仓库。
- 分发状态：已发布 v1.17.0 未签名、无自动更新；**v1.17.1 决定不签名**（2026-12-22 维护者决定，构建 / 发布脚本不接入签名，发布不要求签名），继续未签名分发并在 Release 明示；第二台干净机器验证按维护者决定暂缓；`dist/` 仍保留 v1.16.8 / v1.16.5 旧资产。
- 提交状态：阶段 0（`9f9b947` / `8bab295`）、阶段 1（`2b01a95`）、阶段 2（`d35a6d3` / `18301bd`，状态同步 `dfa9f29`）、阶段 3（`c6f94f0`）、阶段 4（`5c0d339`）、阶段 5（`b373f8d`）与文档同步（`b29af88`）、阶段 6（`630d562` / `08c0588`）及**阶段 7（`0b92a03`）均已本地提交**；未 push、未打新 tag。
- 2026-12-22 UI 审计与阶段 7：按 endfield-ui + refactoring-ui（Workflow D）复核阶段 6 截图与源码，新增复审项 **RV-7 至 RV-17**（4 个 P0、5 个 P1、2 个 P2 与 1 项审计门禁）；新增待办 **P2-4「优化日语 UI 文本用字」**；阶段 7 重排为 7A（UI 可读性修复）→ 7B（P2-1 → P2-4）。当日已实施 7A 全部 RV-7–RV-17 与 7B 全部 P2-1–P2-4（含 `docs/JAPANESE_UI_TERMINOLOGY.md`），并完成本地验证：全量 **1155 passed / 4 skipped**（418.52s）、分支覆盖率 85.19% + 基线、真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟 1,566 项 0 finding、quick UI 预算通过、`docs/screenshots/` 5 张发布图全部以系统原生 150% 重拍；**已本地提交 `0b92a03`，未 push / 未升版本号**。维护者已接受 P2-4 歧义默认决定；下一版本号确定为 **1.17.1**，并进一步决定：**取消 RV-11**（撤回主操作收口，保留原按钮角色）、**确认执行并保留 RV-13**、**v1.17.1 不签名**（撤回工作树中的签名接入，继续未签名发布）、**第二台干净机器验证暂缓**。后续补齐（2026-12-22，已本地提交 `5732ee6`）：RV-11 已回退，版本号与发布文档升至 1.17.1；候选验证见下方记录，产物为未签名候选。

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

- 本节是唯一排期依据：整合原「下一阶段待办」「UI / 信息架构优化计划」「持续体验与阅读器工程计划」「性能工程补充」、交接文档的整体审阅建议、2026-12-21 复审发现（RV-1 至 RV-6）与 **2026-12-22 UI 审计（RV-7 至 RV-17）**。截至 2026-12-22，阶段 0–7 均已本地提交（阶段 7 为 `0b92a03`）；阶段 7 的实现与验证已完成，下一版本号确定为 **1.17.1**；维护者已确认取消 RV-11、保留 RV-13、v1.17.1 不签名，第二台干净机器验证暂缓。
- 编号沿用既有约定：`P1-n` / `P2-n`（确认的待办）、`UI-n`（UI / 信息架构工作包）、工作包 `A–G`、`PF-n`（性能包）；复审 / 审计发现用 `RV-n`（RV-1–RV-6 为 2026-12-21 复审；RV-7–RV-17 为 2026-12-22 UI 审计，已本地提交 `0b92a03`）。完成一项勾选或更新状态，并补充测试、基准或人工验收证据。
- 产品范围与边界以 [DECISIONS.md](DECISIONS.md) 为准，目标设计规则以 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) 第 7 节为准；与本规划冲突时先修订文档再动代码。版本号与发布日期由维护者在每次收口时决定。

### 前置约束（实施前冻结）

- **页面类型**：主窗口是控制台（馆藏 + 详情工作区）；设置与对话框是阅读页；不使用展示页的大字标效果。
- **变体卡**：`archive`；浅色暖纸与深色高对比；`signal` 仅做填充；切角只给可点击控件；信息密度偏紧凑；短促机械动效；主视觉来自馆藏网格与右侧详情，不新增装饰插画。
- **内容优先级**：当前视图的馆藏与详情 > 搜索 / 筛选 / 播放或阅读 > 继续与视图选项 > 低频工具。每屏只保留一个主操作；危险操作不与主操作竞争。
- **既有 token**：沿用字号 11 / 13 / 15 / 18 / 24 / 30 / 38 与 `SPACE_SCALE = {0,4,8,12,16,24,32}`；只使用现有 `ink / muted / attention / signal / trace` 等颜色；不使用 QSS，不引入新字体、圆角、投影、发光或装饰性渐变。
- **Endfield 约束**：切角只表示可点击；`signal` 只做填充；红色只用于删除；编号、日期、计数与快捷键都必须是真实数据；动效只回应操作或状态变化，并遵循减少动态效果。
- **规划基线**（2026-12-21，1120×680 离屏空库测量）：9 个一级导航与“馆藏分类”单组平铺；空库出现 22 个带文字按钮而空态内 0 个按钮；顶部有工具栏、筛选、元数据操作、结果信息 4 排；工具菜单 8 项平铺。目标不是单纯减少控件，而是每个保留项都有单一职责。
- **非目标**：本轮不更换视觉主题、不引入网页 / Tailwind、不新增数据模型；不把删除或批量移动加入卡片右键菜单；不改变现有只读、确认与数据库备份边界（PDF / DOCX 阅读见工作包 G）。

### 工作项索引与统一排期

**已完成（阶段 0–6，均已本地提交，未 push）**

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

### 阶段与批次

**阶段 0 · 修复复审发现并收口当前批次**

- 修复 RV-1、RV-2（见「复审发现」），补回归测试（懒页面字体断言、同布局兄弟控件重叠检查），并重拍 `docs/screenshots/metadata.png`。**已完成（2026-12-21）**：懒页构造后补 `polish_endfield(page)`；元数据对话框左列改为 `QScrollArea` + 固定底部状态 / 保存按钮；审计新增 `sibling-overlap` 并修复合集对话框在 1080×760 下被挤压重叠；补 `test_window.py` / `test_ui_typography.py` / `test_metadata_ui.py` / `test_ui_layout_audit.py` 回归测试；`metadata.png` 以 150% 重拍为 1680×1200。
- 把当前未提交工作拆成两个提交：① 性能代码 + 测试 + 文件地图 / 计数（含两个未跟踪新文件，不含交接文档），并带上 RV-1 / RV-2 修复、回归测试与重拍截图；② 规划文档（含本次整合）。提交前复跑全量测试、Ruff 与 mypy（已通过：1023 passed / 4 skipped、Ruff check / format、mypy 154 files）。**已完成（2026-12-21）**：获授权后本地提交 `9f9b947`（`perf: ... RV-1/RV-2 fixes`）与 `8bab295`（`docs: plan ...`），未推送、未打 tag。
- 退出：RV-1 / RV-2 关闭；工作树除本地忽略文件外干净。

**阶段 1 · 先量基线（PF-6）**

- 建 `scripts/benchmark_ui.py` 并记录改前基线（冷 / 热启动到首帧、主窗口构造、5 万条模型重置 / 筛选、卡片 paint、缩略图冷 / 热、输入到结果 p95、RSS 与封面缓存内存），结果写入 BENCHMARK 的“UI / 交互测量”一节；完整数据由维护者本机运行并留在 `.local/`。**已完成（2026-12-21）**：脚本、`tests/test_benchmark_ui.py`、CI quick 预算门禁与 5 万条基线（`.local/ui_bench/benchmark_ui_50000.json`）已就绪，摘要见 `BENCHMARK.md`；紧凑列表切换与漫画翻页在基线时尚未实现，已在 JSON 中明确标为不可用。
- 退出：脚本可重复运行；PF-2 / PF-3 / P1-2 与后续 UI 包均有改前数字。

**阶段 2 · 正确性与大库主路径**

- 交付：P1-1 移除目录语义（先修，涉及用户数据）→ P1-2 异步查询（同时确定 UI-2 的搜索范围，并为 C 提供依赖）→ P1-3 增量索引；PF-3 随 P1-2；PF-2（应用级调度、队列上限、取消与范围预取，与 B 的最小入口同批设计）；PF-4 余项（启动扫描延后、首帧分段计时）；PF-1 收尾（RV-4 / RV-5 / RV-6）。
- 进展（2026-12-21）：阶段 2 全部完成并本地提交：P1-1 为 `d35a6d3`（见下方 P1-1），其余 P1-2 / P1-3 / PF-3 / PF-2 / PF-4 余项 / PF-1 收尾及测试、基准与文档同步为 `18301bd`；未 push、未打 tag。
- 退出：P1-1 / P1-2 / P1-3 验收通过并有 5 万条基准对比；PF-2 的全局 `heavy_disk=1`、并发上限与取消有测试；PF-1 验收按 PF-6 数据复核。

**阶段 3 · 体验批次 1（低风险基线）**

- 交付：设置 schema v13（`remember_window_state`、`library_view_mode`、`reader_comic_immersive` 一次迁移）+ `ui_state.json` + A 会话状态；UI-1；E 拖放入口；B 的最小“活动”入口（观察并登记，不先删旧进度条）。
- 进展（2026-12-21 实现，2026-12-22 本地提交 `c6f94f0`）：A / UI-1 / E / B 最小入口均已实现并通过验证。A：`ui_state.py`（schema 1、窗口状态夹取与容错存储）、`main_window_session.py`（加载 / 400 ms 防抖 / 关闭保存 / 详情栏立即保存 / 关闭开关清文件）、settings v13 与设置页开关；UI-1：浏览 / 整理分组与 01–09、合并“继续 N ▾”、工具菜单三组、术语统一、空态主操作与无效控件隐藏；E：`main_window_drop.py` 校验单个存在且可读的本地目录并显示覆盖提示，`ImportPreviewDialog(initial_source=...)` 自动预填并只读预览；B：`activity.py`（`ActivityService` 观察 `TaskCenter.job_event`、脱敏错误分类、`activity.json` 保留活动 + 最近 50 条结束记录、启动中断标记）、`activity_panel.py` / `main_window_activity.py`（活动入口、运行中 / 最近列表、取消 / 重试 / 日志对话框与完成闪烁），并补 `JobManager.start` 的 `queued` 事件与 `TaskCenter` 取消信号。新增测试 `test_ui_state.py`、`test_settings_v13.py`、`test_ui_entry_tightening.py`、`test_import_drop.py`、`test_stage3_activity.py`。
- 验证（提交 `c6f94f0` 前工作树，2026-12-21）：全量 pytest **1079 passed / 4 skipped**（260.78s）；Ruff check / format 通过（285 files）；mypy 通过（160 source files）；`check_release.py` 通过（1.17.0）；quick UI 预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage3.json`，`budgets_ok=true`）。完整输出与阶段 2 对比见本文件与交接文档。
- 退出：UI-1、A、E 验收通过；B 能汇总扫描、索引、元数据任务并分别取消。**以上退出条件已由测试验证；完整活动面板与移除常驻进度条仍留阶段 4。**

**阶段 4 · 体验批次 2（操作与数据量）**

- 交付：B 完整面板与历史（移除常驻进度条）；UI-2；D 回执与会话内撤销；C 紧凑列表（必须等 P1-2 完成）。
- 进展（2026-12-22 实现，已本地提交）：阶段 4 四批全部完成。① UI-2 + B 完整：顶部操作收敛为搜索 / 继续 / 工具 / 扫描与筛选 / 只看收藏 / 排序 / 视图；筛选 chips、选中态操作条、全文索引对话框、元数据完整度对话框托管 DLsite 同步、活动面板耗时 / 摘要 / 脱敏原因与未知错误回退；② D：`UndoService` 会话令牌（默认 1 条、无 redo）、标签 / 合集 / 完成状态前后快照与冲突检测，选中条与合集 / 标签 / 元数据批处理对话框统一回执（元数据批处理只回执 + 重试，不提供撤销）；③ C：`LibraryListModel` 升为 7 列 `QAbstractTableModel` 并与卡片网格共享筛选 / 排序 / 选中 / 详情，紧凑表格含本地化表头、排序指示与行代理，排序扩展并覆盖书签，视图偏好写入 settings v13 `library_view_mode`；④ 审计、截图与文档同步。
- 验证（2026-12-22，工作树）：全量 `pytest -q` **1106 passed / 4 skipped**（313.43s，日志 `.local/stage4_batch3_full.txt`）；Ruff check / format 通过；mypy **166 source files** 通过；quick UI 预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage4.json`，`budgets_ok=true`）；5 万条合成库复测（`.local/ui_bench/benchmark_ui_50000_stage4.json`）卡片↔紧凑切换 25.0 ms / 返回 11.6 ms、表头排序总 375.7 ms（主线程最长切片 98.8 ms）、紧凑视图筛选总 1,158.1 ms（含 160 ms 防抖，主线程最长切片 95.2 ms），异步模式首屏 300 行；原生 Windows 1120×680 三语 × 100% / 125% / 150% 布局冒烟每档 261 个布局 0 finding；离屏三语 × 双主题 × 最小 / 常规尺寸的卡片、紧凑与筛选 chips 36 组 0 finding；以 150% 原生截图重拍 `docs/screenshots/default-light.png` 与 `dark.png`（哈希不同、目视检查）。已本地提交 `5c0d339`；未 push、未打 tag。
- 退出：UI-2、D、B、C 验收通过；三语、双主题、1120×680、100%–150% 缩放通过并重拍受影响截图。**以上退出条件已由测试、基准、布局冒烟与截图审计验证。**

**阶段 5 · 阅读器并行线**

- 交付：G1 字号选择 → G2 DOCX → G3 PDF（先做 QtPdf 冻结版可行性验证，失败则停在调研并报告）→ G4 沉浸漫画；PF-5 随 G4。可与其他阶段并行，每个子项单独验收；PDF 打包不阻塞字号或漫画。
- 退出：G1–G4 各自验收；README / 界面声明只在实现验收后更新；冻结版自检含 `pdf_available`。

**阶段 6 · 结构收口**

- 交付：UI-3（浏览 / 整理导航、“合集”工作区与二级页签、统一菜单组件、卡片右键共用命令定义、`CommandSpec`）→ F（`Ctrl+K` 命令面板、F1 快捷键帮助）；设置页分组复审作为 UI-3 可延后子项。
- 进展（2026-12-22 实现，已本地提交）：UI-3 与 F 全部落地。`ui/command_registry.py` 提供 `CommandRegistry` / `CommandSpec`（标题、分组、快捷键、关键词、surface、启用 / 禁用原因、勾选状态），`ui/endfield_menu.py` 用 QPainter / QProxyStyle 统一工具菜单、筛选方案、卡片右键、详情“更多”与路径菜单；`ui/collections_workspace.py` 将“合集”整合为独立工作区，页内“虚拟合集 / 混合合集”两个页签复用原两套模型，虚拟合集面板嵌入式复用 `CollectionsDialog` 全部操作，进入合集时隐藏详情栏以在 1120×680 保持全宽；`ui/command_palette.py` 提供 `Ctrl+K` 非破坏性命令面板（按当前语言搜索、分组、禁用原因、方向键 / Enter / Esc）；`ui/shortcut_help_dialog.py` 提供 `F1` 帮助并直接读取同一注册表；`ui/main_window_commands.py` 注册导航 9 项与 14 个窗口快捷键、9 个工具命令、7 个条目命令（卡片右键与详情“更多”共用，删除类不进入卡片）和阅读 / 播放帮助项。设置页分组复审仍为可延后子项，本轮未改。
- 验证（2026-12-22，工作树）：全量 pytest **1134 passed / 4 skipped**（354.66s，`.local/stage6/full_pytest_pass.txt`）；新增 `tests/test_ui_stage6_commands.py`（8 项：注册表解析 / 搜索 / 破坏性过滤、Endfield 菜单、卡片与详情命令一致性、命令面板搜索 / 键盘 / 禁用原因、快捷键帮助同源、合集工作区页签 / 嵌入操作 / 回执 / 三语 1120×680 审计）；`tests/conftest.py` 新增 autouse 夹具在每个测试后分发 `DeferredDelete`、清理隐藏顶层窗口并 `gc.collect()`，修复长时间离屏会话中泄漏窗口耗尽 Qt 字体数据库导致的两项字体测量失败；Ruff check / format（293 files）、mypy（173 source files）、`git diff --check` 通过；quick UI 预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage6.json`，`budgets_ok=true`）；三语各 1,989 keys；离屏三语 × 双主题 × 1120×680 / 1.25 / 1.5 缩放共 18 组 × 5 个 surface = 90 个阶段 6 布局审计 0 finding（`.local/stage6/layout_audit.jsonl`）；阶段 6 截图（工作区双页签、命令面板、快捷键帮助、卡片菜单、主窗口 150%）见 `.local/stage6/shots/`，其中 150% 浅色 / 深色主窗口重拍为 `docs/screenshots/default-light.png` 与 `dark.png`；`scripts/ui_audit_shots.py` 补齐 `--lang` 真实建窗语言与阶段 6 截图入口。未提升版本号；已本地提交 `630d562`（代码）与 `08c0588`（文档）；未 push、未打 tag。
- 退出：UI-3 / F 验收通过；菜单、卡片右键、命令面板与快捷键帮助共用同一注册表；不出现第三层菜单。**以上退出条件已由测试、布局审计与截图验证。**

**阶段 7 · 可读性修复、日语用字与发布门禁（2026-12-22 重排）**

阶段 7 分两批：**7A 先做，7B 按 P2-1 → P2-4 顺序**。分发候选由维护者决定：**v1.17.1 不签名**（继续未签名，保持 `SHA256SUMS.txt` 与未签名声明）；**第二台干净机器验证暂缓**；下一次发布的版本号由维护者指定为 **1.17.1**，不移动 v1.17.0 tag。维护者后续决定：**RV-11 取消（回退相关改动）**，**RV-13 保留执行**。

- **7A · UI 可读性修复（RV-7–RV-17；2026-12-22 UI 审计；先出方案、确认后分步执行）**
  - **7A-1 先消可读性硬伤（S–M）**：RV-8 中文按钮 `▾` 改由 QPainter 画三角 → RV-7 选中行文字随选中态切 `on_signal` → RV-14 星评空星提到 ≥3:1 → RV-12 统计带收为标题旁字段并收回到 `TYPE_SCALE`。
  - **7A-2 三语布局 P0（M）**：RV-9 en / ja 详情面板（key 列宽按语言测量，值 / 按钮可收缩或换行）→ RV-10 en / ja 侧栏（品牌标题、tagline、`RailNote` 改用 `WrappedLabel` / `heightForWidth`）。
  - **7A-3 需先确认约定（M）**：RV-11 每屏唯一主操作归属（按 `DESIGN_SYSTEM.md` §6 / §7.1“同一区域只保留一个主操作”收口；**后续维护者决定取消，不执行**）；RV-13 选中态面积（先在 `DESIGN_SYSTEM.md` 写明选中态规则，再决定是否收窄列表 / 卡片 / 全文搜索的整块铺黄；**维护者确认执行并保留**）。
  - **7A-4 收尾与门禁（S）**：RV-15 静态容量条改 `ink` / `trace`（≥阈值才换 `signal`）；RV-16 删除 `EmptyCanvas` 十字 / 圆环；RV-17 补齐文本适配与对比度守卫并纳入固定门禁。
  - 进度（2026-12-22，已本地提交 `0b92a03`；RV-7–RV-17 全部实现）：**7A-1** RV-8 按钮尾部 `▾` 改由 `EndfieldStyle._draw_push_button` 用 QPainter 自绘三角（`paint_kit.split_button_caret` / `button_caret_extra` 计算宽度，不依赖字体回退）；RV-7 列表 / 结果行选中态统一 `Highlight=chip`、`HighlightedText=ink` 并按选中态切子控件文字（`RowWidgetDelegate` / `list_rows` / 4 个行对话框）；RV-14 评分空星改为 `ink2` 描边（浅 / 深均 ≥3:1）；RV-12 `TelemetryBar` 收为标题旁 28 px 内联字段条，字号回到 `TYPE_SCALE`，仅非零缺失项垫 `signal` 小块。**7A-2** RV-9 详情 key 列按当前语言 `text_width` 动态计算（`DETAIL_KEY_MIN_WIDTH=68`、`DETAIL_KEY_MAX_WIDTH=132`），值与按钮可收缩 / 换行，`HEADER_TITLE_HEIGHT=82`；RV-10 侧栏品牌标题按 `BRAND_TITLE_SIZES=(18,15,13,11)` 适配宽度，tagline 与 `RailNote` 改用 `WrappedLabel` / `heightForWidth`。**7A-3** RV-11 原按推荐方案 A 实现的主操作收口已按维护者决定**取消**，工作树已撤回常驻扫描、选择条、合集、设置、元数据绑定、导入预览与维护归位中的主按钮降级及 `set_button_role` 动态切换，保留原有按钮角色；RV-13 按 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6 选中态规则实现并**保留**（列表 / 全文搜索选中：`chip` 底 + 4 px 左 `trace` 条；卡片选中：2 px `trace` 边框 + 底边 4 px `signal` 条 + `No.001` `signal` 小切角块；菜单 / 命令面板 / 侧栏 / 视图切换保留小块 `signal`；紧凑列表选中 `chip` + 左缘 `trace`）。**7A-4** RV-15 静态容量 / 磁盘进度条改用 `ink` / `trace`，达到告警阈值才换 `signal`，仅不确定进度用黄；RV-16 删除 `EmptyCanvas` 十字 / 圆环，保留黄顶条与说明文案；RV-17 扩展 `tests/ui_layout_audit.py` 与 `tests/test_ui_layout_audit.py`（普通 QLabel / WrappedLabel 文本适配、`QTextLayout` 缺字探针、主题 token 对比度守卫含选中 / 禁用 / 非文本，三语 × 双主题 × 1120×680 / 1280×800）——`tests/test_ui_layout_audit.py` **31 passed**。
  - 退出：RV-7、RV-8、RV-9、RV-10、RV-14、RV-12、RV-15、RV-16 修复并有回归守卫；RV-13 完成约定修订与实现并保留（RV-11 已由维护者取消，不纳入退出要求）；重拍受影响截图（含带 `▯` 的 `docs/screenshots/default-light.png`；RV-11 回退后需按最终按钮角色重拍受影响图）；按「统一验证与门禁」复跑全量、Ruff、mypy、quick 预算与三语 × 100%–150% 布局审计。
- **7B · P2 待办与分发准备（按序；2026-12-22 已全部实现并提交 `0b92a03`）**：P2-1 CI 与发布门禁对齐 → P2-2 中日文短词搜索（P1-2 的后台查询与索引改造可直接复用）→ P2-3 完整备份与 JSON 导入 → P2-4 日语 UI 文本用字优化（先确认术语对照表，再改 `ja.json`；文本适配依赖 RV-17 守卫）。实现细节与验收证据见下方各 P2 条目；下一次发布前按发布流程补齐冻结自检、Inno 安装器 / 便携包、隔离安装 / 升级 / 卸载验证与基准复测。
- 出口验收：7A 退出条件满足；P2-1 至 P2-4 验收通过；全新虚拟环境按 CONTRIBUTING 一次安装即可运行全部文档列出的检查。当前状态：代码、测试与文档已本地提交 `0b92a03`；RV-11 回退、版本号 1.17.1 与发布文档已本地提交 `5732ee6`（未 push），v1.17.1 决定不签名；最终全量验证与布局冒烟结果见本节“验证”记录；GitHub Actions 实跑、全新干净虚拟环境安装复验、冻结构建 / 隔离安装验证仍待推送 / 发布前完成；第二台干净机器验证暂缓。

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
```

### 复审发现（2026-12-21，RV）

本轮复审对未提交批次与 v1.17.0 代码 / 截图复核：全量测试 1020 passed / 4 skipped、Ruff check / format、mypy 154 files 均通过；确认两项 P1 缺陷与若干跟进项，均已排入阶段 0 或对应 PF 包。

- **RV-1（P1，本次批次引入）懒创建工作区漏抛光**：`MainWindow.__init__` 只在启动时调用一次 `polish_endfield(self)`，图片页 / 混合页改为懒创建后不再被覆盖。实测点击「图片」后 `image_page.empty_title` 为系统默认字体（pixelSize -1 / weight 400，应为 30 / 800），`breadcrumb_label` 与 `mixed_page.summary_label` 同样未抛光；切一次主题后恢复为 30 / 800，证明只是漏掉调用。修复：在两个懒属性构造完页面后调用 `polish_endfield(page)`（或由 `LibraryCardsPage` 自抛光）；在 `tests/test_window.py` 的懒加载测试中断言字体，并在 `tests/test_ui_typography.py` 增加同型守卫。
- **RV-2（P1，v1.17.0 已有）元数据对话框字段重叠**：`docs/screenshots/metadata.png` 中「画师」标签压在「简介」输入框底边上；离屏复现（100% 与 150% 相同）：对话框 1120×800 下 `description` 几何 (24,491,646,104)、`画师` 标签 (24,576,646,17)，重叠 19px，拉到 `minimumSizeHint` 高度 807 仍不消失。原因方向：`metadata_dialog.py` 左列 9 个字段（简介固定 104px）总高超过窗口高度，`QVBoxLayout` 溢出重叠；1080p@150% 逻辑高度仅 720，单靠加大窗口不可行。修复：左列（至少手动元数据列）放入 `QScrollArea`，或把简介框改为 72–104 可伸缩高度；重拍截图；并在 `tests/ui_layout_audit.py` 增加“同布局兄弟控件几何重叠”检查（目前只查换行标签高度、按钮宽度、越界溢出，因此漏检）。
- **RV-3（P2，并入 PF-2）封面加载器仍是每 delegate 一份**：最多 3 个 `CoverArtLoader` × 2 并发，加上 `TaskCenter` 各自为政；滚动 / 筛选 / 拖拽改列宽产生的旧尺寸 key 不取消（LRU 64 项）。与 PF-2 描述一致，取消与范围预取并入 PF-2。
- **RV-4（P2，并入 PF-1）`invalidate_cover_cache()` 无生产调用方，且 `invalidate(source=...)` 会取消所有源的在途请求**并清空 `_requests`、不触发重绘；建议收窄到匹配的 source 并在失效后通知重绘，或在接入前暂不暴露。
- **RV-5（P2，并入 PF-1，PF-6 记录）封面解码忽略设备像素比**：按逻辑像素 228×114 解码，125–150% 缩放下被放大发虚（旧实现相同，非回归）；缓存 key 与解码尺寸乘以 `devicePixelRatio`，用 PF-6 记录改前 / 改后。
- **RV-6（P3，并入 PF-2）稳定性与清理细节**：失败 / 取消任务写入 `(0,0)` 签名的负缓存，后续后台校验永不匹配，持续失败的源约每 2 秒重试一次（应存真实 stat 签名）；多个 loader 可并发调用 `ThumbnailCache.get_or_create`，Windows 上覆盖正被读取的缩略图可能 `PermissionError`（已捕获并回退原图 + warning，可加按路径单飞）；`TaskCenter.prefetch_thumbnails` 已无生产调用方（清理时连同测试处理）。

### 复审发现（2026-12-22，UI 审计 RV-7–RV-17）

按 endfield-ui 固定规则与 refactoring-ui Workflow D（audit），复核 HEAD `08c0588` 的阶段 6 截图（`.local/stage6/shots/` 正式 12 组：zh_CN / en / ja × 浅 / 深 × 100% / 125% / 150%，1280×800 与 1120×680）、`docs/screenshots/` 5 张发布图与 `src/media_library/ui/` 源码；对缺字与对比度做了离屏复现与像素实测（以下行号以 `08c0588` 为准，界面位置在阶段 6 之后未变）。4 个 P0 均为渲染即存在的可读性缺陷，现有布局审计（`tests/ui_layout_audit.py` 只查兄弟控件重叠）与阶段 6 布局审计 90 项 0 finding 均未覆盖——该盲区由 RV-17 关闭。本节是 RV-7–RV-17 的排期与验收准绳。

- **RV-7（P0，色彩 / 对比度）深色主题选中行子控件文字对比度崩坏**：`ui/list_rows.py:61-96` 的 `two_line_row_widget` 使用真实 QLabel 子控件并固定 tone（`ink` / `ink2`），不感知选中；选中底色由 `endfield_style.py:71-72`（Highlight=`signal`、HighlightedText=`on_signal`）与 `:346-360` `_draw_item_panel` 填 `signal`。深色下 `#EDEDED` 压 `#FFFA00` **1.15:1**、`#A3A3A3` 压黄 **2.27:1**，影响继续阅读（`continue_reading_dialog.py:173`）、继续观看（`continue_watching_dialog.py:166`）、全文搜索（`fulltext_search_dialog.py:574`）、目录管理（`roots_dialog.py:187`）4 个对话框；浅色 `ink2` 压黄 6.03:1 过 AA 但仍属灰字压彩色底。修法：选中时行内全部文字切 `on_signal`（参照 `command_palette.py:110-114`、菜单 `endfield_style.py:479-480`），或改自绘 delegate 统一按 selected 切色。验收：深 / 浅 × 三语 × 4 个对话框选中行对比度 ≥4.5:1，并纳入 RV-17 像素取色守卫。
- **RV-8（P0，字体 / 字形）中文界面按钮 `▾` 缺字**：`ui/paint_kit.py:20-25` 字体栈决定含 CJK 的按钮文本（`button_font`，`paint_kit.py:123-137`）整段落到 Microsoft YaHei UI（无 U+25BE），`▾` 渲染成带问号方块；en 由 Saira、ja 由 Yu Gothic UI 绘制均正常。涉及 `locales/{zh_CN,en,ja}.json` 7 个键：`continue.merged.button`、`filter.button`、`filter.button_active`、`filter.saved.button`、`mixed.manager.collection_actions`、`mixed.manager.item_actions`、`receipt.details`，以及 `ui/main_window.py:504` 拼接的 `f"{tools_label} ▾"`（工具按钮）。`docs/screenshots/default-light.png` 可见 `继续 2 ▯ / 工具 ▯ / 筛选 ▯ / 筛选方案 ▯`。修法：`EndfieldStyle._draw_push_button`（`endfield_style.py:626-676`）用 QPainter 画 6px 小三角，不依赖字体（或给 zh 栈补含 ▾ 的回退字体）。验收：三语主界面离屏渲染无缺字方块，重拍主图。
- **RV-9（P0，布局 / 溢出）en / ja 详情面板字段与按钮裁切**：`ui/main_window_chrome.py:852` `key_label.setFixedWidth(68)`、`:705` 详情面板固定宽 332、`:904-910` “打开文件夹” miniButton 挂在 root 行、`:741` 关闭横向滚动。en 1280×800：`Categorie`、`In collectio`、`Library fol`、`Open folder` 只剩 `O`；ja：`ライブラリ` 被切、`フォルダーを開く` 截断；1120×680 与 150% 同样复现。实测 en `Library folder` 91px、ja `ライブラリフォルダー` 约 99px，均超过 68px 列宽。修法：key 列宽按当前语言 `max(text_width)` 动态计算；值 / 按钮允许收缩或换行，root 行的“打开文件夹”下移或改图标按钮。验收：三语 × 1120×680 / 1280×800 × 100%–150% 无截断（由 RV-17 文本适配守卫固化）。
- **RV-10（P0，布局 / 溢出）en / ja 侧栏裁切**：`ui/main_window_chrome.py:252` 侧栏 248 / 边距 24、`:257-270` brand 行（文本列约 148px，ja `メディアライブラリ` 18/800 实测 162px，1120×680 与 150% 被裁成 `メディアライブラ`）、`:308-321` 与 `endfield_widgets.py:1067-1086` `RailNote`（`_note_body` 为 wordWrap QLabel，第二行被纵向切半；`main_window_catalog.py:928` 在高度 <720 时隐藏）、`brandTagline` 第二行被切半。修法：tagline 与 `_note_body` 改用项目已有的 `WrappedLabel`（`heightForWidth`）并让 `RailNote.sizeHint` 按之计算；品牌标题按语言缩字号 / 允许两行 / 让位 `BrandMark`。验收：同上。
- **RV-11（P1，层级 / 主操作；2026-12-22 维护者决定取消，v1.17.1 不执行，工作树已回退 `0b92a03` 中相关主按钮降级与动态切换）主按钮通胀**：`main_window_chrome.py:411` 常驻“扫描媒体库”+ `:681` 空态扫描 + `:927-931` 详情“阅读 / 启动游戏”；`selection_bar.py:49` `标签…`；`collections_dialog.py:456 / 532 / 557 / 583`（新建合集 / 保存修改 / 添加条目…）；`settings_dialog.py:456 / 518`（另 `:386` 网络、`:581` 指南也为 primary）。实测：合集页同屏 4 枚墨色主按钮；1120×680 选中条目 3 枚；`main_games` 空态同屏 2 枚同名“扫描媒体库”；设置·来源同页 2 枚。参照 `main_window_detail.py:343-351` 已有“播放为主时把阅读降级”的写法；按 `DESIGN_SYSTEM.md` §6 / §7.1“同一区域只保留一个主操作 / 每屏只有一个主操作”先确认每屏主操作归属，其余降为次操作或隐藏重复入口。验收：三语 × 1120×680 截图每屏 ≤1 个 primary。（以上为原审计记录；维护者已决定不按此收口，保留原按钮角色，仅保留既有“同一区域只保留一个主操作”规则。）
- **RV-12（P1，层级 / 字体）顶部统计带过重、重复且字号脱离刻度**：`endfield_widgets.py:600-700` `TelemetryBar`（`LABEL_SIZE=10`、`FIRST_VALUE_SIZE=40`、`VALUE_SIZE=26`、`MIN_VALUE_SIZE=12`，单元格等宽；仅 `MISSING_INDEX=3` 非零才垫黄块）；`main_window_chrome.py:86-89, 352-374` 布局。1280×800 首张卡片顶从 y=262 起（占高 32.7%，1120×680 为 38.5%）；`014 / 014 / 000 / 000 / 14.1 MB` 中“条目 014”与“可用 014”重复、两项常年为零；40px 数字是整屏最大字号；每个页面（含空分类、合集页）重复全库数字；10 / 40 / 26 不在 `TYPE_SCALE`（`paint_kit.py:33-41`，最小 11、hero 38）。修法：折叠为标题旁一行字段（缺失 >0 才垫黄块），或仅在“全部馆藏”保留大数字；字号收回刻度（11 / 26 或 30）。验收：三语 × 1120×680 / 1280×800 × 150% 首屏不被统计带挤压、无刻度外字号。
- **RV-13（P1，色彩 / 面积；需先修订约定）选中态整块铺黄**：`endfield_style.py:71-72, 346-360` 使所有 QListWidget 选中行通栏黄；`library_view.py:578-590` 选中卡标题带铺黄；全文搜索选中结果为约 830×72 的三行黄块；主界面同屏 4 处黄块（侧栏当前项、视图切换“卡片”、选中卡、封面占位）。与既有 token 约定（`ui/endfield.py:79-81` `selected_bg` / `title_selected`）一致但面积过大，属设计取向而非实现违约；**先在 `DESIGN_SYSTEM.md` 写明选中态规则再动代码**：建议列表选中改 4px 左 `trace` 条 + chip 浅底；卡片选中只留切角 + 底边 `signal` 条或编号变黄。验收：约定修订后实现并重拍截图。
- **RV-14（P1，色彩 / 无障碍）星评空星对比度不足**：`endfield_widgets.py:887-904` 空星用 `rule` 填色：浅 `#DCD8CC` 压 `panel #FFFEFA` **1.41:1**（截图像素 220,216,204），深 `#38352F` 压 `#24221E` **1.30:1**，低于 WCAG 1.4.11 非文本对比 ≥3:1。修法：空星改描边，或改用 `ink2` / 加深到 ≥3:1。验收：双主题实测 ≥3:1。
- **RV-15（P2，色彩语义）进度条一律 `signal`**：`endfield_style.py:678-693` `_draw_progress` 恒定填 `signal`；`disk_usage_panel.py:222-230` 磁盘用量条同色；设置·存储 3 条长黄条（76–86%）与“进行中”同色，无法区分容量告警。修法：静态容量条用 `ink` / `trace`，≥阈值才换 `signal`；仅不确定进度用黄。
- **RV-16（P2，风格细节）`EmptyCanvas` 十字与圆环标记**：`endfield_widgets.py:1041-1052` 画了十字、圆环与 46×5 黄顶条，违反 endfield “不做十字标记”；渲染 alpha 36 极淡，仅代码可见。修法：删十字 / 圆环，保留黄顶条与说明文案。
- **RV-17（P2，审计门禁）审计盲区：文本适配 + 对比度**：`tests/ui_layout_audit.py` 只查兄弟控件重叠，未覆盖裁切、缺字与对比度，因此阶段 6 的 90 项 0 finding 未拦住 RV-7–RV-10、RV-14。补两类守卫：① 文本适配（QPushButton / QLabel 的 `text_width` 与可用宽、`WrappedLabel.heightForWidth` 与实际高度、字形覆盖探针）② 对比度（普通 / 选中 / 禁用 × 浅 / 深 的实际前景 / 背景 token，含行内子控件与非文本控件）；扫描面三语 × 100% / 125% / 150% × 1120×680 / 1280×800。验收：守卫能复现本次 4 个 P0 与 RV-14，修复后转绿；P2-4 改 `ja.json` 后直接复用。

### 工作项规格

#### 下一阶段待办（P1 / P2）

以下 P1 / P2 条目由维护者在 v1.17.0 发布时确认纳入待办：P1-1 至 P1-3 与 P2-1 至 P2-4 均已完成（章节 0–6 及阶段 7 `0b92a03` 已本地提交）；P2-4 为 2026-12-22 新增。完成后勾选，并补充测试、基准或人工验收证据。

**P1**

- [x] **P1-1 · 修正“移除目录”的数据语义**：当前会级联删除条目的评分、标签关联、合集成员关系、元数据与播放 / 阅读 / 游戏历史，但确认文案只提示不删除本地文件。优先改为可恢复的“停用 / 移出目录”，保留关联数据；若保留硬删除，必须在确认前列出损失范围并自动创建安全快照。
  - 验收：移出后重新添加同一目录可恢复评分、标签、合集关系与历史；或硬删除路径明确列出数量、先生成备份，并由测试覆盖。
  - 实现（2026-12-21，已提交 `d35a6d3`）：采用可恢复软移除。数据库 schema v24 迁移 `recoverable_library_roots` 为 `library_roots` 增加 `removed_at`，身份唯一索引改为仅约束活动根（`WHERE removed_at IS NULL`）；`remove_root` 只写入 `removed_at`，不再级联删除条目。`list_roots` 默认只返回活动根（新增 `include_removed`），扫描、列表 / 统计、合集、继续播放 / 阅读、指纹与体检、DLsite 同步与自检均按活动根过滤；`add_root` 重新添加同一目录时清空 `removed_at` 并恢复原 root id、默认标记与全部关联数据。三语「移出目录」确认文案同步说明保留数据、不删本地文件。回归测试：`tests/test_root_removal.py`（活动视图隐藏、数据保留、重新添加恢复）、`tests/test_database.py::test_v24_recoverable_library_roots_migration`、`tests/test_library_ui.py` 根对话框重加恢复；`tests/test_fingerprint_index.py` 与 `tests/test_pre_migration_backup.py` 同步新语义。
- [x] **P1-2 · 大库搜索与筛选不阻塞界面**：主界面的搜索 / 筛选目前在 GUI 线程同步调用 `list_items`、徽标查询与模型重置，且每个输入事件都会立即刷新。先加防抖与后台查询（可取消、过期结果丢弃），再把筛选、排序与分页尽量下推 SQL，并避免每次搜索都做全库计数校验。
  - 验收：5 万条合成馆藏下输入不冻结，记录输入到首屏结果的 p95 延迟与主线程最大阻塞；包含徽标查询与 Qt 模型刷新的基准可复现；筛选后选中与滚动位置保持。
  - 实现（2026-12-21，已提交 `18301bd`）：`LibraryService` 增加 SQL 排序 / 分页 / `count_only` / `query_items_page` 返回 `CatalogPage`；`CatalogController` 新增 `CatalogPageQuery` 与 `query_page`；`MainWindow` 在馆藏超过 1000 条时走 160 ms 防抖后台查询（每页 300 条，`JobManager` 并发 1、旧请求取消、`started` 事件不误清活动状态），小库保留同步路径。统计脏时先刷新根统计，避免扫描后仍按旧总数误走同步全量；`_catalog_result_total` 区分筛选匹配总数与已加载行数，加载更多按前者判断；结果在主线程应用时更新 `last_catalog_query_ms`（输入到结果）与 `last_catalog_apply_ms`（应用耗时），并保留选中与滚动位置。回归：`tests/test_catalog_async.py`（防抖异步搜索 / 过期结果丢弃 / 分页与加载更多 / 刷新保留选中滚动 / 徽标 revision 缓存）与 `scripts/benchmark_ui.py` 新增的异步分页、输入阻塞、输入到结果分布、徽标与模型刷新指标。
  - 验收证据（5 万条合成馆藏，改后 JSON `.local/ui_bench/benchmark_ui_50000_stage2.json`，摘要见 [BENCHMARK.md](BENCHMARK.md)）：输入事件主线程阻塞 p50 **1.84 ms** / p95 **3.51 ms**（改前 2.53 s / 2.91 s）；输入到首屏结果 p50 **469.5 ms** / p95 2.08 s（最慢样本为 1–2 字 `LIKE` 回退，后台查询字段 p50 399.5 ms）；筛选提交 **233.3 ms**（改前 2.48 s），主线程发起 0.46 ms，主线程最长结果应用 / 绘制切片 108.9 ms；徽标冷查询 27.35 ms / revision 缓存 0.008 ms / 当前页应用 0.088 ms；Qt `set_items` 刷新中位 0.24 ms（筛选 0.40 ms）；首屏 300 行、匹配总数 4,995，延迟样本不含加载更多，另测单页加载更多 1,785.8 ms 追加 300 行；筛选后选中与滚动保持由 `tests/test_catalog_async.py` 覆盖。
- [x] **P1-3 · 让增量索引真正只处理变化**：扫描后不再无条件重建全部元数据搜索索引；正文索引刷新不再遍历全部条目后只为变化的源逐条提交。改为仅同步新增 / 变化 / 删除项、无变化时跳过重建、批量事务，并把解析放在写事务之外。
  - 验收：5 万条基线下，无变化扫描接近目录枚举成本，只改 1 个 TXT 的增量耗时明显低于全量热刷新；取消与部分失败不破坏既有索引。
  - 实现（2026-12-21，已提交 `18301bd`）：扫描按项比较名称 / 标题 / 分类等搜索字段，只收集新增、搜索字段变化与删除项，结束后批量写入 `library_search`（`insert_items` / `sync_items` / `remove_items`，每批 400 条；新增项使用精简投影，已有项刷新使用完整投影，避免 FTS5 `UNINDEXED` 列逐行全表扫描）；无变化扫描不写搜索索引。本地封面发现增加按目录缓存并跳过未变化文件夹的封面探测。`TextIndex.refresh()` 使用轻量投影发现变化，目录条目按文件夹 mtime 缓存、无变化文件夹不重复 `os.walk`，仍逐个 stat 已知文件以发现内容修改；25 条一批写入，文本解析在写事务外完成，单源失败用 SAVEPOINT 隔离，取消保留已提交批次且重跑从断点续接。回归：`tests/test_incremental_indexing.py`（7 项：无变化 / 单文件变化扫描、同目录封面列表只扫描一次、无变化 / 单文件全文刷新、未变化文件夹复用列表缓存、解析不与写事务重叠、30 源在 25 条处取消后续接、单源失败隔离与强制重跑恢复）与既有 `tests/test_fulltext_stage6.py`。
  - 验收证据（5 万条 / 3 万文本源，最终 JSON `.local/ui_bench/stage2_text_50k_final2/bench_large_50000.json`，摘要见 [BENCHMARK.md](BENCHMARK.md)）：无变化扫描 **3.65 s**（改前 16.03 s）；首次扫描 15.13 s（改前 16.49 s）；全文冷索引 **35.24 s**（改前 59.58 s）；无变化热刷新 **3.28 s**（改前 16.99 s）；只改 1 个 TXT 的增量刷新 **3.56 s**、`index_incremental_indexed=1` / `unchanged=29999`（改前 17.26 s，约为冷索引的 1/10）。增量与无变化热刷新接近，剩余耗时以 5 万条发现 / 3 万文件逐个 stat 与索引读取为主，未变化正文不再解析或重写。

**P2**

- [x] **P2-1 · 让 CI 与发布门禁对齐文档**：把固定版本 `mypy` 加入 dev 依赖与 CI；增加 Python 3.14 任务；加入打包、冻结自检与 `check_release.py` 冒烟；记录关键服务覆盖率趋势，而不仅仅统计测试数量。
  - 验收：全新虚拟环境按 CONTRIBUTING 一次安装即可运行全部文档列出的检查；CI 在 3.12 / 3.13 / 3.14 上通过，且能拦截构建或冻结自检回归。
  - 实现（2026-12-22，已本地提交 `0b92a03`）：`pyproject.toml` 的 `dev` 固定 `coverage==7.18.0`、`mypy==1.20.2`；`.github/workflows/ci.yml` 重写为 Windows 3.12 / 3.13 / 3.14 矩阵（`pip install -e ".[dev]"` → ruff check / `ruff format --check` → `mypy --ignore-missing-imports src\media_library` → `scripts/check_release.py` → Python 3.14 用 `coverage run --branch --source=src/media_library -m pytest -q -W error` + `coverage json` + `coverage_trend.py` 记录关键服务覆盖率趋势、其余版本普通 pytest → 上传 coverage artifact → `scripts/benchmark_ui.py --quick --check-budgets`），并新增 `package-windows` job（安装 `.[dev,build]`、`fetch_ci_libmpv.py` 拉取滚动 `git-release` 的 `x86_64-w64-mingw32-lgpl` 资产、`packaging\build.ps1 -DistDir .local\ci-dist -SkipInstaller -SkipPortable -SkipLibmpvHashCheck -Python <python>`、运行冻结 `MediaLibrary.exe --self-check` 并断言 `data/self-check.json` 的 `ok=true` / `frozen=true`）。
  - 新增 `scripts/coverage_trend.py`（读 coverage.json 的 `KEY_SERVICES` 覆盖率、与 `docs/coverage_baseline.json` 比较、默认允许回退 1.0 百分点、`--update-baseline`、`--summary` 写 GitHub Step Summary）、`scripts/fetch_ci_libmpv.py`（GitHub API 选资产、解压 `libmpv-2.dll` / `LICENSE.LGPL` / `build-details.md`）；`packaging/build.ps1` 新增 `[string]$Python = ''`，优先级 `-Python` → `$env:MEDIA_LIBRARY_PYTHON` → 默认 `.venv\Scripts\python.exe`。
  - 验收证据：`tests/test_ci_alignment.py` 6 项通过（dev 固定版本、workflow 内容、`build.ps1` 参数、覆盖率趋势/回退/更新、libmpv 资产选择、脚本命令行运行）；本地等价命令（ruff / mypy / check_release / coverage + coverage_trend / pytest / benchmark_ui quick）见顶部验证记录；GitHub Actions 上的 3.12–3.14 与干净 runner 打包尚未实跑（需推送后验证），`fetch_ci_libmpv.py` 未在 CI 网络实测。
  - 验证记录（2026-12-22，阶段 7，已本地提交 `0b92a03`）：真实 Windows 三语 × 双主题 × 1 / 1.25 / 1.5 缩放布局冒烟 `scripts/ui_layout_smoke.py --scales 1,1.25,1.5 --lang all --themes default,dark --output .local/stage7/ui_audit_smoke`：**每档 522 个布局（合计 1,566 项），0 finding**；`scripts/benchmark_ui.py --quick --check-budgets --output .local/ui_bench/benchmark_ui_quick_stage7.json`：`budgets_ok=true`（`window_show_to_first_paint_ms=166.6 ms`、`compact_view_switch_ms=22.2 ms`、`compact_sort_main_thread_max_ms=77.2 ms`、`compact_filter_main_thread_max_ms=31.0 ms`、`card_paint_cold/warm=0.70/0.49 ms`；RSS 不在 quick JSON 中，见阶段 4 / 5 完整档）；`scripts/check_release.py` 输出 `1.17.0`；Ruff check / `ruff format --check .`（328 files）与 `mypy --ignore-missing-imports src\media_library`（173 source files）通过；全量 pytest + 分支覆盖率（`pytest -q -W error -p no:cacheprovider`，日志 `.local/stage7/coverage/pytest3.log`）：**1155 passed / 4 skipped**（418.52s），分支覆盖率总体 **85.19%**（41,589 statements / 36,618 covered、10,584 branches / 7,830 covered，覆盖 173 个文件）；`docs/coverage_baseline.json` 已由 `scripts/coverage_trend.py .local/stage7/coverage/coverage.json --update-baseline` 生成（13 个关键服务：database 95.05、library.service 86.70、search_index 82.56、text_index 85.10、backup 82.87、maintenance 87.00、tagging 87.62、collections 95.57、bookmarks 91.60、metadata.service 88.97、playback.positions 96.58、playback.volumes 87.39、settings 91.82）；`docs/screenshots/` 5 张发布图（default-light 1920×1200、dark 1920×1200、metadata 1680×1200、settings 1500×1230、player 1920×1140）已用系统原生 150% 的 zh_CN 浅 / 深截图重拍（`.local/stage7/shots_default_native/`、`shots_dark_native/`，已目视确认无 `▯`、无文字裁切、深色选中态对比度正常）。真实布局冒烟额外暴露并修复的跨平台文字适配问题：`_update_sidebar_compact()` 需 `layout.invalidate(); layout.activate()` 清除旧语言 `heightForWidth` 缓存（en 1280×800 隐藏 note、tagline 恢复 36px）；`sortLabel` / `selectionCount` / `import_preview` 字段标签与已选根计数 / `metadata_dialog` 与 `metadata_batch_dialog` 的 `detailKey` / `maintenance_dialog` 三个汇总标签统一按 `text_width(text, font)+4` 设最小宽度；`importPreviewSelectedRoots` 移到按钮行下方独立一行；修复后上述 1,566 项通过。
- [x] **P2-2 · 优化中日文短词搜索与查询开销**：少于 3 个字符的关键词当前回退 `LIKE`，两年字中文 / 日文高频词走慢路径；同时每次 FTS 查询都会执行全库计数校验。评估二元组或独立短词索引，并用索引版本号替代逐次全量计数。
  - 验收：两年字中日文关键词走索引，延迟随馆藏增长保持稳定；索引失效时仍能安全回退；相关基准与回归测试可复现。
  - 实现（2026-12-22，已本地提交 `0b92a03`）：`search_index.py` 为 2 字 CJK 词新增惰性可重建 FTS5 短词表 `library_search_short` 与 `library_text_search_short`（`unicode61 remove_diacritics 0`，SQL 函数 `ml_search_bigrams` 生成重叠二元组），**不提升数据库 schema（保持 v24）**；索引版本写入 `app_meta`（`library_search_index_version=3`、`library_text_search_short_version=1`），`ensure()` 仅做 O(1) 版本读取替代每次全库计数校验；结果为空或版本失效时校验并重建重试一次，表缺失/查询异常回退 `LIKE`。混合长短词查询对 trigram 与短词索引结果取交集；全文搜索命中与短词表联表并复用 `chunk_offsets_json`。`text_index.py` 在 `refresh()` / `_store_source()` / `clear()` 同步维护短词表与稳定 chunk rowid；`fulltext_search_dialog.py` 用 `query_is_indexed()` 决定是否显示短轮慢扫描提示（ASCII 2 字如 `la` 仍走慢路径并提示）。
  - 验收证据：`tests/test_short_search_index.py` 5 项通过（bigram/`query_plan`、2 字 CJK 元数据 + 正文查询且 SQL trace 无 `COUNT(*)`、表缺失/版本失效重建与安全回退、全文短词/混合/LIKE 单字、ASCII 短词返回 None）；相关既有测试 `test_search_and_filters.py`、`test_fulltext_stage6.py`、`test_incremental_indexing.py` 合计 30 项通过；新增 `scripts/benchmark_search.py` 合成基准（100 行中 1 行匹配，索引 vs `LIKE`，预算 150 ms）：5,000 条 0.155 ms vs 0.853 ms（5.49×）、20,000 条 0.272 ms vs 7.656 ms（28.20×）、50,000 条 5.299 ms vs 19.352 ms（3.65×），三档 `budget_ok=true`（2026-12-22 最终验证后单独复跑 `--runs 7`，原始 JSON `.local/stage7/search_bench_{5000,20000,50000}.json`）。
- [x] **P2-3 · 补齐完整备份与 JSON 导入**：当前数据库备份不含设置、封面与播放音量配置，元数据 JSON 也只有导出没有导入。增加可迁移的完整备份包与经校验的恢复流程，并为 JSON 元数据提供导入入口。
  - 验收：在隔离环境中用备份包恢复数据库、设置、封面与音量配置；错误版本、缺文件或损坏包被拒绝且不破坏现有数据；JSON 导入不覆盖手填字段并支持冲突预览。
  - 实现（2026-12-22，已本地提交 `0b92a03`）：`backup.py` 新增 `backup_full()` / `restore_full_backup()`（`.mlfull.zip`：`manifest.json`（format/version/app_version/created_at/schema_version/files{size,sha256}）+ `library.db` + 已有的 `config.json` / `playback_volumes.json` + `covers/` 非隐藏文件；`VACUUM INTO` 临时库、原子落盘；恢复前完整校验格式/版本/安全路径/文件存在/size/sha256/JSON 结构/数据库完整性，并先生成 `full-pre-restore-*.mlfull.zip` 安全备份，再用 SQLite backup API 恢复数据库、执行迁移、原子替换设置 / 音量并替换封面；新增 `PlaybackVolumeStore.reload()`）。新增 `preview_metadata_import()` / `import_metadata()`：读取 metadata export JSON（format/version 1|2），按源根 `(category, volume_serial, relative_path)` → 当前根 → `(root_id, relative_path)` → 直接 id+路径+名称 → 唯一 `(relative_path, name)` 匹配；现有 manual 字段与新值不同则记为冲突并跳过，相同或非 manual 则新增 / 更新，事务内 upsert 后 `sync_items()` 刷新搜索索引。`ui/settings_dialog.py` 存储页按钮改为 2 列 4 行栅格，新增「完整备份」「完整恢复」「导入元数据」入口（含预览统计与冲突前 8 条确认框），三语各新增 20 个 `settings.storage.*` 键。
  - 验收证据：`tests/test_full_backup_and_metadata_import.py`（4 项：隔离恢复 DB/设置/封面/音量 + 安全包自校验、错误版本/缺文件/坏哈希/非 zip 在修改前拒绝且现有数据不变、元数据预览冲突并保留 manual / 更新 provider+local / 刷新搜索、导出回导无冲突 + 坏 JSON 拒绝）与 `tests/test_backup.py` 4 项通过；存储页新按钮布局纳入 RV-17 布局冒烟（见顶部验证记录）。
- [x] **P2-4 · 优化日语 UI 文本用字（温和减少片假名 + 术语统一）**：当前 `src/media_library/locales/ja.json` 1,989 条文案中 **1,278 条含片假名**，片假名占字符 **27.5%**（11,973 / 43,492，310 个不同词）；同一概念在片假名与和语 / 汉语写法间混用：フィルター 35 处 vs 絞り込み 15 处，フィンガープリント 27 vs 指紋 1，エクスポート 11 vs 書き出し 1，インポート 22 vs 取り込み 1，カテゴリ 30 vs 分類 12。按**温和路线**统一用字：保留日本用户已习惯的词（ファイル / フォルダー / メディア / タグ / コレクション / ゲーム / アニメ / ページ / データベース / バージョン 等，以及产品名 メディアライブラリ）；把可自然写成和语 / 汉语的词改掉（示例：フィンガープリント→指紋、フィールド→項目、カテゴリ→分類、アクション→操作、インポート→取り込み、エクスポート→書き出し、フィルター→絞り込み、ソース→取り込み元、インデックス→索引、キーワード→検索語、コピー→複製、キャンセル→中止、クリア→解除、カバー→表紙；ブックマーク / メンバー / ルート / スキャン 等有歧义或语感不稳的词在对照表中逐词定夺）。只改 `ja.json` 的文案值；不改 key 名、占位符、代码逻辑与 `zh_CN` / `en` 文案；不引入新依赖。
  - 交付：新增 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md)（采用 / 废弃 / 保留 / 备注四列 + 改前/改后统计 + 歧义默认决定与回退说明 + 2,009 keys 口径说明）。
  - 实现（2026-12-22，已本地提交 `0b92a03`）：仅改写 `ja.json` 值（key / 占位符 / `zh_CN` / `en` 未改）；温和保留 ファイル / フォルダー / メディア / タグ / コレクション / ゲーム / アニメ / ページ / データベース / バージョン / メディアライブラリ / メタデータ / スキャン / ルート / バックアップ / ブックマーク / ボリューム / トラック / テキスト / ドロップ / プレイ / ログ / カード / エンジン / アーティスト 等；`テスト→確認`、`サンプル→見本`、`クリック→押す/押下`、`クリア` 按对象拆分（表紙を解除 / 履歴を消去 / 索引を削除 / 検索欄を空に 等）、`オンライン/オフライン→接続中/未接続`、`オン/オフ→有効/無効`、`ソース→取り込み元（文脈により取得元）`。歧义默认决定：`メンバー→収録項目`、`グループ→まとまり`、`ブックマーク/ルート/スキャン/ボリューム/トラック/リンク/ログ 等保留`（可按维护者意见回退）。
  - 验收证据：三语键集合与占位符一致（`tests/test_i18n.py` 10 项通过，各 **2,009 keys**：1,989 + P2-3 新增 20；同步更新 `update.title == "更新を確認"`）；新增 `test_p2_4_deprecated_terminology_is_absent`（解析对照表「废弃」列，124 个写法在 `ja.json` 0 命中）与 `test_p2_4_katakana_ratio_target`（片假名占比 ≤20%）；改前 / 改后数字（2,009 keys 口径）：含片假名条数 **1,299 → 811**、总字符 **44,197 → 41,751**、片假名字符 **12,118 → 5,960**、占比 **27.42% → 14.28%**、不同片假名词 **321 → 123**（原始 1,989 keys 基线 1,278 / 27.5% / 310 词）；`·`（U+00B7）0 命中，允许日文中点 `・`；三语 × 浅 / 深 × 100% / 125% / 150% 布局审计见顶部验证记录。

#### UI / 信息架构优化计划（UI-1–UI-3）

依据 refactoring-ui 的层级、分组、空状态原则与 endfield-ui 的单强调色、切角、真实数字、细线、机械动效规则，在现有 archive 变体与 QPainter 设计系统内重排。UI-1 已完成（已提交 `c6f94f0`）；UI-2 已完成（阶段 4，已提交 `5c0d339`）；UI-3 已完成（阶段 6，已本地提交）。除 `DECISIONS.md` 已修订的原则外，不改数据模型、只读边界或视觉主题。配套的会话、活动、列表、撤销、拖放、命令面板与阅读器工作包见下；设计约束与排期以本文件的「前置约束」「依赖图」为准。

**UI-1 · 收紧一级与二级入口（低风险，先做，已完成）**

- [x] 左侧增加“浏览 / 整理”分组：“浏览”= 全部馆藏、五个媒体分类、网站书签；“整理”= 合集、未分类。此步不改页面或数据模型。
- [x] 一级导航编号统一为 `01–09` 并对齐 `Ctrl+1–9`（或改用 `Ctrl+0–8`）；快捷键在 tooltip 与菜单右侧可见。
- [x] “继续观看… / 继续阅读”合并为带真实数量的“继续 N ▾”；无记录时隐藏或禁用。所有打开后续对话框的动作统一带省略号。
- [x] “工具 ▾”分为“入库 / 资料与维护 / 查找与阅读”三组；“资料体检…”改为“元数据完整度…”，`馆藏体检…` 改为“文件与目录体检…”。UI-3 迁移前，`合集…` 暂留工具菜单。
- [x] 统一术语：`方案 ▾` → `筛选方案 ▾`；区分“元数据完整度 / 文件与目录体检”以及“虚拟合集 / 混合合集”的用途说明。
- [x] 空态与首启：隐藏无效的筛选、继续、批量动作、详情折叠与零值统计；空态内增加主操作“添加已有文件夹…”，有目录但为空时改为“扫描媒体库”。
- **验收**：1120×680 空库中，空态内至少有 1 个明确主操作，常驻区域不再出现筛选、继续或批量动作；工具菜单按 3 组显示且无省略号或术语不一致；三语、浅深主题、最小窗口与 150% 缩放通过。
- 实现与验证（2026-12-21 实现，已提交 `c6f94f0`）：侧栏 `NAV_BROWSE` / `NAV_ORGANIZE` 分组并显示 `01–09`，MIXED 侧栏显示“合集”、页面标题暂保留“混合合集”（UI-3 过渡）；继续入口合并为单按钮 `_continue_button` + `_continue_menu`；工具菜单按 `TOOLS_GROUPS` 三组；空库隐藏筛选 / 结果 / 详情 / telemetry / continue，并按是否有扫描报告切换主操作“添加已有文件夹…” / “扫描媒体库”与次按钮。回归：`tests/test_ui_entry_tightening.py`、`tests/test_ui_typography.py`、`tests/test_ui_stage1_guards.py`、`tests/test_ui_header_stability.py`、`tests/test_window.py`、`tests/test_window_chrome.py`。

**UI-2 · 让操作跟随当前情境（中等）**

- [x] 筛选区收敛为 `筛选 (N) ▾` + `只看收藏` + 已启用条件 chips + 排序；`标签管理…` 与元数据体检移出筛选区。chips 可逐个移除，“清除全部”保持次操作。
- [x] 增加选中态操作条：`已选 N 项` + `标签…` + `加入合集…` + `匹配元数据…`（适用时含 `标记已看完`）；未选中或动作不适用时隐藏或禁用并说明原因。
- [x] 移除常驻元数据动作条，以及 `批量标签…`、`批量匹配元数据…` 的常驻位置；对应动作只在选中态操作条中出现。
- [x] 明确搜索范围：当前视图筛选与全文搜索使用可见的范围或入口区分，Enter 行为与范围一致；与本清单 P1-2“大库搜索与筛选不阻塞界面”同批验收，避免先改 UI 再返工。
- **验收**：网格上方常驻操作不超过两排（结果计数压入网格标题行，状态与进度只在需要时出现）；选中态操作条只在有选择时出现；5 万条合成库输入不冻结，筛选后选中与滚动位置保持。
- 实现与验证（2026-12-22，已本地提交）：新增 `ui/filter_chips.py`（单条移除 / 清除全部、纯文本 tooltip 摘要）、`ui/selection_bar.py`（显式禁用原因、标签 / 合集 / 元数据 / 标记已看完）、`ui/fulltext_index_dialog.py` 与 `ui/collection_picker_dialog.py`；`main_window_chrome.py` / `main_window_filters.py` 收敛顶部两排并把结果计数移入网格标题行，`main_window_scan.py` 扫描状态仅在运行或错误显示；搜索 Enter 仅筛选当前视图，全文搜索入口独立可见；活动中心接管进度与取消（见 B）；元数据完整度对话框托管 DLsite 同步。测试：`tests/test_ui_stage4_ui2.py`（11 项）与既有窗口 / 目录异步测试。

**UI-3 · 整合工作区与统一命令组件（结构）**

- [x] 按新约定完成一级导航“浏览 / 整理”；`合集` 成为独立工作区，页内二级页签为“虚拟合集 / 混合合集”，虚拟合集管理从工具菜单提升到这里；`未分类` 保留在“整理”。不改两套合集的数据模型、归属规则或只读边界。
- [x] 抽取统一的 Endfield 菜单组件，覆盖“工具”、筛选方案、卡片右键与详情更多菜单：分组标题、右侧快捷键、勾选或当前标记、键盘焦点、悬浮与当前填充一致；不以 QSS 实现，不再依赖基础样式拼外观。
- [x] 卡片增加右键菜单（播放 / 打开 / 阅读、在文件夹中显示、复制路径、加入合集、标签、收藏 / 已看完），与详情“更多”共用命令定义；删除类动作不进入卡片右键。
- [ ] 设置页分组复审（可独立延后）：在不增加一级分区的前提下，复核“元数据与网络 / 来源与搜索”等标题与目录监视、缓存、代理、全文索引的归属；用找入口任务做小样本走查，只移动有证据的项。**本轮未改，保留为可独立延后的后续项。**
- **验收**：`合集` 页内二级页签能完成现有虚拟合集与混合合集全部操作；菜单全键盘可用、读屏可读、当前项不只靠颜色表达；卡片右键与详情动作结果一致；三语、双主题、1120×680、100%–150% 缩放通过并重拍受影响截图。
- 实现与验证（2026-12-22，已本地提交）：新增 `ui/command_registry.py`（`CommandContext` / `CommandSpec` / `CommandResolution` / `CommandRegistry`，`GROUP_ORDER` 顺序 navigation / library / organize / reading / collections / tools / filters，搜索按当前语言标题 + 关键词 + id 多 token AND 且过滤 `destructive=True`）与 `ui/endfield_menu.py`（QPainter / QProxyStyle 菜单：分组标题、细线、右侧快捷键、勾选方框、禁用原因 tooltip、当前 / 悬停 `signal` 填充与四角括号，无 QSS）；工具菜单、筛选方案、卡片右键、详情“更多”、详情路径标签右键均改用 `EndfieldMenu` + 注册表命令。`ui/collections_workspace.py` 将“合集”改为独立工作区：顶部两个切角二级页签“虚拟合集 / 混合合集”切换 `CollectionsDialog(embedded=True)` 与 `MixedCollectionsPage`；嵌入虚拟面板保留创建 / 重命名 / 描述 / 评分 / 成员增删 / 封面 / 删除全部操作，使用紧凑双栏布局与隐藏重复说明，集合 / 成员变更发出 `contentChanged` / `receiptRecorded` 并更新结果计数；成员与全文搜索结果跳转改为打开合集工作区对应页签，保留 `_open_collections_dialog` 兼容旧入口。主窗口进入合集工作区时临时隐藏详情栏与折叠按钮（离开恢复用户偏好），保证 1120×680 全宽且不被挤压；卡片右键与详情“更多”共用 7 个 `item.*` 命令（播放 / 打开 / 阅读、在文件夹中显示、复制完整路径、收藏、加入合集、标签、标记已看完），卡片不注册删除类动作；主窗口窗口级快捷键 14 个（Ctrl+1–9、Ctrl+F、Ctrl+,、Ctrl+K、F1、F5），工具按钮 tooltip 补齐 Ctrl+K / F1 提示。验证：`tests/test_ui_stage6_commands.py` 与既有受影响的 10 个测试文件更新后全量通过；三语 / 双主题 / 100%–150% 缩放共 90 个布局审计（18 组 × 5 surface）0 finding；受影响截图见 `.local/stage6/shots/` 并重拍主窗口浅 / 深色 150% 截图。

#### 持续体验与阅读器工程计划（A–G）

下列工作包 A–G 对应维护者已确认的 7 项需求；阶段 3–6 已依次完成 A、E、B、C、D、G1–G4、PF-5、UI-3 与 F（其中阶段 6 当前位于已本地提交）。它们与 UI-1 至 UI-3 统一排期，不改变现有只读、确认与数据库备份边界。

**已确认的产品决策**（详细条文见 [DECISIONS.md](DECISIONS.md)）

- **会话状态（标准范围）**：默认开启，记住窗口位置 / 大小 / 最大化、详情栏开合，以及现有已会恢复的分类 / 筛选 / 排序；不恢复上次选中条目、滚动位置、搜索词或未保存筛选。设置在“设置 → 界面”提供开关，默认开启；关闭后不再保存并清除已存的窗口状态文件。
- **撤销范围**：仅会话内，重启或下一个冲突写操作后失效；现有整理移动继续使用持久 `move_history` 撤销。每个批量操作必须先有回执；只对语义可安全逆操作的动作提供撤销，不伪造撤销。
- **漫画阅读**：提供“标准 / 沉浸”两种可切换模式，默认沉浸；两种模式都压缩边距并整合底部控制行，沉浸模式把顶栏 / 底栏改为悬浮并自动隐藏，图片画布铺满可用区域；不强制全屏，不改变现有左右键翻页与 Esc 关闭。
- **阅读格式**：新增 **PDF**（固定版式）与 **DOCX**（可重排文本）阅读。PDF 使用缩放预设而非字号选择；TXT / EPUB / DOCX 使用显式字号选择（保留 A− / A+ 微调），沿用全局 `reader_font_size`。在实现验收前，README 与界面文案不得宣称已支持 PDF / DOCX。
- **DOCX 第一版边界**：纯标准库（`zipfile` + XML）读取，保留标题层级、段落、列表、表格文字与阅读顺序，以重排文本呈现；不渲染复杂页面版式、图片、批注、修订与宏，不支持旧 `.doc` / `.odt`。PDF 只读显示，不支持编辑、表单提交或 JavaScript；不重排文字。

**共用工程基础**

- **设置 schema v13（一次迁移完成，已实现）**：新增 `remember_window_state: bool = true`、`library_view_mode: "cards" | "compact" = "cards"`、`reader_comic_immersive: bool = true`；同步字段验证、默认值归一化、`selfcheck` 最低版本断言与迁移夹具。其余新状态放独立 JSON，不新增 SQLite 表。
- **原子 JSON 状态（阶段 3 已实现基础）**：`data/ui_state.json`（schema 1：window x/y/width/height/maximized/screen、detail_panel_collapsed）与 `data/activity.json`（schema 1：活动任务 + 最近 50 条已结束任务摘要，不含媒体名称或绝对路径）。损坏、未知版本或不可写时回退默认值并记录日志，不得阻止启动。
- **统一命令模型**：在 UI-3 抽取 `CommandSpec` 注册表（id、标题键、分组、快捷键、启用条件、执行回调），工具菜单、筛选方案、卡片右键、详情“更多”、命令面板与快捷键帮助共用；危险动作不进入快捷命令面板。
- **阅读器适配层**：新增 `load_docx` / DOCX 文档适配、PDF 页面适配与独立面板；保留 `ReaderDialog` 门面与现有公开属性供测试和调用方使用，再逐步拆出文本、漫画、PDF 三块内部视图。先固定行为测试，再做拆分，避免大爆炸式重写。

**工作包 A · 会话状态与开关**

- 新增 `UiStateStore`（或同等职责的独立存储）读写窗口状态；主窗口构造、显示前按开关加载，显示后按当前屏幕可用区域校验并夹取位置，副屏被拔掉时回落到主屏；最小尺寸仍为 1120×680，最大化状态单独恢复。
- 位置 / 缩放改变用 300–500ms 防抖保存，详情栏开合与关闭时立即保存；写入失败只记日志。开关关闭时停止保存并清除 `ui_state.json`，重新开启后从当前窗口开始记录。现有 `view_state`（分类 / 筛选 / 排序）继续由 settings 保存，不重复搬家。
- 在“设置 → 界面”增加复选开关与说明，三语同步；不恢复选中项、滚动和搜索词（应用仍按既有行为从顶部开始）。
- **验收**：同屏重启恢复窗口位置 / 大小 / 最大化与详情栏；拔掉副屏、改变 DPI 或窗口越界时仍完整可见；关闭开关后重启采用默认 1380×860 居中并清除旧状态；损坏 JSON 不阻止启动。覆盖 `UiStateStore` 纯函数 / 文件测试与离屏窗口测试。
- **阶段 3 完成（2026-12-21 实现，已提交 `c6f94f0`）**：`src/media_library/ui_state.py`（`UI_STATE_SCHEMA_VERSION=1`、默认 1380×860 / 最小 1120×680、屏幕夹取、read / version / invalid / write 容错日志）、`ui/main_window_session.py`（加载 / 夹取 / 400 ms 防抖 / 关闭保存 / 详情栏开合立即保存 / 关闭开关清文件）；`settings.py` schema 13 与设置页“界面”开关；自检 `settings_schema_at_least_13`。测试：`tests/test_ui_state.py`、`tests/test_settings_v13.py`。`library_view_mode` 与 `reader_comic_immersive` 目前仅 schema / 默认值 / 校验，消费分别在阶段 4 / 阶段 5。

**工作包 B · 统一活动中心**

- 以应用级 `ActivityService`（或扩展 `TaskCenter`）维护任务记录：`id / kind / title_key+args / status / done / total / message / started_at / finished_at / error / can_cancel / can_retry`。先以“观察并登记”方式接入现有扫描、混合扫描、元数据、指纹、全文索引与对话框内长任务，不改变调度与并发限制；缩略图预取不进入活动中心，避免噪音。对话框自有的 `JobManager` 可继续调度，但须把生命周期事件汇入同一条记录链；最终迁入同一入口时必须继续遵守 `heavy_disk=1` 等组限制。**阶段 2 同批设计结论（2026-12-21）**：`TaskCenter.jobs`（`JobManager`）与 `TaskCenter.job_event(kind, event)` 已作为统一活动流，kind 覆盖 `scan` / `mixed_scan` / `text_index` / `fingerprints` / `metadata`，取消入口为 `TaskCenter.cancel_*` 与 `JobManager.cancel_job` / `cancel_group`；阶段 3 的 B 最小入口只读取并登记这条事件流，不另建调度器、不先删除旧进度条，完整面板与历史留阶段 4。
- 完成后将已结束摘要写入 `activity.json`，启动时把未完成的旧任务标记为“上次运行中断”；最多保留 50 条，提供清空历史。事件只通过主线程信号更新 UI；取消 / 重试转交给现有 token 或任务入口，不能伪造可重试能力。
- 顶部或网格标题行增加单一“活动 N”入口（不再保留扫描、元数据、全文索引的多套常驻进度条）：打开活动面板，按“运行中 / 最近”显示行，包含真实进度、取消、重试与查看日志入口；失败只显示脱敏摘要，完整路径留在日志。成功完成时入口短时高亮，遵循现有状态色与减少动态效果。
- **验收**：扫描 + 全文索引 + 元数据并发时能看到全部任务并分别取消；一项失败不影响其他任务；结束后摘要写入且重启后仍可查看最近记录；活动 JSON 不含媒体标题、绝对路径或凭据；UI-2 移除常驻进度面板后所有任务仍有可见状态与取消路径。
- **阶段 3 最小入口完成（2026-12-21 实现，已提交 `c6f94f0`）**：`src/media_library/activity.py`（`ActivityRecord` / `ActivityStore` / `ActivityService`，监听 `TaskCenter.job_event`，错误仅存分类键并彻底清空 `message` 与路径，原子 JSON 保留活动 + 最近 50 条结束记录，启动将遗留任务标记 interrupted，取消 / 重试只委托 handler）；`ui/activity_panel.py`（运行中 / 最近行、进度、取消 / 重试 / 查看日志、清空历史）；`ui/main_window_activity.py`（信息栏活动入口、成功 1400 ms 静态闪烁、扫描 / 混合扫描 / 全文 / 指纹 / 元数据取消路由）；`tasks/jobs.py` 发出 `queued` 事件，`tasks/center.py` 增加 `scan_cancelled` / `fingerprints_cancelled` 与 metadata progress 镜像。测试：`tests/test_stage3_activity.py`（9 项）。完整面板与移除旧常驻进度条仍留阶段 4。
- **阶段 4 完整面板完成（2026-12-22，已本地提交）**：`ui/activity_panel.py` 活动行补齐真实耗时 / 进度 meta、结束摘要与脱敏错误分类（未知错误回退为通称，不泄露路径）；`ui/fulltext_index_dialog.py` 作为全文索引唯一开关 / 进度 / 清空入口，原常驻进度条改为仅活动时展示，扫描 / 元数据 / 指纹 / 全文任务统一经“活动 N”入口查看、取消与重试；`ui/main_window_fulltext.py` / `main_window_scan.py` / `main_window_activity.py` 接入单入口并保留 1400 ms 完成闪烁与减少动态效果。测试：`tests/test_stage3_activity.py`（9 项）、`tests/test_ui_stage4_ui2.py` 活动行 / 全文索引对话框 / 扫描状态用例，以及全量回归。

**工作包 C · 卡片 / 紧凑列表视图**

- 新增基于 `QAbstractTableModel` 的紧凑列表模型与 `QTableView`（或经评审的等效虚拟化视图），与现有卡片网格共用筛选、排序、选中集合与详情面板。切换控件放在排序附近，仅用于全部馆藏、五个媒体分类与网站书签；图片页与混合合集页保持专用卡片页，不强行改造。
- 紧凑列表列：标题、分类、状态（可用 / 离线 / 缺失）、评分、收藏、大小、修改时间；表头点击切换升序 / 降序并映射到现有排序键。标签数或元数据完整度若需要计算，必须批量查询 / 预计算，不允许逐行 N+1；第一版可先不显示这两列。
- 视图模式写入 settings v13（`library_view_mode`），切换时按条目 id 保留选中项与当前详情，不清空筛选；横向滚动、列宽、文本省略和键盘选择在三语与 150% 缩放下不裁切。
- **依赖**：必须先完成 P1-2“大库搜索与筛选不阻塞界面”的后台查询与 SQL 侧过滤 / 排序 / 分页；禁止在 GUI 线程全量加载 5 万条后再填表。验证 5 万条合成库切换、排序与筛选不冻结。
- **验收**：卡片 ↔ 紧凑列表切换后筛选、排序、选中、详情一致；表头排序与现有排序菜单结果一致；键盘与读屏能读出表头与单元格；现有网格模型与卡片截图不回归。
- **阶段 4 完成（2026-12-22，已本地提交）**：`ui/library_view.py` 将 `LibraryListModel` 升为 7 列 `QAbstractTableModel`（标题 / 分类 / 状态 / 评分 / 收藏 / 大小 / 修改时间，单元格仅读已加载 `LibraryItem`，无逐行查询），新增本地化表头、`LibraryTableHeader`（排序 signal 填充 + ↑/↓）、`LibraryRowDelegate` 与 `LibraryTableView`（行选择、无网格、按本地化文本算列宽、禁用原生排序）；`filters.py` / `library/service.py` / `bookmarks.py` 扩展排序键并保持表头与菜单 / 服务层结果一致；`main_window_chrome.py` / `catalog.py` / `filters.py` / `detail.py` 接入 `卡片 / 列表` 互斥切换，按条目 id 保留筛选 / 排序 / 选中 / 当前详情（空选中切换不误选首行），异步分页、加载更多与滚动条在两种视图同步；`settings` v13 `library_view_mode` 持久化并在重启恢复，图片页 / 混合合集页 / 收件箱不显示切换。三语 locale 各 1,894 keys。测试：`tests/test_compact_view.py`（8 项，含三语最小尺寸布局审计、书签排序与异步分页）。5 万条复测见阶段 4 验证与 BENCHMARK。

**工作包 D · 批量回执与会话内撤销**

- 在 UI-2 的选中态操作条上建立统一命令结果：`OperationReceipt` 包含动作名、成功 / 跳过 / 失败数量、失败原因分组、是否能撤销。操作后显示单条可关闭回执（必要时可展开详情，完成后被下一条回执替换），不只依赖短时淡出。
- 会话内 `UndoService` 只保留最新 / 有限数量的逆操作令牌；每个令牌记录动作类型、受影响条目、操作前状态、操作后校验值与领域版本。重启清空；任一相关领域的新写入使旧令牌失效；撤销前再次校验操作后状态，不满足时报“已变化，无法撤销”，不覆盖新数据，不支持重做。
- 第一版可撤销范围：批量添加 / 移除手动标签、加入 / 移出虚拟合集、批量标记 / 取消已看完；对应的 `TagService`、`CollectionService`、`PlaybackCompletion` 提供事务内返回前后快照或可逆命令。元数据候选批量绑定如要纳入撤销，必须额外覆盖 provider 字段、来源链接与缓存封面，未完成前只提供回执与重试，不显示“撤销”。整理移动继续链接现有持久 `move_history` 撤销。
- **验收**：每种可撤销命令先保存前后快照，撤销后数据库逐字段恢复且不改动手动 / 元数据标签的来源；重启后撤销入口消失；相关写入后旧撤销被禁用或拒绝；集合被删除 / 条目被移除时给出明确冲突；失败与跳过数量真实，可展开而不能只显示“成功”。
- **阶段 4 完成（2026-12-22，已本地提交）**：新增 `undo.py`（`OperationReceipt` / `UndoOutcome` / `UndoToken` / `UndoService`，会话内存 deque 默认仅保留 1 条，无 redo，只有 `success_count > 0` 才可撤销）与 `ui/receipt_bar.py`（可关闭、可展开失败 / 跳过原因、真实数量与撤销动作）；`TagService` / `CollectionService` / `PlaybackCompletion` 增加领域 revision、前后快照与冲突检测，标签撤销只改 `origin='manual'` 行并保留原始时间戳与重建搜索索引，合集恢复保留成员顺序、时间戳与封面，完成状态快照恢复失败 / 跳过逐条统计；标签 / 合集 / 元数据批处理对话框统一走快照 API 并记录回执，主窗口接入回执条、撤销、重试与冲突提示。元数据批处理仅回执 + 重试，不显示撤销；重启后无令牌。三语新增 `receipt.*` / `undo.error.*` 等键。测试：`tests/test_undo_receipts.py`（8 项）与受影响对话框 / 全量回归。

**工作包 E · 拖放文件夹到导入预览**

- 主窗口与空态接受本地文件夹拖放；`dragEnterEvent` 只接受“恰好一个存在的本地目录”，给出“松开以预览导入，不会移动文件”的覆盖提示；多目录、文件、远程地址或不可读路径显示非阻塞拒绝原因，不打开预览、不改数据库。
- `dropEvent` 只构造路径并打开 `ImportPreviewDialog`；扩展其构造参数 `initial_source: Path | None`，在对话框完成布局后填入来源并触发原有只读 `preview_import`，不跳过预览、不直接写入。取消或失败不留下空根 / 移动记录。
- **验收**：合成目录拖入后预填来源并只做预览；取消、分析失败、导入确认各路径与工具栏打开一致；文件 / 多目录 / 远程 URL 被拒绝；测试断言 drop 本身不调用 `apply_import`、不移动文件；拖放提示三语与键盘替代入口（“添加已有文件夹…”）均可用。
- **阶段 3 完成（2026-12-21 实现，已提交 `c6f94f0`）**：`ui/main_window_drop.py` 的 `validate_folder_drop` 只接受恰好一个存在且可读的本地目录（拒绝 multiple / file / remote / unreadable / unsupported），扫描中拒绝并显示原因；`DropImportMixin` 接收拖放、定位并显示三语覆盖提示，有效 drop 只打开导入预览；`ImportPreviewDialog(initial_source=Path | None)` 在布局完成后预填来源并触发原有只读分析，不跳过确认、不写数据库、不移动文件。测试：`tests/test_import_drop.py`（5 项）。

**工作包 F · 命令面板与快捷键帮助**

- 在 UI-3 完成统一菜单与 `CommandSpec` 后，增加 `Ctrl+K` 命令面板：按当前语言标题 + 关键词搜索，列出分组与当前不可用原因；方向键选择、Enter 执行、Esc 关闭；只包含非破坏性命令，删除不进入面板或仍走原确认流程。
- 增加 `F1` 快捷键帮助（不用会被输入框吞掉的 `?` 作为唯一入口）：按导航、馆藏操作、阅读 / 播放分组列出已注册快捷键；读取同一注册表，禁止手写第二份列表。补齐 `Ctrl+F / F5 / Ctrl+, / Ctrl+1–9` 及新面板快捷键的可见提示。
- **验收**：菜单、卡片右键、命令面板与快捷键帮助对同一动作的名称 / 启用条件一致；三语下可搜索到同一命令；禁用命令给出原因；键盘全程可操作；不出现第三层菜单。若 UI-3 未完成，本包不启动。
- 实现与验证（2026-12-22，已本地提交）：新增 `ui/command_palette.py`（`CommandPaletteDialog` + 自绘 delegate：当前语言标题 / 关键词搜索、分组标题不可选、方向键跨组、Enter 执行、Esc 关闭、禁用项底部显示“不可用：原因”、列表项右侧真实快捷键与勾选标记、当前行 `signal` 填充 + 四角括号，复用 `CommandRegistry.search` 过滤破坏性命令）与 `ui/shortcut_help_dialog.py`（`F1` 两列树按 `registry.grouped(SURFACE_HELP)` 生成导航 / 馆藏操作 / 整理 / 阅读·播放快捷键，快捷键列按实际字宽分配，不手写第二份列表）。`ui/main_window_commands.py` 注册导航、工具、保存筛选与 7 个条目命令及阅读 / 播放帮助项，`_install_shortcuts` 按注册表创建 14 个 `QShortcut`；卡片右键与详情“更多”共用 `_build_item_command_menu`，菜单名称、勾选、禁用原因与执行结果一致。三语 locale 各 1,989 keys。测试：`tests/test_ui_stage6_commands.py`（注册表、菜单、卡片 / 详情同源、命令面板搜索 / 键盘 / 禁用原因 / 破坏性过滤、帮助同源、工作区页签与回执），三语 × 双主题 × 100%–150% 阶段 6 截图与布局审计 0 finding。

**工作包 G · 阅读器：字号选择、PDF / DOCX、沉浸漫画**

**G1 · 可重排文本的字号选择（先做）**

- TXT / EPUB（以及 G2 的 DOCX）在现有 A− / A+ 与 `reader_font_size`（11–36，默认 17）基础上增加显式下拉预设：14 / 17 / 20 / 24 / 28 / 32；当前值始终可见，A± 以 2 为步长微调并同步下拉，保留行距与版心控件，设置仍是全局偏好。
- 正文、搜索高亮、阅读进度定位继续使用同一字号与文档偏移；PDF 不显示文字重排字号控件，改为缩放预设。**验收**：下拉与 A± 同步且边界禁用正确；切换后行高、版心与偏移定位正常；重启保留；三语布局不撑宽标题栏。

**G2 · DOCX 阅读**

- `READER_EXTENSIONS`、`load_book`、文件选择器过滤、`discover_readable_files`、继续阅读入口全部加入 `.docx`。用标准库读取 ZIP 与 `word/document.xml`，按顺序解析标题、段落、列表、表格文本与换行，生成 `BookContent` 章节与目录；限制归档大小、条目数、文本总长并防止 ZIP 炸弹，损坏 / 加密 / 缺主文档时返回可读错误。
- 第一版不保留字体 / 颜色 / 图片 / 批注 / 修订 / 宏，不支持 `.doc` / `.odt`；在 README、发布说明与已知限制中写明。如要把 DOCX 纳入全文检索，必须复用同一受上限保护的文本提取器并单独验收，不能直接无上限读取。
- **验收**：合成 DOCX（标题、多段、列表、表格、中文）可打开、切章、保存 / 恢复进度并出现在继续阅读；ZIP 炸弹与坏文件被拒绝且不崩溃；不引入新的运行时依赖。

**G3 · PDF 只读查看**

- 复用 PySide6 已包含的 **QtPdf / QtPdfWidgets**（不在运行时新增 pip 依赖），新增只读 `PdfReaderView`：打开、连续滚动、上一页 / 下一页、页码、适合整页 / 适合宽度 / 100% / 125% / 150% 缩放、损坏 / 加密 PDF 错误态；阅读位置以独立 PDF locator 保存页码与滚动比例并接入继续阅读。禁用表单、链接跳转与 JavaScript；不提供编辑、批注或文字重排字号。
- `packaging/media_library.spec` 显式收集 QtPdf / QtPdfWidgets 及其 DLL，并在 `--self-check` 增加 `pdf_available` / 版本检查；更新 `THIRD_PARTY.md`（QtPdf 随 PySide6 分发）与打包说明。**先做冻结版读取样本 PDF 的可行性验证，失败则停在调研并报告，不把新依赖直接打进发布包。**
- **验收**：文本 PDF 与扫描图像 PDF 均可读取，页面导航 / 缩放 / 位置保存与继续阅读正常；加密 / 损坏文件不崩溃；冻结版自检与隔离安装包含 QtPdf；无 PDF JavaScript / 表单行为。PDF 全文索引与搜索不在本批范围。

**G4 · 漫画标准 / 沉浸模式与底部控制行**

- 保留 `QDialog` 窗口，不强制系统全屏；新增“沉浸阅读”开关，默认沉浸，偏好写入 settings v13 的 `reader_comic_immersive`。沉浸模式下顶栏与底部控制改为悬浮在画布上的覆盖层，默认空闲约 2.5 秒后隐藏，移动鼠标 / 点击 / 方向键时重新显示；标准模式仍保持可发现性。两模式都压缩外边距（24 → 8/12 量级），底部把上一页、页码、下一页与进度合为一条紧凑控制行，不挤占图片布局高度。
- 以当前离屏基线（1100×800，漫画页 `page_label` 约 1052×639，占客户区高度 79.9%）为对照：沉浸模式目标画布高度占比 ≥95%，标准模式 ≥85%；在 880×620 最小尺寸与 150% 缩放下不裁切、不遮挡关键控件。图片保持 KeepAspectRatio，不新增旋转 / 裁剪 / 缩略图；左右键、PgUp/PgDn、Home/End、Esc 行为保持，模式切换后重新计算缩放并保留当前页与进度。
- **验收**：切换模式不丢当前页、不误触翻页；悬浮控制可键盘聚焦、鼠标可点击，隐藏时不阻挡翻页与滚动；缩放 / Resize 后缓存正确失效；控制行在三语下不溢出；截图同时覆盖标准 / 沉浸、浅 / 深主题与最小窗口。

> **G1–G4 / PF-5 实施进展（2026-12-22，已本地提交）**：
> - **G1**：`reader_dialog.py` 增加 `FONT_PRESETS=(14,17,20,24,28,32)`、字号 `QComboBox`（位于 A− / A+ 之间）与 `_sync_font_preset_combo()`；A± 2 px 微调同步下拉，始终包含并显示当前字号（11–36 边界禁用），设置继续写 `reader_font_size`；漫画 / PDF 隐藏文本字号控件；三语新增 `reader.font_preset_*`。
> - **G2**：`reader.py` 新增 `load_docx` / `DOCX_EXTENSIONS`，用标准库读取 ZIP 与 `word/document.xml`，解析 Heading1–6 / 标题 / Title / outlineLvl、段落、`w:br`、tab、列表 `w:numPr` 与表格文本，生成 `BookContent` 章节与目录；校验条目数（2048）、累计解压大小（128 MiB）、单成员（32 MiB）、文本总长（2,000,000 字符）、ZIP 加密标志与 DOCTYPE / ENTITY，坏包 / 缺主文档返回可读 `ReaderError`；文件选择器、`discover_readable_files`、继续阅读接入 `.docx`；第一版不保留字体 / 颜色 / 图片 / 批注 / 修订 / 宏，不纳入全文索引。
> - **G3**：先用 `QPdfWriter` 样本 + PyInstaller onefile 最小探针确认 QtPdf / QtPdfWidgets 冻结运行成功（`pdf_probe_ok True`，exit 0）。新增只读 `PdfReaderView`（`QPdfDocument` + `QPdfView` 连续滚动、上一页 / 下一页 / 页码、`fit_page` / `fit_width` / `100` / `125` / `150` 缩放预设、损坏 / 加密错误态、吞掉左键链接 / 表单），`load_book` 仍拒绝直接解析 PDF，由 `ReaderDialog` 以独立 `pdf` locator（页码 + 滚动比例）保存与恢复；`selfcheck.py` 增加 `pdf_available` / `qtpdf_version` 并列入 required；`packaging/media_library.spec` 显式收集 `PySide6.QtPdf` / `PySide6.QtPdfWidgets`。完整便携构建与冻结自检结果见 `HANDOFF.md`；加密 PDF 测试以 `passwordRequired` 信号路径模拟。
> - **G4**：`ReaderDialog` 读取并写回 settings v13 `reader_comic_immersive`（默认沉浸）；新增“沉浸阅读”可勾选按钮；标准 / 沉浸两模式外边距均为 8 px，漫画标题采用 18 px `readerComicTitle`（`endfield_polish` 已登记），底部一条控制行整合上一页 / 页码 / 下一页 / 进度与模式开关；沉浸模式顶栏与底部控制为悬浮 `_OverlayBar`（panel + rule 自绘）、空闲 2.5 s 自动隐藏，鼠标移动 / 点击 / 方向键 / Home / End / 翻页按钮重新显示，隐藏时不阻挡画布点击与翻页；模式切换保留当前页与进度并重新计算 KeepAspectRatio 缩放，Resize 后 `_scaled_target` 缓存正确失效。实测 1100×800 标准 88.5% / 沉浸 98.0%，880×620 标准 85.2% / 沉浸 97.4%；离屏 1.0 / 1.5 缩放 × 三语 × 双主题 × 最小 / 基线窗口共 48 组截图与边界审计 0 溢出（`.local/stage5/comic_shots_1`、`comic_shots_1_5`）。
> - **PF-5**：`ImageViewerDialog` 将 `load_qimage` / 邻图预读移入单线程有界 `QThreadPool`，增加 4 MiB 以上大图的预览 → 全尺寸两阶段、请求代次 + 取消令牌丢弃过期结果、缓存同时受限条数 5 与 192 MiB 字节上限、关闭时取消队列与在途结果；漫画 `_load_comic_page` 的读取 / `QImage` 解码 / 缩放移入 2 线程有界 worker（`_ComicDecodeTask`），UI 显示载入占位并仅在当前页代次匹配时应用结果，失败只影响当前页、仍可继续翻页；PDF 使用 `QPdfDocument` 异步状态与载入占位，页面未就绪不阻塞 GUI 线程；关闭阅读器 / 查看器取消在途结果。

#### 性能工程补充（PF-1–PF-6）

性能包与数据 / 查询待办、工作包 B / C / G 互补，不重复计列；实施状态如下。

> **实施进展（2026-12-21）**：阶段 2 性能包已全部完成、验证并本地提交为 `18301bd`：PF-1 绘制线程零 I/O / 异步封面与缩略图、RV-4 / RV-5 / RV-6 收尾；PF-2 统一 `JobManager` 调度、全局 `heavy_disk=1` / `cover_art=2`、队列上限、优先级、取消与工作包 B 同批设计；PF-3 连接快速路径、根解析缓存、SQL 排序分页 / 精简计数与 revision 徽标缓存；PF-4 延迟启动扫描、启动分段计时与基准分段；PF-6 基准脚本补充异步分页 / 输入阻塞 / 徽标 / 模型刷新 / 启动分段指标，5 万条改后数据见 BENCHMARK。PF-5 仍随阶段 5 的 G4 实施。
>
> **阶段 3 进展（2026-12-21 实现，2026-12-22 本地提交 `c6f94f0`）**：A 会话状态（settings v13 + `ui_state.json`）、UI-1 入口收紧、E 拖放文件夹导入预览、B 最小活动入口均完成；全量验证 1079 passed / 4 skipped，Ruff check / format、mypy 160 files、`check_release.py` 与 quick UI 预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage3.json`）。未 push、未打新 tag。

**优化前证据（PF-1 / PF-4 已完成项据此验收）**

以下为实施前基线（行号以 v1.17.0 `177721e` 为准），相关已完成项见各包“已实现”与本节开头的实施进展。

- 现有基准是合成数据的服务层 / SQLite 结果（5 万条列表约 0.97 s，进程峰值 RSS 302.6 MB），不含 Qt 模型刷新、卡片绘制、缩略图解码与真实磁盘 I/O。
- 卡片 paint 路径会调用缩略图缓存并解码 / 缩放 `QPixmap`；主网格只预取前 200 个封面，图片和混合页则为全部封面排任务（[library_view.py:484](<../src/media_library/ui/library_view.py#L484-L521>)、[main_window_catalog.py:208](../src/media_library/ui/main_window_catalog.py#L208)、[card_page.py:154](../src/media_library/ui/features/common/card_page.py#L154)）。
- 每个页面 / 对话框各自创建 `JobManager` 并直接投递到全局线程池，组并发限制与待执行队列不是应用级；页面切换或关闭不会整体降级旧封面任务（[jobs.py:169](../src/media_library/tasks/jobs.py#L169)）。
- 每次 SQLite 连接都会执行迁移表检查 / DDL；列表构造每个条目时解析封面来源，存在封面时最多做多次 `is_file`；徽标集合在每次列表查询中重新读取（[database.py:882](../src/media_library/database.py#L882)、[covers.py:132](../src/media_library/metadata/covers.py#L132)、[catalog_controller.py:21](../src/media_library/ui/controllers/catalog_controller.py#L21)）。
- 图片页与混合页在 `MainWindow` 构造时即初始化并刷新；图片查看器在当前线程解码当前图，并同步预解码左右相邻图片（[main_window.py:182](../src/media_library/ui/main_window.py#L182)、[image_viewer.py:555](../src/media_library/ui/image_viewer.py#L555)）。

**PF-1 · 绘制路径零 I/O：异步封面与缩略图（P1，已完成）**

- `paint()` 只读内存缓存，不执行 `Path.stat`、缩略图生成、`QPixmap` 读取或缩放；缓存未命中时画占位 / 旧图，并把可见范围（含少量预取邻域）交给后台，完成后只通知对应可见行更新。
- 以可见索引范围驱动预取；替换“统一只预取前 200 项”和“为全部封面立即入队”。封面任务使用稳定 key、单飞与合并，页面切换 / 关闭 / 筛选变化可取消旧请求；内存缓存按字节预算或按项 LRU 限制，不无限积累。
- 验收：用 I/O 探针断言 `paint()` 调用期间零文件读写 / 解码；5 万条网格连续滚动不出现 >50ms 的长任务（目标机实测），冷缩略图生成不阻塞输入与滚动；选中 / 翻页后的缓存刷新正确，缺文件与损坏封面安全降级。
- 已实现：内存 `QPixmap` 缓存 + `CoverArtLoader` 后台队列（稳定 key、单飞、2 并发、按 TTL 后台校验源文件变化、失效重排）；`paint()` 只查内存并排队，图标也走同一异步路径；主网格前 200 项预取与图片 / 混合页全量封面队列已移除。回归：`tests/test_cover_loader.py` 与 `tests/test_library_view_polish.py` 的慢缩略图 / 缓存命中测试。
- 阶段 2 收尾（2026-12-21，已提交 `18301bd`）：RV-4 `invalidate(source=...)` 只取消 / 清理匹配来源并在变化时通知重绘，未指定来源时递增 generation 取消全部；RV-5 缓存 key 与解码尺寸乘以设备像素比，`LibraryCardDelegate.paint()` 从实际 widget 取 DPR 贯穿 `_paint_cover` / `_cover_pixmap`，图标按 `pixmap.devicePixelRatio()` 折算逻辑尺寸；RV-6 `ThumbnailCache.get_or_create` 按目标路径 singleflight（等待者最多 30 s 后复查目标），失败 / 取消不写 `(0,0)` 负缓存而保留有效旧项或等待下次重试，删除无生产调用方的 `TaskCenter.prefetch_thumbnails` 与旧预取 worker / 测试。新增回归：`tests/test_cover_loader.py`（DPR 解码、source-only 失效、坏图真实签名负缓存、最新请求优先）、`tests/test_thumbnails.py`（无 prefetch 入口、并发 singleflight 仅解码一次）。

**PF-2 · 应用级 I/O 调度、优先级与背压（P1，已完成阶段 2 范围，与工作包 B 合并设计）**

- 用应用级 `TaskScheduler` 统一承接长任务与缩略图任务，优先级分为交互可见（当前选中 / 邻域）、可见缩略图、后台扫描 / 索引 / 指纹 / 元数据；保留现有组限制，但让 `heavy_disk=1`、缩略图并发上限在应用范围内生效，而不是每页面各有一份。
- 为队列设置上限、去重与最新请求优先；扫描 / 索引等可安全取消的后台任务在用户开始滚动、打开大图或对话框时降低优先级或暂停继续派发；取消 / 关闭页面及时清理未执行任务。活动中心只观察同一调度器，不另建一套状态。
- 验收：同时运行扫描、全文索引、缩略图补全与图片页切换时，可见交互优先且不重复排队；队列长度有硬上限，取消后任务不再继续占线程；heavy_disk 全局并发始终为 1；不因优先级调度饿死后台任务。
- 复审跟进：RV-3（每 delegate 封面加载器与旧尺寸 key 队列并入本包）、RV-6（失败负缓存签名、缩略图单飞、清理 `prefetch_thumbnails`）。
- 阶段 2 实现（2026-12-21，已提交 `18301bd`）：`JobManager` 增加 `JobSpec.priority`（数值小者优先）、`preserve_result_on_cancel`、单队列待执行上限 128 与进程级 `_GLOBAL_GATE`（跨所有 `JobManager` 共享 `heavy_disk=1`、`cover_art=2`）；默认组限制增加 `metadata=1`，并补齐 `set_group_limit` / `cancel_group` 的即时派发与挂起取消测试。`TaskCenter` 将扫描（`scan:library`，优先级 20）、指纹（`fingerprints:refresh`，30，取消保留结果）与元数据同步（`metadata:sync`，40，`group=metadata`，使用 `_TokenCancelEvent` 桥接 `CancelToken` 与旧取消事件）统一迁入 `JobManager`，移除原生线程池 `_MetadataWorker` / `_ScanWorker` 与缩略图预取 worker；全文索引任务优先级 50、混合扫描 25、目录查询 10。`CoverArtLoader` 任务优先级按请求序号递减（最新请求优先）、失败 / 取消不写 `(0,0)` 负缓存、`cancel_outstanding()` 在列宽变化时取消旧尺寸在途任务而不清空已完成 LRU 缓存。回归：`tests/test_jobs.py`（跨 Manager `heavy_disk=1` 串行、全局 `cover_art=2` 上限、队列上限与优先级、取消挂起任务、`set_group_limit` / `cancel_group`）、`tests/test_cover_loader.py`（最新请求优先、列宽取消、DPR / source 失效 / 负缓存）、`tests/test_thumbnails.py`（singleflight 与无 prefetch 入口）、`tests/test_tasks.py`、`tests/test_catalog_async.py`。B 的最小活动入口设计结论见工作包 B（阶段 3 只观察登记 `TaskCenter.job_event`，不另建调度器）。

**PF-3 · SQLite 与查询投影降耗（P2，已完成）**

- 将数据库连接成本与迁移解耦：启动 / 首次连接执行完整迁移，后续连接仍做轻量 schema 版本保护与必要异常重试，但避免每次连接重复建表 / 提交；保持短连接策略与 Windows 文件不长期占用。
- 缓存根目录解析结果，并按根集合 / 卷状态变更失效；将“封面文件是否存在”从全量列表投影中移出或持久化缓存，只在可见条目渲染或封面变更时解析，避免 5 万条列表对文件系统做无界探测。
- 徽标映射（内置图片合集 / 混合合集归属）按写入修订缓存，列表查询只读缓存版本；SQL 推送过滤 / 排序后，根据真实 `EXPLAIN QUERY PLAN` 增加必要复合索引（例如分类 + 收藏 / 评分 / 缺失状态），不盲目为每列建索引。
- 验收：5 万条 `list_items` 的服务层基准不慢于当前基线并记录调用次数与文件系统探测次数；正确性测试覆盖根移动 / 拔盘、封面删除 / 替换、合集归属变更；任何缓存失效遗漏不得显示旧封面、旧归属或旧状态。
- 阶段 2 实现（2026-12-21，已提交 `18301bd`）：`Database.connect()` 对已是最新 schema 的数据库走版本快速路径，避免每次短连接重复执行迁移检查 / DDL；`LibraryService` 缓存根目录解析并在扫描 / 根集合变化时清理，分页 / 加载更多查询下推 SQL 排序与 `LIMIT`（`CASEFOLD` 用确定性标量函数逐行求值，避免 Python collation 在 5 万行排序时逐次回调；全量 `list_items(limit=None)` 保留较快的 Python 排序路径），`count_only` / `query_items_page` 单独计数并只对当前页条目解析封面来源，无封面列的行跳过封面解析、列表构造复用一次 `covers_dir`；计数查询使用精简 `_COUNT_FROM`，跳过投影专用 metadata / cover LEFT JOIN；`CatalogController._badge_sets()` 按合集 / 混合合集 revision 缓存，revision 不存在时才查询。结合真实 5 万条合成库执行 `EXPLAIN QUERY PLAN` 评估：分类过滤使用既有 `idx_library_items_category`，混合隐藏 / 标签 / 可用性走对应索引，默认排序的 `effective_title` 表达式无法由普通复合索引消除临时排序，因此不新增 schema v25 复合索引（schema 保持 v24，避免无收益迁移）。验证：`tests/test_incremental_indexing.py` 校验同目录封面列表只扫描一次，`tests/test_library.py` / `tests/test_catalog_async.py` 覆盖排序分页、徽标缓存失效与根解析。验收证据（5 万条服务层最终基准）：`list_items` 全量 **0.8896 s**（改前 0.9681 s）、`list_query_fts` 0.0303 s（改前 0.0351 s）、仅元数据查询 0.0285 s（改前 0.0342 s）、仅收藏 0.0387 s（改前 0.0462 s）、仅可用 0.8991 s（改前 1.0617 s），均不慢于基线；同库 `EXPLAIN QUERY PLAN` 与 5 万条 `query_items_page` 单页耗时见 [BENCHMARK.md](BENCHMARK.md)。

**PF-4 · 启动与首屏按需初始化（P2，已完成）**

- 图片页、混合页只在首次进入对应一级入口时构建 / 刷新；`MainWindow` 构造只建立主壳与必要模型，不在启动时调用图片根扫描或合集刷新。启动扫描、混合扫描、指纹与全文索引保持原有后台行为，但延迟到首帧显示后的空闲时机，避免与首屏绘制争磁盘与 GIL。
- 新增启动计时段（进程开始 → bootstrap → 主窗口构造 → show / 首帧）并写入本地日志；不引入遥测。用同机冷启动 / 二次启动对比，验收“首帧不因未访问页面或后台任务额外阻塞”，并保证把图片 / 混合页首次打开的延迟控制在单次数据加载的可解释范围内。
- 已实现：`MainWindow` 不再在构造时创建图片页与混合页；两者首次访问 / 恢复该分类时才实例化并刷新（`defer_load` 避免重复扫描），回归：`tests/test_window.py::test_secondary_workspaces_are_built_only_when_opened`。
- 阶段 2 收尾（2026-12-21，已提交 `18301bd`）：启动扫描 / 混合扫描改为 `showEvent` 后单个 owned `_startup_timer` 驱动的 `_startup_phase` 状态机：show 后 0 ms 记录 `first_frame`、写启动分段日志（`Startup timing: process->bootstrap ... total`），再延时 50 ms 才调用 `_start_scan()` / `_start_mixed_scan()`；`closeEvent` 停止 timer。`app.py` 记录 `PROCESS_STARTED_AT`，`AppContext.startup_timing` 写入 `process_started` / `bootstrap_finished` / `window_constructed` / `shown` / `first_frame` / `background_started`；`scripts/benchmark_ui.py` 启动探针与进程内分段输出冷 / 热启动各段耗时，不引入遥测。回归：`tests/test_window.py`、`tests/test_scan_rules_dialog.py`、`tests/test_tasks.py`、`tests/test_jobs.py` 与 `tests/test_benchmark_ui.py`。

**PF-5 · 大图、漫画与 PDF 的解码异步化（P2，随 G 阅读器，已完成）**

- 图片查看器把 `load_qimage` 与相邻图预读移出 GUI 线程，按字节限制缓存，只预解码下一张 / 上一张中最少需要的一张，先显示可用预览再完成全尺寸；快速连续翻页用请求代次丢弃过期解码。
- 漫画 `_load_comic_page` 的字节解码与缩放移入有界 worker，保留当前页一致性；PDF 渲染使用 QtPdf 的异步就绪信号，页面未就绪时显示占位而不是阻塞主线程。任何失败只影响当前页并允许继续翻页。
- 验收：4K / 8K 图片切换时界面不冻结，连续翻页的 p95 时间可复测；缓存内存有明确上限且不随翻页增长；关闭查看器 / 阅读器后取消在途解码；现有缩放、位置保存、翻页与错误态测试不回归。
- 已实现（2026-12-22，随阶段 5 提交 `b373f8d`）：见上方“G1–G4 / PF-5 实施进展”与 `tests/test_image_viewer.py` / `tests/test_reader_dialog.py` 的 PF-5 回归（离屏线程、占位态、代次丢弃、关闭取消、192 MiB 字节上限、预览 → 全尺寸）。

**PF-6 · 可复现的 UI 性能基准与预算（P1，已完成基线）**

- 新增 `scripts/benchmark_ui.py`（离屏模型可自动运行，真实桌面另做冒烟）：记录环境、样本数、重复次数，覆盖冷 / 热启动到首帧、主窗口构造、5 万条模型重置 / 筛选提交、卡片 paint、缩略图冷 / 热、输入到结果 p95、紧凑列表切换、图片 / 漫画翻页、RSS 与封面缓存内存。
- 基准结果单独写入 BENCHMARK 的“UI / 交互测量”一节，不再混用服务层数字下结论；CI 运行小规模快速回归（超过约定退化阈值才失败），完整 5 万条由维护者在本机 / 计划任务运行。每个 PF / UI / 阅读器包先记录改前基线，再以相同脚本验收改后结果。
- 验收：脚本可重复运行，代码 / 模式 / 数据规模与机器环境均写入结果；无明显抖动或可解释并记录；不采集遥测，不上传任何本地数据。
- 已实现（2026-12-21）：`scripts/benchmark_ui.py`（`--quick --check-budgets` 13 项宽松阈值、`--items 50000` 完整档，JSON 记录环境 / 样本 / 重复 / 未实现能力）；`tests/test_benchmark_ui.py` 覆盖预算判定与 quick 冒烟；CI 在 pytest 后运行 quick 门禁。5 万条基线摘要已写入 [BENCHMARK.md](BENCHMARK.md)「UI / 交互测量」，原始 JSON 保留在 `.local/ui_bench/benchmark_ui_50000.json`。基线显示输入到结果 p95 2.91 s、筛选提交 2.48 s（P1-2 的改前依据）；紧凑列表切换 / 漫画翻页在基线时未实现，JSON 中明确标注。
- 阶段 2 适配（2026-12-21，已提交 `18301bd`）：基准脚本适配大库异步分页：等待 `catalog_query_active()` 结束，分别输出输入事件主线程阻塞（`search_input_*`）、输入到结果分布（`search_result_p50/p95/max`）、筛选提交主线程阻塞与结果耗时、最长主线程应用切片、Qt `set_items` 刷新耗时、徽标冷 / 缓存 / 当前页应用耗时、筛选结果总数与首屏行数、是否包含加载更多（默认否，另以 `catalog_load_more_ms` 单独测一页追加）、显式一页加载更多耗时，以及冷 / 热启动分段（进程→bootstrap→窗口→show / 首帧→后台启动延迟）。quick 300 条仍走同步路径，预算门禁通过（`.local/ui_bench/benchmark_ui_quick_stage2.json`，`budgets_ok=true`）。
- 阶段 3 复测（2026-12-21，已提交 `c6f94f0`）：quick 300 条 `--check-budgets` 通过，结果写入 `.local/ui_bench/benchmark_ui_quick_stage3.json`（`budgets_ok=true`）；未改变调度与查询路径，作为后续阶段对比基线。
- 阶段 4 复测（2026-12-22，工作树）：脚本新增 `compact_view_switch_ms` / `compact_sort_*` / `compact_filter_*` 指标并移除紧凑列表“不可用”标记；quick 300 条 `--check-budgets` 通过（`.local/ui_bench/benchmark_ui_quick_stage4.json`）；5 万条完整档写入 `.local/ui_bench/benchmark_ui_50000_stage4.json`，卡片↔紧凑切换 25.0 ms / 11.6 ms、紧凑表头排序总 375.7 ms（主线程最长切片 98.8 ms）、紧凑筛选总 1,158.1 ms（含防抖，主线程最长切片 95.2 ms），异步分页保留 300 行首屏。详细数值与说明见 BENCHMARK。

#### 统一验证与门禁

- 固定验证：`tests/test_ui_layout_audit.py`、`tests/test_ui_stage1_guards.py`、`tests/test_ui_typography.py`、`tests/test_ui_list_rows.py`、`tests/test_status_feedback.py`、`tests/test_settings.py`、`tests/test_selfcheck.py`、`tests/test_reader.py`、`tests/test_reader_dialog.py`，以及对应新增工作包测试；`scripts/ui_layout_smoke.py` 在真实 Windows 100 / 125 / 150% 缩放下运行，再按需运行截图审计，目视检查浅 / 深主题与三语。
- 新增交互至少覆盖快捷键映射、空态主操作、选中态操作条显隐、菜单分组与键盘导航；任何设置 schema 变更同时更新迁移夹具与自检断言。
- 最终在 1120×680、三语、浅 / 深主题、100%–150% 缩放下验收；PDF / DOCX 与 QtPdf 打包在冻结版自检中单独列出；PF 变更同时保存 PF-6 的改前 / 改后结果。
- **文本适配与对比度守卫（RV-17，2026-12-22 已落地）**：`audit_sibling_overlap` 只查兄弟控件重叠，不足以发现裁切、缺字与对比度问题（RV-7–RV-10、RV-14 即漏网项）。新增两类守卫：① 文本适配——QPushButton / QLabel 的 `text_width` 与可用宽、`WrappedLabel.heightForWidth` 与实际高度、`QTextLayout` 字形覆盖（`.notdef`）探针；② 对比度——普通 / 选中 / 禁用 × 浅 / 深的实际前景 / 背景 token（含选中态行内子控件、空星、容量条等非文本控件）。扫描面：三语 × 浅 / 深 × 100% / 125% / 150% × 1120×680 / 1280×800。`tests/test_ui_layout_audit.py` 31 项与 `scripts/ui_layout_smoke.py` 一并作为固定门禁。
- **文案（locale）改动**：只改 `locales/{zh_CN,en,ja}.json` 的值，不改 key 与占位符；三语同步（当前各 **2,009 keys**）并过 `tests/test_i18n.py` 与文本适配守卫；日语用字以 [JAPANESE_UI_TERMINOLOGY.md](JAPANESE_UI_TERMINOLOGY.md) 的「废弃」列 0 命中与片假名占比 ≤20% 为守卫（P2-4 落地）。
- 每个批次保持可运行、可演示、可回滚，不与其他功能开发混在同一提交；性能包不改变功能批次的范围，但涉及用户可见节奏的结果必须与对应功能同批验收。

## 其他候选方向（非承诺）

- **真实大库与目标机器验收**：在目标机器上以真实数万条馆藏复测扫描、列表模型刷新 / 绘制、缩略图与全文索引；根据结果继续评估列表虚拟化、分页与增量渲染。
- **维护与整理工作流**：批量移动预览 / 进度 / 取消、重复与相似结果的人工决策流程（仍保持不自动删除）；馆藏体检的错误恢复与日志可见性。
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