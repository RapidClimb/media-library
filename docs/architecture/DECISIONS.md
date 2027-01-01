# 已确认的产品与技术决策

> 记录已经与已确认的范围与技术边界，后续迭代不应悄然偏离。更新于 2026-12-25（补充 N-13 重复 / 相似图片成对决策流落地口径与 N-12 游戏包落地口径；2026-12-24 记录 N-04 / N-12 会话内撤销白名单扩展与发布图范围拍板；2026-12-23：v1.17.1 已发布并包含 N-01 图片查看器；代码签名决定不签名；UI 信息架构与体验工程约定修订）；2027-01-01 补充 §33 分层解耦与依赖守卫。

## 1. 产品范围

- 仅支持 Windows 10/11 x64；技术栈 Python 3.14、PySide6、SQLite、libmpv。
- 六个馆藏大类：游戏、番剧、视频、图片、音声、网站书签；番剧与普通视频分开。
- 界面为左侧导航 + 封面网格 + 右侧详情 + 搜索 / 筛选；原创 工业机能风，不复制外部素材。
- 三语界面（简体中文 / English / 日本語）实时切换，元数据保留原文。
- 仓库 `RapidClimb/media-library`，许可证 **GPL-3.0-only**。

## 2. 安装、目录与数据

- 正式安装到用户选择的本机可写目录，每用户安装、无需管理员；默认选第一个非系统固定硬盘的 `\MediaLibrary`，已有安装沿用旧目录。
- 安装根即数据根：`app\` 程序；`data\`（`library.db`、`config.json`、`covers\`、`logs\`、`backups\` 等）；`待整理\`、`游戏\`、`番剧\`、`视频\`、`图片\`、`音声\`、`混合合集\`。
- 升级只替换 `app\`；卸载不删除 `data\` 与媒体目录；书签不建文件夹。
- 开发运行数据在 `.dev-home\`（忽略）；隔离验证使用 `.local\` 下独立 `MEDIA_LIBRARY_HOME`。
- 真实媒体路径以“卷标识 + 相对路径”记录；移动盘未连接时离线显示并保留历史 / 封面，不删记录。

## 3. 扫描、安全边界与维护

- 启动扫描 + 手动重扫；不做实时监控。
- 扫描只读、不递归拆散游戏内部；辅助程序（崩溃报告器、通知助手等）忽略；扫描规则可按根编辑名称 / 扩展名忽略列表。
- 移除目录不会删除本地文件，但会级联删除条目关联数据与索引；保留用户数据或明确提示损失范围的改进已列入 [ROADMAP.md](../ROADMAP.md) P1。缺失条目可恢复；馆藏体检与根重定位必须用户确认。
- 导入预览只读分析并给出建议，确认后才写入；所选主程序只在游戏分类导入时写入默认启动动作（不覆盖已有默认）。
- 安全移动：同盘优先重命名；跨盘复制到临时名并逐项校验后落成最终名再删来源；不覆盖同名文件；整项移动不拆分；记录写入 `move_history`，支持撤销。
- 批量操作先给回执，只对可安全逆转的动作提供会话内撤销；撤销不跨重启且被后续冲突写入作废；整理移动继续使用持久 `move_history` 撤销。
- 只读工具不提供删除 / 清理：磁盘统计、重复文件（完整 SHA-256 字节相同）、相似图片（dHash 分组参考）。
- 当前「待整理」入口保留并以「未分类」承接原能力；「混合合集」为独立一级目录，可扫描 `混合合集\` 或引用已有馆藏而不移动文件。

## 4. 元数据与来源边界

- 字段优先级：`手动 > 本地只读 > 在线来源 > 占位`；有效标题参与展示与搜索，磁盘文件名不变；手动字段、手动标签不被重刮覆盖。
- 在线元数据不随扫描或启动写入；通用来源候选需用户确认，DLsite 只在用户明确发起获取后写入，均不覆盖手动字段；打开对话框、扫描、启动都不自动联网。
- 在线来源：Steam、Bangumi、VNDB、可选 TMDB（公开接口）；DLsite 通过公开只读社区 API `https://dlsite.null-base.com/v1/works/{RJ}` 手动获取；IGDB 仅保留未配置占位。
- DLsite 边界：不登录、不用账号 Cookie、不绕过年龄 / 验证码、不抓取商品页、不自动批量轮询；仅游戏 / 番剧 / 音声且单 RJ 条目可获取；请求串行、间隔 ≥10 秒，403 / 429 停止整批；null-base 非官方、无 SLA，失败不回退直连 DLsite。
- TMDB API Key / Token 仅保存在 Windows 凭据管理器 `MediaLibrary/tmdb-api-key` 或环境变量，不写入 `data/config.json`、日志、仓库或测试。
- 本地元数据只读取条目目录**顶层**文件（NFO / ComicInfo / EPUB OPF / 音频标签 / LRC / 同目录封面），不递归子目录；内置派生预设名随界面语言显示，用户改名后保持自定义名。
- 标签类型固定为 DLsite 7 个ジャンル分组 + 应用内部 `dlsite_genres`；不预装官方标签库、不联网同步；每个标签单 `kind`，手动 / 元数据来源分离。

## 5. 播放、阅读与搜索

- 视频 / 番剧 / 音声统一内嵌 libmpv；图片在程序内用 Qt / Pillow 查看，不计时长。
- 游戏从本程序启动时通过 Windows Job Object 跟踪进程树计时；退出程序不杀游戏，退出后的时长不计入。
- 播放记录只在会话结束后写入；完播阈值 95% 或引擎结束。
- 阅读器支持 TXT、无 DRM EPUB、DOCX、只读 PDF 与 CBZ / ZIP 漫画（阶段 5 已实现并验收，见 [ROADMAP_HISTORY.md](../history/ROADMAP_HISTORY.md) 工作包 G）。CBR / RAR、DRM EPUB、MOBI / AZW3、旧版 `.doc` 与 `.odt` 仍不支持。
- 可重排文本（TXT / EPUB / DOCX）保留现有 A− / A+ 字号微调，并增加显式字号选择，沿用全局 `reader_font_size`；PDF 是固定版式，只读显示并使用缩放预设，不提供文字重排字号。
- 漫画阅读器提供标准 / 沉浸两种可切换模式，默认沉浸；沉浸模式控件悬浮并自动隐藏，两种模式都压缩边距并整合底部控制行，不强制全屏。N-02 起漫画阅读方向（左 → 右 / 右 → 左）、布局（单页 / 双页 / 漫画双页）、适应方式（高度 / 宽度 / 原图）与 Webtoon 连续纵向滚动均为全局默认偏好，通过底部“选项”菜单切换；分页双页范围页码显示为 `起-止 / 总数`，Webtoon 位置额外记录 `scroll_ratio`。2026-12-23 已确定、2026-12-24 阶段 9B-5 · RV-31 已落地：Webtoon 连续滚动固定按单列从上到下排列，Webtoon 激活时「选项」菜单中的方向与页面布局两组 action 禁用并附三语禁用原因 tooltip（说明连续滚动固定单列、方向与页型在切回分页后生效），其勾选值保留为对应的分页偏好、不在 Webtoon 下被误写改动，切回分页后按该偏好恢复生效；适应方式（高度 / 宽度 / 原图）在 Webtoon 下仍保持可用。DOCX 第一版以重排文本读取，不渲染复杂版式、图片、批注、修订或宏，不支持 `.doc` / `.odt`；PDF 第一版不支持编辑、批注、表单或全文索引。
- 阅读版式偏好（字号 17、行距 185、版心 640）为**全局一套**写入 settings schema v13，并含漫画 `reader_comic_immersive`（默认沉浸）与 N-02 的 `reader_comic_direction`（默认 `ltr`）、`reader_comic_layout`（默认 `single`）、`reader_comic_fit`（默认 `height`）、`reader_comic_webtoon`（默认关）；按系列 / 条目覆盖的 `reader_profiles` 属于 N-03 服务层（2026-12-24 已落地 `reader_profiles.py` 与 `ui/reader_comic_profile.py`：读取按字段合并「条目覆盖 > 系列覆盖 > 全局默认」，覆盖稀疏存储，`series_key` 由条目标题去尾部卷 / 话标记后 `casefold()` 推导）。阅读进度 / 位置按“条目 + 相对路径”保存（PDF 使用独立 `pdf` locator 保存页码与滚动比例；漫画 Webtoon locator 追加 `scroll_ratio`，分页默认 locator 不变）；继续阅读列出全部未读完项（已读 ≥99.5% 不再列出）。
- 全文搜索覆盖 TXT / EPUB 正文、字幕、LRC、NFO；单文件 2 MiB、EPUB 归档 64 MiB、每项最多 300 个文本源；短于 3 字符回退 `LIKE`。
- 全文命中「搜到 → 跳到」：TXT / EPUB 打开阅读器定位高亮（不改写阅读位置）；字幕 / LRC / NFO 打开条目并展示只读片段；文件缺失提示；搜索在后台线程可取消，过期结果丢弃。数据库 schema v23 的 `chunk_offsets_json` 保存绝对偏移。

## 6. 界面与设计

- 不使用 Qt 样式表；使用 QPainter / QPalette 与 项目设计系统（详见 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)）。
- 遵守既有约定：直角 / 切角、无阴影、单一强调色只做填充、红色只用于删除、状态文字仅 `ink / muted / attention`、文案不用中间点 `·`；2026-12-23 接受的项目例外（容器切角、移出类动作使用危险红、控件级黄色面积、标签数据色）见 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6。
- 主窗口与设置页的信息架构允许按用户任务重排，不再以“保持现有布局”为默认约束；重排必须保留左侧命令栏、馆藏网格 + 右侧详情、详情底部主操作、设置侧栏等识别锚点，并先同步设计说明与验收范围。
- 信息架构遵循“一级按任务、二级按情境、低频收进工具”：主窗口一级导航分“浏览 / 整理”，合集类功能统一进入“合集”入口并在页内以二级页签区分虚拟合集与混合合集；目录、体检、重复与相似查找等低频工具进入分组后的“工具”菜单。
- 统一命令模型（阶段 6）：工具菜单、筛选方案、卡片右键、详情“更多”与详情路径菜单统一由 `CommandRegistry` / `CommandSpec` 驱动并用 `EndfieldMenu` 渲染，卡片右键与详情“更多”共用条目命令且删除类不进入卡片；`Ctrl+K` 命令面板只列非破坏性命令并显示当前不可用原因，`F1` 快捷键帮助直接读取同一注册表，不手写第二份列表。合集工作区页内页签复用现有虚拟合集 / 混合合集模型与只读边界，进入合集时临时隐藏详情栏以在 1120×680 保持全宽，离开恢复用户偏好。
- 常驻操作保持克制：主内容区上方常驻操作不超过两排（搜索 / 继续 / 工具 / 扫描，以及筛选 / 排序）；批量标签、批量元数据与合集操作只在选中条目后出现；空库、空结果与无记录状态不展示无效操作，并必须给出明确的下一步主操作。
- 一级导航编号必须与键盘快捷键一致；打开后续对话框的动作统一使用省略号；同类能力使用一致术语。详情主操作固定在滚动区底部；列表两级行；成功状态短时淡入后清空；书签删除移入详情操作区。具体批次与验收见 [ROADMAP.md](../ROADMAP.md) 的 UI 信息架构优化计划。
- 窗口与会话状态采用“标准”范围并默认记住：窗口位置 / 大小 / 最大化、详情栏开合与现有分类 / 筛选 / 排序；不恢复上次选中条目、滚动位置、搜索词或未保存筛选。设置提供开关，关闭时清除已存窗口状态。
- 后台长任务统一进入“活动”入口，显示真实状态、取消 / 重试与会话历史摘要，常驻进度条不得重复占位；卡片 / 紧凑列表视图共用同一筛选与选中状态，紧凑列表必须先满足大库异步查询依赖。
- 高 DPI 布局审计作为常规门禁（最小窗口 1120×680、三语、Windows 100% / 125% / 150%）。

## 7. 工程与发布

- `main` 始终可运行；每阶段交付可演示、可验收的功能。
- 数据库只新增递增迁移，不改已发布迁移；迁移前自动创建并校验快照，失败不启动。
- 版本唯一来源 `src/media_library/__init__.py::__version__`；`pyproject.toml` 动态读取；SemVer。
- 每次版本变化必须同步 `CHANGELOG.md` 的 `### ...（vX.Y.Z）` 小节、`docs/releases/vX.Y.Z.md` 与 `PACKAGING.md` 摘要；`tests/test_version.py` / `check_release.py` 校验。
- 发布脚本 `scripts/release.ps1` 默认只做本地校验 / 测试 / 构建 / 校验和；`-Publish` 才推送缺失 tag、创建 draft Release 并上传；绝不 force / 移动已有 tag 或替换 Release 资产。
- 未获维护者明确授权，不 commit / tag / push / 创建 Release；不触碰 `dist/` 既有发布资产与真实安装目录。
- 代码签名：v1.17.1 决定**不签名**（2026-12-22 维护者决定），不修改构建 / 发布脚本的签名流程，也不使用自签名；已发布版本与后续候选继续未签名，需在 Release / README 明示并继续提供 SHA-256 校验（校验不能替代签名）。
- 公开仓库不得包含内部交接文档（`docs/HANDOFF*.md`）、凭据、真实媒体、数据库、日志或个人路径。
- 大型基准仅用合成数据在服务层衡量趋势（v1.17 提供 10k / 30k / 50k），不表述为真实馆藏或 Qt 桌面性能。

## 8. 非目标

实时文件监控、自动整理 / 定时搬移、媒体服务器、云同步、账号体系、遥测、自动下载安装更新、插件系统、通用自定义字段、商店 / 模拟器配置、macOS / Linux 支持。

## 9. v1.17.2 规划决定（2026-12-22；2026-12-23 更新 N-01 归属与审阅修复安排）

- **范围与版本**：A1、A2、A4、B1、B2、B4、B5（验收）、C1、D3、E1、F1 / F2 / F3、G1、G2、G4、H5、H7、I5、J3 统一纳入 **v1.17.2** 单一版本，按批次合入，不拆 v1.18+。**N-01 图片查看器图形化改造已随 1.17.1 发布**，不再留到 v1.17.2。
- **图片查看器**：保留 项目视觉语言（切角、纯色、无圆角 / 阴影、无 QSS），布局与交互采用图片优先的看图模式：保留原生系统标题栏，两侧悬浮上一张 / 下一张箭号（单图保留禁用态，不隐藏），画布内右上角全屏 / 关闭图标，底部缩放条为画布下方独立实色停靠栏（不悬浮、不遮挡图片）；Ctrl+滚轮缩放与 Ctrl+0 / Ctrl+1 等现有快捷键不变，普通滚轮不缩放，单击图片不切换适应 / 100%，首尾到两端停止不循环，双击仍切换全屏，全屏空闲自动隐藏悬浮控件与停靠栏；图标使用 QPainter 矢量绘制（`ui/viewer_icons.py`），不使用字体 glyph。
- **F 包**：F1（本地启动动作）与 F2（计时 / 历史）按既有实现验收；F2 新增游戏完成状态，F3 新增大屏 / 全屏模式；不自动启动、不改动游戏文件。
- **可维护性**：作为 v1.17.2 的交付目标——新增逻辑优先抽独立模块 / 纯函数（新文件目标 ≤600 行、不新增 ≥1000 行文件），共享组件复用（`viewer_icons` / `image_canvas` / `paint_kit`），UI 不直接写 SQL，数据库变更合并为一次 schema v25 迁移，每个工作项带离屏 / 单元测试并同步三语文案与文档；规划起点 15 个（当前实测 14 个）≥1000 行文件按 N-19 在触碰时渐进拆分（N-01 已将 `ui/image_viewer.py` 拆至 822 行并抽出 `ui/image_canvas.py`）。
- **2026-12-23 UI 审阅与版本安排**：**不单独发补丁**；将阶段 8 审阅修复（RV-18–RV-26；RV-22 因与已取消的 RV-11 重叠不执行）并入 **v1.17.2**，并排在其功能批次（1B / N-02）之前；发布后修复 `e038fde` / `c4533a7` / `c81f359` 随 v1.17.2 一起发布。2026-12-23 已确定：RV-12 遗留选 A——分类 / 合集 / 空分类 / 筛选页不显示整库 Telemetry，仅「全部馆藏」显示（阶段 8C-5 实现）；与项目设计规范的 4 处取舍全部选 A——接受为项目例外并写入 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §6（容器切角 / 移出用危险红 / 控件级黄色面积 / 标签数据色）。
- **2026-12-23 第三轮 UI 审阅与阶段 9 排期拍板（RV-27–RV-37）**：N-02 完成后的阅读器 Webtoon / 非沉浸布局、看图器最小尺寸、视觉边界与门禁审阅发现（RV-27–RV-37，含 1 个 P0、6 个 P1、2 个 P2 及 2 项门禁）全部纳入 **v1.17.2**（延续不单独发补丁），规格与排期以 [ROADMAP.md](../ROADMAP.md) 阶段 9 为唯一依据（9A–9D 已于 2026-12-24 全部完成并收口）；修复只改 UI / 缓存绘制 / 测试与文档，不改 schema v25 表结构、不改设置 schema 13 字段、不新增功能包。N-03 / N-04 / N-05 / N-12 直接复用 v25 已建表与列、不再迁移或新建平行表（N-04 与 N-12 会话内撤销的白名单前置已由维护者于 2026-12-24 拍板扩展，见本节末条；仍须遵守本文件 §3 的撤销总则）。**2026-12-23 进一步确定采用方案 A**：**阶段 9 整体（9B → 9C → 9D）排在 N-03 之前**，锁定顺序为 `9B（RV-27 → RV-28 → RV-29 → RV-30 → RV-31 → RV-32）→ 9C（RV-33 → RV-34 → RV-35 → RV-36 → RV-37）→ 9D 收口验证 → N-03`（备选方案 B 不采用）；同时拍板两项口径并已写入目标规则文档（已于 9B-5 / 9B-6 落地）：① **RV-31** Webtoon 下方向与页型 action 禁用 + 三语原因 tooltip，勾选值保留为分页偏好、切回分页生效（已写入本文件 §5 第 49 条与 `DESIGN_SYSTEM.md` §7）；② **RV-32** 标准模式提示句改为按剩余宽度动态完整显示 / `ElideRight` 省略 + 完整 tooltip 与 `accessibleDescription` / 过窄隐藏，替代 `< 960 px` 硬阈值（已写入 `DESIGN_SYSTEM.md` §7）。**边界说明**：本次拍板锁定的是排期顺序与修复口径，不是一次性连续执行全部批次的授权；各工作项开工仍须另行确认，完成一项后按「先写失败测试 → 验证 → 本地提交 → 同步文档（并去除目标规则上的待落地注记）」执行并停下，不自动进入下一项，不自动进入 N-03。RV-30 恢复非沉浸底部控制行是落实本文件 §5 与 `DESIGN_SYSTEM.md` 已有的「底部控制行」约定，不构成规则变更。
- **2026-12-24 已确定（会话内撤销白名单扩展与发布图范围；仅记录口径，不是开工授权）**：① **会话内撤销白名单扩展**——N-04 有序队列的成员增删 / 排序与 N-12 游戏完成状态切换（`game_progress` 的 5 个 CHECK 状态值）纳入会话内撤销，[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) §7.5 已先行更新。沿用本文件 §3 与 §7.5 的既有总则：只保留最新 1 条令牌、重启清空、无重做；队列撤销只恢复成员与顺序，不回退阅读 / 播放进度，不触碰 `reading_positions` / `playback_positions` / `playback_completion`；游戏状态撤销恢复切换前状态，此前无记录时移除该行；相关领域有新写入或对象被删除 / 移出时必须提示冲突并拒绝覆盖。白名单之外的领域仍只做回执，不接入 `UndoService`。**N-04 已于 2026-12-24 落地（代码提交 `8cb14f3`）**：`reading_lists.py` 提供成员增删 / 排序快照与冲突校验，`undo.py` 新增 `reading_list_add` / `reading_list_remove` / `reading_list_reorder` 令牌与回执，撤销只恢复成员与顺序且不写进度表；队列界面提供拖拽 / 上下移排序与回执条撤销。N-12 已于 2026-12-25 落地（代码 `15a5597`），见本节末条。② **发布图范围**——`docs/screenshots/` 暂不新增阅读器 / 看图器发布图，维持现有 5 张；既有「受影响发布图仅在有真实 UI 布局变化时按原生 150% 重拍覆盖、不以离屏图覆盖」规则不变，新证据继续留在 `.local/`。③ **N-03 写回口径（同日按推荐方案确定，已于 2026-12-24 落地，代码提交 `cb15100`）**——手动改一项阅读偏好默认**按系列写回**并立即静默生效：该字段已有条目覆盖则更新条目覆盖，否则能解析 `series_key` 时写入 / 更新系列覆盖，解析不出则写条目覆盖；「选项」菜单提供会话态「仅对本书生效」开关（默认关、不写入设置、不改 settings schema 13）；覆盖**稀疏存储**（`profile_json` 只存被改过的字段，未改字段继续跟随上层）；菜单提供「清除本书阅读配置」「清除本系列阅读配置」「将当前阅读设置设为全局默认」（写入现有五项全局设置，不动已有覆盖，设置页本项不新增控件）；不弹窗、不接撤销、写入失败不打断阅读；**`series_key` 来源（实现口径修正）**：`library_items` 是分类根下顶层条目，不存在可作系列名的父目录层，实际改为由条目标题（空则回落名称）经 NFKC、去尾部卷 / 话标记、折叠空白与 `casefold()` 推导（如「某作品 第1卷」「某作品 第2卷」均得「某作品」；无法剥离时返回整串归一值）；无 `item_id` 的散开文件仅本次会话生效、不写库不改全局默认；系列覆盖无 FK 级联、约定保留供同系列后续条目继承，清除只走显式入口；Webtoon 下方向 / 布局字段仍只代表分页偏好（RV-31）。完整规格与验收见 ROADMAP N-03。
- **2026-12-25 N-12 游戏包落地口径（实现记录）**：F1 沿用既有启动动作 / 最近启动 / 封面 / 游戏列表，仅补齐混合合集中带 `library_item` 的游戏绕过游戏启动通道的缺口（优先发 `launchGameRequested` 并经工作区转交主窗口 `_launch_game_item`）。F2 只读写 schema v25 已建 `game_progress`（五状态 `in_progress` / `cleared` / `completed` / `dropped` / `planned`，清空删行），不新增迁移 / 平行表 / `AppSettings` 字段；状态切换接入已拍板会话内撤销白名单，撤销恢复切换前状态、此前无记录删除行，最新 1 条令牌、重启清空、无重做，对象缺失或状态变化时拒绝覆盖。F3 大屏 / 全屏仅展示与导航：响应式大卡片、键盘与手柄（XInput，不新增依赖，不可用时静默回退）焦点导航、卡片确认只选中、只有显式「启动游戏」按钮确认才启动、绝不自动启动、「查看历史」复用既有对话框、Esc / 关闭退出；不修改游戏文件、不接管 Windows 快捷方式。
- **2026-12-25 N-13 重复 / 相似图片成对决策流落地口径（实现记录）**：决策仅与会话绑定（`storage/decisions.py` 内存 `DecisionSession`），不落库、不新建表 / 迁移、不改 `AppSettings`、不接 `UndoService`；撤销为会话内决策栈（上限 2000 步），只恢复主项与标记，不涉及已执行的文件操作。每组可指定一个主项，其余文件标记为重复候选 / 相似替代 / 无关，或整组标无关；只生成只读清理清单（复制完整路径 / 用户显式导出 JSON，导出带 `read_only: true`），缺失文件保留 `available: false` 且不进入复制文本；**绝不自动删除或移动任何文件**。
- **2026-12-25 N-14 暂不可用缓冲区落地口径（实现记录）**：暂不可用缓冲区为只读快照（`unavailable.py` 的 `UnavailableService`），不写库、不删除 / 移动条目、不新增迁移 / 表 / 字段、不改 `AppSettings`；根状态由 `library/models.py` 的 `RootRecord.volume_mounted` / `state` 区分 `volume_offline`（卷未挂载）与 `path_missing`（根路径缺失），在线根上的条目缺失以既有 `is_missing` / `missing_at` 判定，启动时离线根不会被标记为缺失或删除。视图以原因分组（卷未挂载 / 根路径缺失 / 条目缺失 / 移动中），显示原因、最后可见时间、所属根 / 卷与当前评分 / 标签 / 合集只读元数据；操作复用既有根管理（重新定位 / 打开根管理）与活动面板（查看活动）。「移动中」首版仅表示进程内在途的 `MoveService` 移动 / 撤销（`active_moves()` 注册表，含 `rename` 与 `copy_verify_delete`，失败时清理），不持久化跨重启移动状态；若未来需要跨重启展示在途移动再评估独立表。入口放在主窗口 info-row「暂不可用」按钮（仅存在不可用条目或当前位于该视图时显示）与命令面板 `nav.unavailable`（仅 PALETTE、无快捷键），**不新增侧栏一级入口**（1120×680 侧栏已零余量且 `NAV_ENTRIES` 守卫固定 9 项）；该视图不持久化到 `ui_state.json`，筛选状态归一化为全部馆藏。根 / 卷恢复由主窗口可见时每 5 秒轮询检测（任一根非 online 时启动，失焦 / 关闭停止），检测到恢复后自动重扫归位并刷新统计；扫描与合集统计排除离线根与缺失成员（`get_collection_stats(..., offline_root_ids=())` 经动态 CTE 过滤，返回 `unavailable_count` 供对话框显示不可用提示），恢复后自动回到正常统计；**不修改条目原评分 / 标签 / 合集关系与历史**。
- **2026-12-25 N-15 漫画 / PDF 重复页检测落地口径（实现记录）**：新增只读服务 `duplicate_pages.py`（`DuplicatePageScanner` / `PageScanLimits` / `collect_page_targets`），不写库、不新增迁移 / 表 / 字段、不改 `AppSettings`；CBZ / ZIP 以 `zipfile` 只读打开图片条目，PDF 经 PySide6 `QtPdf` 只读加载并渲染，渲染与加载结束后必须 `close()` 释放文件句柄；页面指纹为 16×16 RGB 缩略 blake2b 像素哈希 + 64-bit dHash，结合平均 RGB 差与宽高比过滤，按 dHash 8-bit 分桶 + 像素哈希索引贪心分组；空白页（灰度极差 ≤3）跳过且绝不成组；默认限制为文件 96 MiB、每文件 120 页、归档 800 条目、单条 32 MiB、总解压 512 MiB、页 4800 万像素，超限只截断当前文件并记录 `limit` issue；损坏 / 加密（zip 加密位或 PDF `/Encrypt`）/ 空 / 不可读 / PDF 组件不可用逐文件记录，不影响其它文件；取消返回 `cancelled=True` 且不返回半成品组；**不自动删除页面，不原地改写任何归档或 PDF**，不落清理清单、不接文件删除流程。入口沿用工具菜单「查找与阅读」组新增「重复页检查…」（`tools.duplicate_pages`），对话框经 `TaskCenter` 的 `COMIC_PAGES_JOB_KEY = "duplicate_pages:scan"` 在 `heavy_disk` 组执行，进度 / 取消同时进入活动面板；活动取消路由 `comic_pages` 指向该 job key；关闭对话框取消在途任务。按钮仅「开始检查 / 取消检查 / 关闭」，列表不可选中、无删除或写回操作；三语各 +36 键至 2,335（`duplicate_pages.*` 33、`tools.duplicate_pages` / `tools.duplicate_pages_tooltip`、`activity.task.comic_pages`），日语片假名占比 14.23%。
- **2026-12-25 N-16 每分类视图布局记忆落地口径（实现记录）**：`ui_state.json` 升至 schema 2（`UI_STATE_SCHEMA_VERSION = 2`），顶层保留 `window` / `detail_panel_collapsed`，并按 `categories` 为 `all` / `games` / `anime` / `videos` / `images` / `voice` / `bookmarks` / `mixed` / `inbox` 分别存 `view_mode`（`cards` / `compact`）、`sort_key`（17 个带方向合法排序键）、`detail_panel_collapsed` 与 `compact_column_widths`（固定 7 列 16..4096 整数）；`mixed` 全宽页不显示详情栏但保留自身布局，`images` / `mixed` / `inbox` 不支持紧凑模式、首次默认卡片。schema 1 读取时迁移旧窗口几何与全局折叠并 best-effort 重写为 schema 2，其全局 view / sort 设置继续作为迁移与无分类记录时的初始种子；坏条目按字段清洗（非法模式 → cards、非法排序 → default、非 bool 折叠 → False、列宽不合法则丢弃），未知分类跳过，根 / 窗口 / `categories` 非法或未知版本安全回落默认且记录 `invalid` / `version` / `read`。`remember_window_state` 仍是唯一设置开关，不改 settings schema 13、不新增字段 / 依赖 / QSS：开启时通过 `ui_state.json` 记忆全部布局并继续兼容同步旧 `library_view_mode` 与全局排序；关闭时清理 `ui_state.json`、停止布局保存、不再改写旧 `library_view_mode`，排序持久化回落 `default`，重新开启立即保存当前布局。紧凑列宽复用既有 7 列，用户拖动后按各窗口尺寸与副屏夹取保持，下限按当前语言 model 最小列宽夹紧。三语仅更新 `settings.session.hint` / `remember` / `remember_hint` 文案，仍各 2,335 keys，日语片假名占比 14.25%。
- **2026-12-25 N-17 首次启动向导与扫描回执落地口径（实现记录）**：`OnboardingStore` 将完成 / 跳过标记保存在本地 UI 状态 `data/onboarding.json`（schema 1，缺失 / 损坏 / 未知版本安全回退，不写数据库、不改 settings schema v13、无遥测）；仅当尚未完成、馆藏条目为 0 且所有根均为 fresh install 自动 seed 的 `is_default=True` 空根时显示三步向导，已有任何自定义根或馆藏非空不打扰。向导步骤为欢迎与边界说明（本地优先无联网 / 无遥测、只索引顶层只读、拖入只填路径并需确认）→ 添加或拖入文件夹 → 扫描结果摘要；跳过 / 关闭均持久化完成标记，主窗口关闭不写完成标记。扫描计数由 `RootScanResult` / `ScanReport` 的 `added` / `updated` / `skipped` / `failed` 聚合（根离线或扫描错误计 failure，stat 失败与 ignored 顶层项计 skipped，字段变更计 updated）；扫描活动完成且非最终重扫时由 `_handle_scan_activity_finished` 触发可关闭回执条，显示新增 / 更新 / 跳过 / 失败数量、耗时、「查看活动」「打开未分类」，错误只用 `classify_activity_error` / 离线安全键脱敏最多 3 条，详细日志留在活动 / 原入口；向导等待扫描时摘要直接呈现给向导。回执条作为主窗口 `_stack` 底部覆盖层锚定并避让选择条 / 标签投放条 / 现有回执条，不参与内容流布局。三语各新增 36 键至 2,371（`onboarding.*`），日语避开废弃词 `スキップ`（改「除外」）与 `オフライン`（改「未接続」），片假名占比 14.44%。

- **2026-12-25 代码审阅发现修复与分类页顶部 UI 一致性（实现记录）**：修复 4 项审阅发现：① `SettingsStore.load()` 在 `config.json` 不可读或根节点非对象时改用与缺文件相同的回落 `_fallback_settings()`（保留 Windows 凭据管理器已存的 TMDB key），避免随后 `save()` 用空 key 误删凭据；② 维护概览指纹计数下沉为 `FingerprintIndex.count_status()`（`FingerprintStatus(stored, total, pending)`，与 `refresh_missing_fingerprints()` 共用同一行查询与候选规则），全文搜索实体 id 查询改走 `search_index.search_entity_ids_for_database()`，`tests/test_ui_stage1_guards.py` 新增守卫禁止 `ui/` 打开数据库连接或内嵌 SQL；③ 离线根轮询改由共享 `JobManager` 后台任务 `unavailable:probe` 探测、结果回 UI 线程应用；④ 删除遗留空目录 `src/media_library/catalog/`。同时调整分类页（游戏 / 番剧等）搜索栏以上的顶部 UI 改回与「全部馆藏」一致：`CatalogMixin._telemetry_visible()` 只要 `catalog_stats.total > 0` 就显示整库统计带（不再按分类 / 筛选隐藏），`titleColumn` 在页头布局中固定左对齐（空库隐藏统计带时标题不回中）；撤销 2026-12-23「仅在全部馆藏显示 Telemetry」的限制。不改 schema v25 / 设置 schema v13 / 界面状态 schema v2 / 三语各 2,371 keys，无新增源文件。

- **2026-12-26 封面与默认网络传输 URL 安全加固（实现记录）**：新增共享模块 `metadata/url_safety.py`，所有默认网络传输与封面候选 / 缓存下载统一遵循：仅 HTTPS（provider 解析、DLsite cover 与重定向解析等显式入口才允许 `//` 升级为 `https:`）、禁止 userinfo / IP 字面量 / 非 443 端口 / 控制字符 / 非 ASCII / 反斜杠 / fragment / 非法主机名、provider 主机白名单（精确或 `.suffix` 子域边界）、直连时本地 DNS 解析结果全部必须为公网地址且非 multicast（失败即拒绝，fail-closed；实际经 HTTPS 代理的请求由代理解析目标，代理绕过规则命中的请求仍走本地公网校验）、重定向逐跳重校验（禁止明文降级与跨白名单主机）、有界读取与正确关闭 `HTTPError`；`source_url` 仅展示不下载，保持原 http(s) 校验。应用到 `MetadataCandidate`、Steam / Bangumi / VNDB / TMDB / DLsite 封面与默认 API 传输、`update_check` GitHub API 与默认更新传输（保留 release 资产重定向到 CDN，但同样禁止明文；直连时校验公网解析）。模型 / 缓存非法封面置空且日志不输出原始 URL；非法代理配置降级直连。2026-12-26 补充代理兼容修复：`_needs_local_dns_check` 镜像 `urllib` 的代理使用 / `proxy_bypass` 决策，经 HTTPS 代理的请求不再被本地 DNS 预检阻断，直连与绕过代理请求继续受保护；同步落地全项目审阅修复（搜索索引失败回滚、ZIP / 本地文件超限拒绝、Ogg / EPUB 读取上限、手动 / 本地封面仅接受纯文件名、完整备份流式解包与 manifest 上限、元数据导入分批变量与结构校验、删除死函数）；不改数据库 schema v25 / 设置 schema v13 / 界面状态 schema v2 / 三语各 2,371 keys，不新增依赖或 QSS。
- **2026-12-28 N2 出站 HTTP 策略统一与更新检查白名单（实现记录）**：`update_check._default_http_request` 为 GitHub API（`api.github.com`）与发布资产（初始 `github.com`，重定向只允许 `github.com` 与 `release-assets.githubusercontent.com` / `objects.githubusercontent.com` / `github-releases.githubusercontent.com`）分别传入显式 `allowed_hosts`，初始 URL 与每跳重定向复用同一 validator；`url_safety.py` 明确 `MAX_REDIRECTS = 10` 并固定 guarded redirect handler 上限。新增 `tests/test_network_policy.py` 覆盖所有 provider API 白名单、更新检查资产/API 分流、CDN 合法跳转、非白名单/明文/非 443/userinfo/IP/尾点拒绝、字节上限与静态禁止裸 `urlopen`/`build_opener`/`Request` 扫描。保持 DNS 重绑定窗口与 HTTPS 代理侧目标解析为已文档化边界；不改 schema / 设置版本 / 三语 keys / 依赖。

## 10. 发布硬门禁（2026-12-23，v1.17.1 发布复盘）

- **事故事实**：v1.17.1 发布前只有本地环境证据；本地 `.venv` 复用 Anaconda 的 PySide6 缺少 `py.typed`，mypy 漏检 163 个 Qt 类型问题。推送后 CI 才暴露 PyPI PySide6 类型检查、Python 3.12 / SQLite 3.49 重复注册 SQL 函数、Windows runner 缺 CJK 字体以及更新检查测试触网等问题。发布时必需的 CI 检查被绕过，且先推送 `main`、之后才补 tag / Release。
- **发布硬门禁**：任何 `vX.Y.Z` tag 或 GitHub Release 之前，目标提交的 GitHub Actions Windows 3.12 / 3.13 / 3.14 测试和 `package-windows` 必须全部 `success`；必需检查未完成或失败时不得发布，不得用管理员权限绕过。
- **验证同构**：发布证据必须来自干净环境或 CI；本地复用 Anaconda PySide6 的 `.venv` mypy 结果不能作为依据（其缺 `py.typed`）。mypy 需使用从 PyPI 安装依赖、PySide6 带类型存根的环境；同时复跑全量 pytest、Ruff、`check_release.py` 与 quick UI 预算。
- **测试确定性**：发布测试不得触网（更新检查等用 fake）；Windows 离屏 UI 测试的 CJK 字体由 CI 提供（Noto Sans SC / JP）；基准抖动需重跑并记录，不得用放宽预算掩盖。
- **发布完整性**：`main` 推送成功不等于发布完成。tag 必须指向已通过 CI 的提交；draft Release 的 `tag_name` 必须是 `vX.Y.Z`（拒绝 `untagged-…`）；发布后必须回查 `releases/latest` 与资产名称 / 大小 / SHA-256。
- **不可变资产**：已发布 tag、Release 和资产不可移动、覆盖或替换；发现缺陷在 `main` 修复，并以新的 patch 版本重新构建、验证和发布。详细操作清单见 [PACKAGING.md](../guides/PACKAGING.md) 的发布复盘与硬门禁。

## 11. v1.17.2 发布后维护与主线保护（2026-12-26）

- **范围**：本次除代码签名外，落实发布复盘与项目建议：稳定性、冻结发布与 CI 工程、依赖 / 构建可复现性、文档收敛与 README 页面；不改 `v1.17.2` tag、Release 与已发布资产，不提升版本号（下一版发布前再升版）。
- **主线保护**：后续改动改走分支 + Pull Request；`main` 要求全部四个 CI job（Windows Python 3.12 / 3.13 / 3.14 与 `package-windows`）成功，启用管理员强制，不允许直接 push 绕过。合并前必须等待目标 PR 上的必需检查全绿。
- **冻结发布**：正式发布统一使用 `scripts/publish_frozen_release.ps1`，默认只读预检，显式 `-Publish` 才创建 draft / 上传并回查；不重建、不建 tag、不 push。`release.ps1 -Publish` 对含固定哈希的发布说明 fail-closed，避免先重建导致哈希不一致。发布说明与 `SHA256SUMS.txt`、GitHub 资产 digest 必须互相一致。
- **完整备份恢复**：除 manifest 16 MiB 外，新增 50,000 个归档条目与 2 GiB 总解压大小上限；超限在写入 staging 前拒绝。
- **Qt 生命周期**：窗口关闭 / 删除后，延迟选择同步必须为空操作，不得访问已销毁的 `LibraryGridView`；用对象有效性与回归测试保护。
- **构建复现**：发布构建使用脚本引导的官方 Python 3.14.11 干净环境（`.local\release-env` 或 `.local\tooling\python-3.14.11`），不复用 Anaconda `.venv` 作为最终验证环境；CI 覆盖率步骤拆分，测试失败不得被后续趋势命令覆盖。
- **依赖审计**：新增 Dependabot 与每周 `pip-audit` 工作流；当前 Pillow 13.0.0 无修复版，显式忽略 `GHSA-rr9w-vmjp-9cg9`（代码未使用 `ImageMath`），上游修复后升级并移除忽略。
- **2026-12-28 N3 供应链审计与 CI libmpv 加固（实现记录）**：独立 Python 3.14.11 环境复跑 `pip-audit 2.10.1`，唯一命中 Pillow `CVE-2026-137940`（别名 `GHSA-rr9w-vmjp-9cg9`），无修复版且应用不引用 `ImageMath`；保留唯一 ignore 并补复查日期与移除条件，新增 `tests/test_supply_chain.py` 守卫。`scripts/fetch_ci_libmpv.py` 改用 `url_safety.open_public_https_url` 的 GitHub API / 资产 / CDN 显式白名单、有界读取、归档/成员/条目上限、资产 `digest` 或 `--sha256` 强制 SHA-256 校验，失败不落盘；`bootstrap_release_env.ps1` 固定 Python 3.14.11 安装包哈希。记录 PyPI / python.org 来源与哈希证据于 `<local-evidence>/v1.17.3/evidence/supply-chain/`；Actions 维持 major tag + Dependabot 周检策略并登记 R-16；不改运行时依赖、schema 或三语 keys。
- **2026-12-28 N4 安全回归集、安全模型与文档收口（实现记录）**：新增 `docs/architecture/SECURITY_MODEL.md`（资产、信任边界、威胁矩阵、备份范围、残余风险与发布安全状态），在 `docs/README.md`、`PROJECT_MAP.md`、`README.md` / `README.en.md` 登记；`SECURITY.md` 补齐支持版本（1.17.2 正式发布 / 1.17.3 未发布）、凭据与完整备份范围、可重复安全回归命令、已知限制（DNS 重绑定、HTTPS 代理、worker 非沙箱、未签名、Pillow 告警、R-15/R-16）。`backup.py` 关闭 N1-NEW-03：manifest 路径拒绝 Windows 保留设备名 / 尾点空格 / 非法字符，创建快照跳过符号链接 / junction / 未知重解析点；新增 `tests/test_security_regression.py` 26 项（红测 20 failed/6 passed → 绿）覆盖 Windows 名称、链接封面、跨来源出站 allowlist / 字节预算静态守卫、URL 与更新检查错误脱敏、安全文档锚点与 CHANGELOG 未发布安全状态。`docs/CHANGELOG.md` 增加 v1.17.3 开发线“尚未发布”安全状态段，不改写 v1.17.2 历史发布记录；不改 schema / 设置 / 三语 keys / 版本号 / 依赖。
- **状态文档**：新增 [STATUS.md](../STATUS.md) 作为精简当前状态入口；版本发布、重要维护或安全状态变化时更新，详细历史仍保留在 CHANGELOG、ROADMAP 与发布说明中，不改写已发布版本的结论。

## 12. 仓库文件卫生与换行门禁（2026-12-27）

- **不跟踪生成物**：`.local/`、`.venv/`、`.dev-home/`、`dist/`、缓存、日志、临时脚本、构建产物与用户数据不入库。`.gitignore` 补充 coverage / 日志 / 临时文件模式；`.gitattributes` 用 `* text=auto eol=lf` 统一文本换行，避免 Windows 与 API 写入路径产生 CRLF。
- **文本规范**：跟踪文本文件必须为合法 UTF-8、LF 换行、末尾有换行；除 `__init__.py` / `.gitkeep` 外不允许空文件；路径不得大小写碰撞或包含禁止的缓存 / 构建目录。含非 ASCII 的 Inno Setup `.iss` 保留 UTF-8 BOM；PowerShell 7 脚本的 BOM 可选；其他文本文件不允许 BOM。
- **自动门禁**：`scripts/check_repo_hygiene.py` 检查全部跟踪文件，并在三套 Windows 测试矩阵的 `Repository hygiene` step 中执行；`tests/test_ci_alignment.py` 验证扫描器拒绝常见回归并确认当前仓库干净。
- **清理边界**：本轮只清除 `<local-evidence>/v1.17.2` 可重建缓存、一次性 API / CI 辅助脚本、旧安装包残留与临时摘要（约 118 MiB）；用户确认历史阶段证据、旧测试包、旧版 winget 清单与历史基准脚本保留，不以“清理”为由删除被文档引用的历史材料。

## 13. Python 支持基线收敛到 3.14（2026-12-27）

- 维护者决定不再保留 3.12 / 3.13 兼容矩阵，项目支持基线为 **Python 3.14**。`pyproject.toml` 的 `requires-python = ">=3.14"`（允许 3.15 安装但尚未在 CI 验证；3.15 进入支持前必须补验证），Ruff `target-version = "py314"`，mypy `python_version = "3.14"`。
- CI 的测试 job 收敛为单个 `Test (Windows, Python 3.14)`（不再使用版本 matrix）：Ruff、mypy、`check_release.py`、仓库卫生、带分支覆盖率的 pytest、覆盖率趋势与 quick UI 都在这一 job 执行；`Package and frozen self-check (Windows, Python 3.14)` 保持不变。
- `main` 分支保护的必需检查同步收敛为 `Test (Windows, Python 3.14)` 与 `Package and frozen self-check (Windows, Python 3.14)` 两项，管理员强制与 PR 流程保持不变。
- 以前的 3.12 / 3.13 矩阵、相关事故与验证是历史记录（`CHANGELOG`、`ROADMAP_HISTORY`、`releases/` 等），不重写；当前支持声明与 CI 以本节为准。

## 14. 历史文档归档与当前文档瘦身（2026-12-27）

- 本次压缩历史文档。`docs/CHANGELOG.md` 只保留未发布维护、当前发布版本与最近两个历史版本的摘要；`docs/ROADMAP.md` 只保留当前状态、版本里程碑、长期护栏与不做项。
- 压缩前的技术记录保存在 `docs/history/CHANGELOG_ARCHIVE.md` 与 `docs/history/ROADMAP_ARCHIVE.md` 并已完成脱敏（移除与用户 / 助手的逐轮对话原话、指令过程与外部设计参考名称）；归档内相对链接已按新位置改写，`docs/releases/vX.Y.Z.md` 原文与 `ROADMAP_HISTORY.md` 保留。当前文档与归档不再包含这些对话内容；更早的 Git 提交与已发布 tag 属于历史记录，未做不可逆的历史重写。
- `check_release.py` 使用的 ROADMAP 当前事实锚点保留；新增 / 维护测试断言归档存在且当前 CHANGELOG / ROADMAP 保持精简，防止历史日志重新堆回主文档。

## 15. 统一错误合同与边界 DTO（2026-12-28，B5）

- **`AppError` 继承 `Exception`**：字段 `code` / `message_key` / `message_params`（`details` 别名）/ 脱敏 `detail` / `retryable` / `cause`；`ErrorInfo` 是可冻结、可 JSON 序列化的载荷（`to_dict` / `from_dict`），在构造与反序列化时统一脱敏路径、URL userinfo 与凭据参数。旧领域异常（`BackupError`、`MoveError`、`MaintenanceError`、`ReaderError`、`ImportPreviewError`、`UpdateCheckError` 等）保持原类型与字符串，通过 `to_app_error()` / `to_app_error` 适配并保留 `retryable` 语义（网络 / 超时 / HTTP 429 / 5xx 可重试，其余保守不可重试）。
- **边界 DTO**：`JobEvent` 增加可选 `error_info` 并保留 `error` 字符串；`TaskScope` 新增 `failed_info = Signal(str, object)`，同时继续发出旧 `failed`，旧监听方不受影响。`boundary_contracts.py` 提供冻结 `OpenRequest` / `SelectionRequest` / `ScanOutcome` / `IndexOutcome` / `WorkerResult` 与递归脱敏序列化；暂不强改既有 `Signal(object)` 连接。
- **三语与 UI 脱敏**：新增 18 个 `error.app.*` key（zh_CN / en / ja，各至 2,397 keys）；`format_error_for_user` 支持操作专用包装 key（保留既有 `settings.storage.*` / `reader.error_message` / `import_preview.*` / `inbox.*` 文案兼容）并只注入脱敏 detail。设置存储、读取器、导入预览、更新检查、移动 / 撤销与全文搜索失败路径改为使用适配后的安全信息；U7 ErrorPresenter 将统一更多旧 UI 调用点。数据库 schema、设置 schema 与发布版本均不变。

## 16. 源码级扩展指南与文档守卫（2026-12-28，E4）

- `docs/architecture/EXTENDING.md` 是新增分类 / 扩展名 / 动作、页面 / Surface、命令 / 菜单、主题 token / `ThemeSpec`、设置字段 / 数据库迁移 / 完整备份字段与测试 / 三语 / 无障碍的唯一操作指南，逐场景列出必改文件、可改文件、禁止项、最小步骤、完成命令与反例；索引同步到根双语 README、`docs/README.md`、`PROJECT_MAP.md`、`CONTRIBUTING.md`。
- 项目不提供插件系统；指南只写当前真实接口。E2（`SurfaceSpec` 与页面工厂）、U1（`ChromeModel`）、U3 / U10 / U12（`ThemeSpec`）、U7（`ErrorPresenter`）未实现前，文档明确标注“尚未实现”，禁止假造契约或声称完成；B7 的 `TestWorld` / `AppContextBuilder` 已实现于 `tests/support/`，仅测试支持，不构成生产扩展契约；E2 完成后再补 Surface key 唯一与工厂可解析守卫。
- 新增 `tests/test_extension_guide.py` 守卫：指南存在且索引可达、相对链接可解析、当前数据库 / 设置 / 界面状态 schema 与 locale key 数量、完整备份版本与 v1 兼容声明、注册分类动作 / 导航 / 三语 label 与封面 key、测试专用假分类不污染生产注册表。文档 / schema / locale / 备份事实漂移时测试直接失败，要求同步后重新过门禁。

## 17. TestWorld、假扩展工厂与架构守卫（2026-12-28，B7）

- **测试世界**：`tests/support/world.py` 提供 `TestWorld` / `AppContextBuilder`，在独立临时 `home` / 数据库 / 媒体目录内通过真实 `bootstrap(online_metadata=False)` 构造服务（在线元数据禁用、默认无真实凭据、不读取真实媒体库），支持合成文件、设置覆盖、按需覆盖上下文与显式 `cleanup()`；与 `qapp` 离屏 fixture 兼容，测试辅助无跨分片共享可变状态。
- **假扩展 / 假服务工厂**：`tests/support/fakes.py` 的假分类、假 Surface/页面、假命令、假主题、假错误展示与假服务只存在测试支持代码，不注册生产注册表或全局 token；E2/U1/U3/U7 未实现前以测试本地占位对象表达，不伪装为生产契约。
- **不变式测试**：`tests/test_world_invariants.py` 表驱动覆盖完整备份 v1/v2 生成—恢复—校验闭环、恢复失败回滚与清单外文件不动；路径包含、junction 逃逸与归档 manifest 越界 / 非预期成员拒绝；元数据导入边界与失败回滚 / 日志脱敏；搜索与全文短词索引刷新、改名、删除后无重复或陈旧引用。
- **架构守卫**：`scripts/check_architecture.py --check` 接入 CI `Test (Windows, Python 3.14)`，基线为 `scripts/architecture_baseline.json`（当前 136 个平铺 UI 模块、41 个 `*Mixin` 类、17 个 MainWindow 基类、`MainWindowMixinBase` 259 个 `Any` 声明、112 个测试文件共 6,398 处私有引用）；检查只允许基线下降不允许增加，私有控件测试引用数据与 U11 共用，功能切片新增模块必须位于 `ui/features/<feature>/` 且含 `__init__.py`，公共异常 / DTO 模块禁止 Qt 导入且 dataclass 必须 `frozen=True, slots=True`。

## 18. 主窗口 Surface 契约与惰性注册表（2026-12-28，E2）

- **共享模块**：新增 `src/media_library/ui/features/shell/`（含 `__init__.py`）承载 `SurfaceSpec`、`SurfaceRegistry`、`SurfacePageContract`、`build_surface_registry()` 与 `DEFAULT_SURFACE_REGISTRY`，不建立通用插件系统。`SurfaceSpec` 为冻结声明（key、`title_key`、`group`、`order`、可选 `factory(context, parent)`、`shortcut`、`lazy`、`command_surfaces`、`tooltip_key`、`signals`、`results_text` 与 library / filter / compact / full_width / search / transient / bookmark / catalog_source / on_activate 标志）；`SurfaceRegistry` 强制 key 唯一且不可变，提供 `nav_groups()` / `nav_entries()` / `command_surfaces()` 及隔离扩展 `with_surface()` / `with_specs()`。`SurfacePageContract` 是可选生命周期协议（`refresh(query)` / `retranslate()` / `apply_theme()` / `view_snapshot()` / `dispose()`），未实现的钩子不调用。
- **生产表面**：默认注册表由 `CategoryRegistry` 派生：browse 顺序 `all` → 上级分类（`games` / `anime` / `videos` / `images` / `voice`）→ `bookmarks`，organize 顺序 `mixed` → `inbox` → 其余分类，`unavailable` 不进侧栏、仅 `SURFACE_PALETTE` 命令；`images` / `mixed` / `unavailable` 提供惰性工厂，其余 catalog surface 复用共享馆藏栈（`factory=None`）。`images` 快捷键保持 `Ctrl+5`、`mixed` 为 `Ctrl+8`、`inbox` 为 `Ctrl+9`；显式 `shortcut` 覆盖默认 `Ctrl+1..9`，导航序号按可见表面顺序递增。
- **MainWindow 集成与兼容**：`MainWindow(context, *, surface_registry=None)` 据 registry 生成导航按钮、`nav.<key>` 命令 / 快捷键、页面标题与三语重译，按 key 惰性创建页面并调用可选刷新 / 主题 / 关闭清理钩子；工厂或钩子异常捕获并记录 `logger.exception`，保持窗口可用。`CommandRegistry` 继续作为命令元数据唯一来源（nav 命令从 SurfaceSpec 生成，不重复维护标题 / 快捷键）；新增公共入口 `surface_registry`、`commands`、`navigation_button(key)`、`surface_page(key)` 与 `activate_surface(key)`。旧 `ALL_VIEW` / `BOOKMARKS` / `MIXED_VIEW` / `UNAVAILABLE_VIEW` 常量、`NAV_GROUPS` / `NAV_ENTRIES` / `NAV_LABEL_KEYS` 派生、`build_nav_groups()` / `nav_label_key()`、`COMPACT_VIEW_CATEGORIES` 与私有页面属性均保留为兼容层，既有测试无需改写；`UnavailablePage.refresh(query="")` 兼容统一刷新钩子调用。
- **验证与边界**：新增 `tests/test_surface_contract.py` 5 项（契约与注册表不可变 / 三语键 / 假 Surface 导航命令与惰性生命周期 / 工厂与钩子失败可观测 / 内置页面惰性解析），并覆盖矩阵 #2 / #8 / #13 相关行；不改数据库 schema v26、设置 schema v13、界面状态 schema v2、三语 2,397 keys 或版本号（源码仍 1.17.2，1.17.3 未发布）。

## 19. 页面 Chrome 模型与 AppShell（2026-12-28，U1）

- **模型与外壳分离**：在既有 `ui/features/shell/` 切片内新增 `chrome_model.py` 与 `app_shell.py`，不新增平铺 UI 模块。`ChromeAction` / `ChromeModel` 为冻结、slots、无 Qt / 回调 / 业务依赖的纯数据声明：`surface_id`、`eyebrow_key` / `title_key`、`summary` / `summary_key` / `summary_args`、`heading` / `heading_key`、`inline` / `stacked` 布局、主次动作、`ready` / `loading` / `empty` / `error` 状态、唯一选中项与 `available_commands`；构造校验 id 格式、重复动作、重复选中、布局 / 状态 / 角色 / 放置与翻译参数类型。`AppShell` 负责按模型摆放控件、解析 key + 参数翻译、暴露 `actionTriggered(action_id)` / `commandRequested(command_id)` 与 `set_command_dispatcher()`，并连接翻译器语言变化自动重译；动作仍由页面通过信号或 dispatcher 处理，Shell 不调用业务服务。
- **试点迁移与兼容**：`UnavailablePage` 改为通过 `AppShell.render_model()` 渲染内联页头与操作，保留 `relocateRequested` / `rootsRequested` / `activityRequested`、旧私有控件属性与列表 / 空态行为；`ImageBrowserWidget` 改为通过同一外壳渲染堆叠导航栏、面包屑与统计，保留 `changed` / `message` / `detailItemChanged` 与公开按钮 / `nav_bar` / `summary_label` 兼容别名，并补充 `retranslate()` / `apply_theme()` / `view_snapshot()` / `dispose()`。两个试点支持注入 `chrome_shell_factory`，由 fake 外壳改布局即可改变页面页头而不改页面业务；旧 `_image_page` / `_unavailable_page` 属性与 surface / ui_state key 保持兼容。未迁移页面继续沿用现有 chrome，新增页面按需复用该模型与外壳。
- **验证与边界**：新增 `tests/test_shell_chrome.py` 5 项（模型不可变与契约校验、外壳渲染 / 命令转发 / 语言切换、暂不可用页与图片页试点迁移、注入布局外壳）；不改数据库 schema v26、设置 schema v13、界面状态 schema v2、三语 2,397 keys 或版本号（源码仍 1.17.2，1.17.3 未发布），不引入 QSS。

## 20. 统一对话框生命周期（2026-12-28，U4）

- **基类能力**：`ui/dialog_base.py::CenteredDialog` 新增幂等生命周期 API：`register_cleanup(callback, *, name=None)`（同 callback 去重，返回 disposer，清理后晚注册立即执行）、`register_timer(timer, *, name=None)`、`register_task(task, *, name=None)`、`cleanup_names()` 与 `cleanup_done`。清理按注册逆序（LIFO）执行且只执行一次；单个回调异常经 `logger.exception` 记录并继续执行其余清理。
- **退出路径**：`accept()` / `reject()` / `done()` / `closeEvent()` 先运行清理再调用 Qt 基类，`finished` 与 `destroyed`（lambda 弱持有 owner）作为兜底；Esc 经 `reject()` 与 X 经 `closeEvent()` 不再遗漏清理。不重写继承树，无后台资源 / 定时器的简单 `QDialog` 继续通过适配器工作，新对话框文档要求继承 `CenteredDialog` / `ToolDialog`。
- **迁移范围**：`ImageViewerDialog`、`ImageCompareDialog`（`image_compare_state`）、`ReaderDialog`、`PlayerDialog`、`FullTextSearchDialog`、`SettingsDialog`（基类改 `CenteredDialog`，保留四个设置 mixin）、`LocalMetadataDialog`、`MetadataDialog`、`MetadataBatchDialog`、`UpdateCheckDialog`、`ImportPreviewDialog`、`MaintenanceDialog`、`GameFullscreenDialog`、重复页与决策流相关的 `DecisionDialogBase` / `DuplicatePagesDialog`、`GuideDialog` 与 `MetadataHealthDialog` 注册清理并移除分散的 `closeEvent` / `done` 清理副本；导入预览保留“导入进行中拦截关闭”的守卫与“删除后晚到结果不触碰 UI”的既有兼容行为，书签与首启向导的语义型 `done` / `reject` 保留。`DuplicatePagesDialog` 清理时同时断开 `TaskCenter.job_event`，`GuideDialog` / `MetadataHealthDialog` 清理时断开翻译器与同步控制器信号。
- **验证与边界**：新增 `tests/test_dialog_lifecycle.py` 5 项（LIFO / task cancel / timer stop、多退出路径只清理一次、清理失败日志且继续、disposer 与清理后注册立即执行、`deleteLater` + DeferredDelete 的 destroyed 路径与模态 `exec_and_release`）；定向回归 + 全局 UI / 布局 / i18n 子集通过，未改 schema / locale / 版本号；F-02/F-08/F-09 三个已知资源缺陷的具体所有权与回归在 `ui-lifecycle-cleanup` 完成。

## 21. 对话框线程、解码池与关闭清理（2026-12-28，ui-lifecycle-cleanup）

- **F-02 全文搜索**：`fulltext_search_dialog._BodySearchThread` 不再继承 / 子对象化 `QThread`，改为应用级 `_BodySearchRuntime` 管理的 `QRunnable` + 无父 `_BodySearchBridge`；运行时在 worker 真正结束后才 `deleteLater()` 结果桥，关闭 / 销毁对话框只取消令牌（`cancel()`）并让迟到信号被 Qt 自动断开或 `_closing` 忽略，不阻塞 `wait(5000)`。搜索取消点：`text_index.search_hits` 起始检查、短索引重建传入 `cancel`（`search_index.ensure_text_short_index` 在被取消时重新抛出 SQLite 中断以便上层转为 `TextSearchCancelled`）、SQLite progress handler 与结果后处理循环定期检查；正常搜索与旧 `_search_thread` / `_threads` 测试兼容层保留。
- **F-08 解码池**：新增 `ui/features/common/decode_runtime.py`（应用级具名 `QThreadPool` 注册表与 `active_decode_threads` 查询）。`image_viewer`、`image_compare`、`reader_dialog` 的 `_decode_pool` / `_comic_pool` 改为共享应用池（不再 parent 对话框），关闭清理只取消解码令牌并断开桥信号，移除 `pool.clear()` / `waitForDone(50)` 与析构冻结；`_ImageDecodeTask` / `_DecodeTask` / `_ComicDecodeTask` 在开始、解码后与发射前检查取消，损坏的 / 已销毁桥的 `RuntimeError` 发射安全忽略；迟到结果由 `_shut_down` / generation 丢弃。
- **F-09 设置磁盘扫描**：`SettingsDialog` 通过 `CenteredDialog` 清理回调调用 `DiskUsagePanel.shutdown`（先断开面板 job event，再 `cancel("disk:usage")` + `JobManager.shutdown(500)`），`DiskUsagePanel.shutdown` 与 `JobManager.shutdown` 幂等，关闭后禁止重新 `refresh` / `ensure_refreshed`；Esc（`reject`）、X（`closeEvent`）、`accept` / `done` / `finished` 共用一次清理，任务取消后 `heavy_disk` 全局槽位在 worker 退出时释放，不触碰其他共享后台任务。

## 22. 语义主题规范、注册表与组件目录（2026-12-29，U3）

- **ThemeSpec 与注册表**：新增 `ui/features/theme/spec.py` 与包入口，定义冻结 `ThemeSpec`（`name` / `label_key` / `is_dark` / 语义颜色角色 `colors` / `ThemeLayout` 字体与间距刻度引用 / `ThemeMotion` 动效时长引用）。`ThemeLayout` 校验并冻结 `TYPE_SCALE` / `SPACE_SCALE` 键集合与正整数，`ThemeMotion` 校验动效时长与 `exit_ratio`；`ThemeSpec` 强制颜色角色恰好为 `COLOR_ROLES`（15 个语义键）、值为 `#RRGGBB`，并冻结映射。`ThemeRegistry` 保持注册顺序与默认主题，重复 / 缺失默认主题直接报错，`with_spec()` / `with_specs()` 返回隔离副本；`DEFAULT_THEME_REGISTRY` 仅含 `default` / `dark`，不提供公共插件主题机制。
- **旧 API 兼容与单一来源**：`ui/endfield.py` 的 `END_LIGHT` / `END_DARK`、`endfield_tokens`、`token_color`、`endfield_card_palette` 保持签名与取值兼容（颜色数值与基线逐项一致），新增 `theme_spec()` / `is_theme_name()` 统一经注册表解析；`ui/theme.py` 的 `THEMES` / `set_active_theme`、`ui/paint_kit.py` 的 `widget_theme` / `widget_token` 与 `ui/endfield_style.py` 的 `endfield_palette` 改为注册表解析，移除字面量主题名分支；`TYPE_SCALE` / `SPACE_SCALE` 与 `motion.py` 的 `ROW_MS` / `WIPE_MS` / `PAGE_MS` / `EXIT_RATIO` 由 `DEFAULT_THEME_LAYOUT` / `DEFAULT_THEME_MOTION` 派生；`CommandRail` 斜线色改为 `command_text` token + alpha 13，移除硬编码 `QColor` 数值。`token_color` 未知名回落当前主题的 `ink`（旧行为为固定亮色 `ink`，正常 token 取值不变）。
- **组件目录与守卫**：新增仅开发 / 审计用的 `scripts/ui_component_catalog.py`，以真实核心控件（`DialogHeader`、`CornerPanel`、`ToneFrame`、`LibraryCardDelegate` 卡片、`EmptyCanvas` / `EmptyState`、`QProgressBar`、状态标签 / `BadgeLabel`、`SignalBar`、`ChamferButton`）与 `ThemeSpec` 生成 3 语言 × 2 主题 × 100/125/150% 共 18 张 PNG 基线与确定性 `manifest.json`（尺寸、SHA-256、0 finding），每组执行 `tests/ui_layout_audit.py::audit_layout`；新增 `tests/test_theme_system.py` 6 项覆盖 spec / 注册表校验与隔离扩展、旧 API 兼容、卡片调色板语义来源、UI 无硬编码色值 / 字面量主题名守卫及目录 18 组 0 finding 与可重复生成。证据基线保存于 `<local-evidence>/v1.17.3/evidence/u3-theme-system/catalog/`。
- **验证与边界**：定向测试、布局审计、Ruff、mypy、`check_release.py`、`test_version.py`、`check_architecture.py --check` 与仓库卫生通过（小模块口径，未跑全量 pytest / 原生冒烟，R-08 保持 open）；不改数据库 schema v26、设置 schema v13、界面状态 schema v2、三语 2,397 keys、版本号（源码仍 1.17.2，1.17.3 未发布）、CI job 或依赖。

## 23. 扩展设计 Token：布局、断点、状态、密度与动效（2026-12-29，U10）

- **集中定义**：在既有 `ui/features/theme/spec.py` 扩展（不新增平铺 UI 模块）：冻结 `LayoutSpec` 覆盖窗口 / 侧栏 / 页头 / 详情宽度、卡片 / 网格 / 游戏卡片与全屏最小尺寸、切角、边框 / 选中 / 焦点 / 强调条 / 命中区、圆角与阴影显式零值、对话框节奏、密度 `compact` 与控件 / 行高；冻结 `BreakpointSpec` 覆盖游戏网格 540 / 900 断点与窄窗口 1120；`ThemeMotion` 扩展缓动控制点 `(0.7, 0.0)` / `(0.2, 1.0)`、淡入起点 `0.72` 与退出下限 `100ms`。`ThemeLayout` 引用 `layout_spec` / `breakpoints`，保留 U3 的 `type_scale` / `space_scale` 兼容。所有数值集中校验（正整数 / 正数 / 非负零值 / 断点顺序 / `0<ratio<1` / 缓动坐标范围）并冻结。
- **迁移与行为**：`paint_kit.py` 的 `DIALOG_*` / `FOCUS_INSET` / `FOCUS_WIDTH`（`draw_focus_keyline` 默认 inset 与线宽）读取 `LayoutSpec`；`main_window_chrome.py` 页头宽高 / 侧栏宽 / 品牌字号，`library_grid_view.py` 网格单元与滚动步长、卡片切角 / 边框 / 封面高 / 选中条，`game_fullscreen_cards.py` 卡片最小尺寸 / 切角 / 边框 / 焦点 / 状态覆盖切角与 `responsive_columns()`（`_relayout` 使用），`main_window.py` 最小窗口，`endfield_chrome.py` / `endfield_buttons.py` / `endfield_style.py` 的控件切角 / 边框 / 选中条 / 焦点线均改读 token，保持既有像素值不变（切角 3/4/5/6/7/8/9/12/14/18/22，边框 1、选中 2、焦点 1.4/inset 3/4、强调条 4）。
- **文档与审计**：新增 UI 代码禁止裸布局魔数，必须读取 `DEFAULT_LAYOUT_SPEC` / `DEFAULT_BREAKPOINTS` / `LayoutSpec` / `ThemeMotion` / `SPACE_SCALE` / `TYPE_SCALE`（评审规则写入 `DESIGN_SYSTEM.md` / `EXTENDING.md`）；`scripts/ui_component_catalog.py` 根宽度与面板切角读取 token，`manifest.json` 增加 `layout_tokens` 快照并继续 3 语 × 2 主题 × 100/125/150% 共 18 张截图 0 finding；新增 `tests/test_design_tokens.py` 5 项（spec 不可变 / 校验、`ThemeLayout` 引用与旧刻度兼容、迁移模块常量与源码去字面量、`responsive_columns` 与动效常量、目录单组 token 快照 0 finding）。
- **验证与边界**：定向测试 155 passed（`-W error`、离屏，小模块口径，R-08 保持 open）；目录 18 截图 0 findings，证据存 `<local-evidence>/v1.17.3/evidence/design-tokens-expanded/catalog/`；不改数据库 schema v26、设置 schema v13、界面状态 schema v2、三语 2,397 keys、版本号（源码仍 1.17.2，1.17.3 未发布）、CI job 或依赖；未新增未关闭风险。U12 `ThemeManager` 统一重绘通知尚未实现，运行时修改 `LayoutSpec` 仍不自动广播重绘。

## 24. ThemeManager 与统一主题重绘通知（2026-12-29，U12）

- **单一切换入口**：新增 `ui/features/theme/manager.py::ThemeManager`（`QObject`，`theme_changed = Signal(str)`），`ui/theme.py` 持有全局 `theme_manager` 并让 `set_active_theme` / `apply_app_style` 统一经其切换；`active_theme` / `card_palette` / `token_color` / `endfield_tokens` / `THEMES` 保持旧 API 兼容，未知主题仍回落到当前注册表的默认主题。`set_theme()` 先校验并原子更新当前 `ThemeSpec` 名称，递增 `cache_generation`，调用缓存失效回调清空 `endfield` 的卡片调色板 LRU 缓存，再发出信号与通知组件，返回是否实际变化；信号或单个监听器异常写日志且不阻断其余监听器。
- **弱引用组件与生命周期**：`register(component, callback=None)` 默认挂接 `component.apply_theme()` 无参钩子，使用 `WeakMethod` / `weakref` 持有，返回幂等 disposer；已销毁 QObject 通过 `destroyed` 信号与 `shiboken6.isValid` 自动剔除，不会访问失效 C++ 对象。MainWindow 在构造后注册 `_refresh_theme_visuals` 并在 `closeEvent` 注销；SettingsDialog 在 U4 `register_cleanup` 中注册 `_detach_theme`；U1 试点页所用 `AppShell` 在构造时注册、`dispose()` 注销；U3/U10 组件目录在每组生成时注册并注销。`shutdown()` 清空监听。
- **边界与验证**：主题只负责颜色 / 调色板缓存与重绘重排；语言切换仍由 `apply_app_language` 更新字体栈并清空 `ui_font` 缓存，主题不改变语言字体族。新增 `tests/test_theme_manager.py` 6 项覆盖单一切换与信号、disposer / 弱引用 / QObject 销毁、缓存失效与监听器失败隔离、旧 API 兼容与真实卡片缓存对象替换、AppShell 注销、MainWindow 关闭注销；现有 SettingsDialog 实时切换、Surface / AppShell 与布局审计回归通过。组件目录复跑 3 语 × 2 主题 × 100/125/150% 共 18 张 PNG + 0 finding，证据存 `<local-evidence>/v1.17.3/evidence/theme-manager/catalog/`；不改 schema / locale / 版本号，未新增未关闭风险。
- **验证与边界**：新增 `tests/test_ui_lifecycle_cleanup.py` 7 项（Esc 关闭 + 销毁慢全文搜索不阻塞且 worker 独立收尾、短索引准备取消、图像 / 漫画慢解码关闭销毁不阻塞且应用池收尾、设置磁盘扫描 Esc / close / accept 三条路径取消与 `heavy_disk` 释放 + 幂等；新测试私有引用 0）；定向回归 201 + 118 passed，Ruff / mypy / 架构守卫 / repo_metrics 通过。R-13 保持 open，仅移除其中 fulltext / 图片池项；其余 legacy daemon 线程与存储阻塞调用仍按风险登记跟踪。

## 25. 统一 UI 错误与状态反馈（2026-12-29，U7）

- **轻量呈现层**：新增 `ui/features/common/error_presenter.py`，提供 `ErrorPresenter`、`ErrorScope`（`dialog` / `inline` / `status`）、`ErrorAction`（`none` / `retry` / `cancel`）、冻结 `ErrorDialogRequest` / `ErrorPresentation` 与 `build_error_box()`。`describe()` 接受 `ErrorInfo` / `BaseException` / `str`，通过 B5 `to_app_error`、`sanitize_error_detail`、`format_error_for_user` 生成三语操作 key 文案和脱敏 detail；技术 detail 仅进入对话框 `detailedText` 或 status 模板，绝不将原始 `str(exc)` 作为可见消息。`present()` 支持传入重试 / 取消回调：默认 `QMessageBox` 使用 `Qt.TextFormat.PlainText`、`accessibleName` / `accessibleDescription`、默认焦点按钮、`detailedText`，关闭或取消触发取消回调、重试触发重试回调且不触发取消；`dialog_runner` 可注入 fake；内联 / 状态作用域写入回调或 `QLabel`（状态作用域复用 `announce_status(..., transient=False)`）；提供 `ErrorPresenter.describe()`、`build_error_box()` 与服务端 / 三语 key 完整性测试入口。
- **已迁移清单**：U4 设置保存失败（`main_window._show_settings_error`，保留本地化 key）；设置存储页备份 / 完整备份 / 完整恢复 / 恢复 / 元数据导入 / 导出 / 便携导出 / 诊断失败（`settings_dialog_storage.py`，同步 catch 与异步 `_on_storage_task_failed_info` 均走 presenter，保留可重试入口）；元数据导入 UI（同一存储页导入预览 / 提交边界）；更新检查 `_error_text`（`update_check_dialog.py`）；全文索引任务失败（`main_window_fulltext` 脱敏 + `settings_dialog_actions` status 包装）；导入预览分析与提交失败（`import_preview_dialog.py`）；阅读器加载错误（`reader_dialog._show_error`，保留 `ErrorInfo` 兼容）；图片查看器解码错误（worker / UI detail 脱敏，`_set_load_error` 走 presenter）；图片页相册 / 文件夹 / 单图 / 添加 / 隐藏图片错误（`features/images/image_page.py`，保留重试回调）；游戏启动失败（`main_window_games.py`，保留重试回调）；移动计划失败（`main_window_detail.py`，保留重试回调）；媒体对话框打开失败（`main_window_actions.py`，保留重试回调）。
- **待迁移清单（旧调用点，后续逐步迁移且禁止新增重复实现）**：`collections_dialog.py`、`collection_picker_dialog.py`、`collection_item_picker_dialog.py`、`game_actions_dialog.py`、`reading_queue_panel.py`、`maintenance_dialog_*.py`、`metadata_derivation_dialog.py`、`scan_rules_dialog.py`、`roots_dialog.py`、`bookmark_dialog.py`、`tag_common.py`、`features/storage/cleanup_list_dialog.py`、`features/mixed/mixed_page.py`、`features/mixed/mixed_manager_dialog.py`、`main_window_filter_state.py`、`main_window_selection.py` 及 `test_*` 中仍在拦截旧 `QMessageBox.warning` 的未迁移对话框路径。新路径（U4/U5/U8 及后续）必须调用 `ErrorPresenter`，不得直接拼接 `str(exc)` 或另建消息框。
- **验证与边界**：新增 `tests/test_ui_error_presenter.py` 6 项覆盖三语 / 脱敏（不泄露 token / 完整路径）、对话框请求与重试 / 取消 / 关闭回调、`build_error_box` PlainText / 无障碍名称描述 / 详情 / 默认焦点 / 按钮属性、内联 / 状态作用域不弹窗、三语错误 key 与操作包装完整、游戏启动失败迁移（重试回调）。定向回归：presenter 6 + error_contract / settings / settings_v13 / import_preview / image_viewer / image_ui / reader_dialog / game_actions / fulltext_stage6 / phase7_update 162 passed，game_ui 8、auto_fingerprints 6；Ruff / mypy / 架构守卫 / 版本守卫通过。未新增 locale key（保持各 2,397 keys），不改 schema / 版本号 / CI，未新增未关闭风险。

## 26. 公共 UI 测试驱动（2026-12-29，U2）

- **Driver 契约**：新增 test-only `tests/support/page_driver.py`：`PageDriver(page)` 只依赖页面公开 SurfacePageContract 快照（优先 `view_state()`，否则 `view_snapshot()`）、公开 `chrome_shell`（`summary_label` / `heading_label` / `button`）及公开页面 / 信号方法；`PageActionView` 暴露 `action_id` / `text` / `enabled` / `visible` / `checked` / `disabled_reason`。提供 `snapshot`、`surface_id`、`title_key`、`state_name`、`selection`、`available_commands`、`heading_visible`、`summary_visible`、`shell_visible()`、`action()`、`action_ids()`、`action_text()`、`action_enabled()`、`click()`、`summary_text()`、`heading_text()`、`connect_signal()`、`open_collection()`、`open_root()`、`retranslate()`、`apply_theme()`、`dispose()`；未知动作抛 `PageDriverError("unknown_action: ...")`，禁用 / 不可见动作 `click()` 返回 `False` 且不点击，缺失公开能力 / 信号 / 快照契约抛可读 `PageDriverError`。Driver 不持有或暴露页面内部 widget 细节，也不使用私有字段。
- **试点迁移与基线**：`test_shell_chrome.py` 的 `UnavailablePage` 与 `ImageBrowserWidget` 渲染 / 动作 / 语言 / 注入外壳测试迁移到 `PageDriver`，保留模型不可变、ChromeAction / 外壳转发、旧 `view_snapshot()` 身份、公开 `chrome_shell` 注入与信号断言；新增 `tests/test_page_driver.py` 4 项（暂不可用页语义 / 动作信号 / 语言重译、图片页根→合集→返回与禁用动作、未知动作 / 能力 / 信号错误、非法页面拒绝）。`scripts/check_architecture.py` 私有引用基线保持 `6398` 不增加，`test_page_driver.py` 私有引用 0；Ruff / 架构守卫通过，定向 28 passed（`test_page_driver.py`、`test_shell_chrome.py`、`test_surface_contract.py`、`test_unavailable_ui.py`）。不改生产代码 / schema / locale / 版本号；U8 将扩展 `ViewState` 并让 Driver 直接消费。
- **文档示例与边界**：`EXTENDING.md` §6 写入与 `tests/test_page_driver.py` 一致的 Driver 用法示例；后续 UI 测试禁止新增 `window._xxx` / `dialog._xxx` 私有引用（基线只降不升），像素审计仅保留少量专用 helper；不引入 UI 自动化新依赖，可在 T1 分片独立进程与离屏 QTest / QApplication 运行。未新增未关闭风险。

## 27. 页面 UI 稳定状态契约（2026-12-29，U8）

- **契约对象**：新增 `ui/features/shell/view_state.py` 并从 `ui/features/shell` 导出冻结、无 Qt 控件依赖、可 JSON 序列化的 `ViewState` / `CommandSnapshot` / `QueryState`。`ViewState` 包含 `surface_id`（与 `SurfaceSpec.key` 同命名规则）、`title` / `title_key`、`eyebrow` / `eyebrow_key`、`stats`、`ready` / `loading` / `empty` / `error`、脱敏 `error`、稳定 `selection` id、`commands`、`available_commands`、`generation`、`query` 以及兼容页头字段 `layout` / `heading` / `heading_visible` / `summary_visible`；不强制放大内容、封面或控件树。`CommandSnapshot` 字段为 `command_id` / `title` / `title_key` / `enabled` / `visible` / `checked` / `disabled_reason_key` / `disabled_reason` / `shortcut`，`snapshot_from_resolution` 与 `command_snapshots` 直接复用 `CommandRegistry.resolve`，不复制命令定义；`QueryState` 覆盖搜索、筛选键值、排序、分页、视图模式，排序 / 视图模式分别与 `FILTER_SORTS` / `LAYOUT_VIEW_MODES` 协调。`to_dict` / `from_dict` / `from_json` 只产出 JSON 基元，逐字段忽略未知 / 非法值并将未知状态、布局、generation、query 回退为默认值，损坏或非对象 JSON 返回安全 fallback。
- **试点与适配**：`UnavailablePage.view_state()`、`ImageBrowserWidget.view_state()` 通过 `view_state_from_chrome` 生成三语标题 / 统计与动作快照，保留旧 `view_snapshot() -> ChromeModel` 与既有信号 / 属性兼容；`_render_chrome` 递增 `_view_generation`，图片页根查询以 `QueryState(search=..., view_mode="cards")` 暴露、合集内为 `None`；`ReaderDialog.view_state()` 作为 W1 解析界面试点报告 `loading` / `ready` / `empty` / `error` 与脱敏错误，不读出正文或控件；`view_state_for_page` 优先 `view_state()` 并兼容旧 `view_snapshot()` / `ChromeModel`，`legacy_page_view_state` 适配只有 `current_category` / `current_card_key()` / `state` 等旧公开属性 / 方法的页面。新页面实现 `view_state()`；未迁移页面保持旧测试与行为。
- **Driver 与状态恢复**：`tests/support/page_driver.py` 改为只返回 / 消费 `ViewState` 与 `CommandSnapshot`（新增 `commands` / `query` 属性），`test_shell_chrome.py` 同步断言旧 `view_snapshot()` 与 `driver.snapshot` 并存。`ui_state.py` 增加 `SURFACE_STATE_KEY_ALIASES`（`nav.*` 与旧 `collections` → `mixed` 等映射）、`surface_state_key` / `layout_state_key` 与 `UiState.layout_for_surface` / `with_surface_layout`，按稳定 surface id 恢复 / 保存分类布局，非布局表面返回默认且不改 schema v2 序列化。测试：新增 `tests/test_view_state.py` 7 项（序列化 / 冻结 / 校验，未知值 / 损坏 JSON 回退，三语 `CommandRegistry` 禁用原因且无重复命令定义，Unavailable / Image 试点与旧快照兼容，Reader 解析试点 ready / error 与 W1 loading 状态，旧页面 adapter / `UiState` surface key）；定向联合 154 passed（含 reader / image / layout 旧测试），Ruff / mypy / 架构 / 版本 / 扩展指南守卫通过；未改 schema / locale / 版本 / CI，未新增未关闭风险。


## 28. 阶段 4B 前四项：控制器 / 列表状态 / 绘制层 / 测试去私有依赖（2026-12-29）

- **B4 controller-viewmodel（`de0e642`）**：`ui/controllers` 新增纯 Python `ScanController` 与泛型 `SelectionController[ItemT]`（`SelectionSummary`），`ui/viewmodels` 新增不可变页级 `UnavailableViewModel` / `ImageBrowserViewModel` / `ImageChromeState`；`MainWindow` 旧 mixin 保留兼容门面并委托 `_scan_ctl` / `_selection_ctl`，`main_window_base.py` 以精确类型声明且不新增 `Any`；`UnavailablePage` 与图片页 `_render_chrome` 只绑定 ViewModel。`check_architecture.py::controller_layer_violations` 禁止 `ui/controllers`、`ui/viewmodels` 导入任何 Qt 包或 `main_window*` / `features.shell`。
- **U5 query-list-state（`de0e642`）**：`ui/viewmodels/query_list_state.py` 提供 `ListStatus`、冻结 `ListState` 与 PEP 695 泛型 `QueryListViewModel[KeyT]`：请求代际、可注入时钟、append、防抖、取消、失败隔离、过期结果丢弃、稳定选中键恢复与订阅；图片、混合、阅读队列、合集工作区与 `main_window_catalog` 五页接入，旧公共方法与信号保留为适配器；`test_query_list_state.py` 8 项。
- **U6 renderer-layer（`5fed156`）**：`ui/rendering/__init__.py` 仅依赖 `QtCore` / `QtGui`，提供卡片 / 全屏 / 列表行几何、`elide_text`、徽标与状态胶囊布局、状态样式；`LibraryCardDelegate`、`GameFullscreenCard`、`LibraryRowDelegate` 作为壳调用 Renderer，视觉行为保持一致；`rendering_layer_violations` 禁止 rendering 导入 `QtWidgets`、`main_window`、`services`、`database`；`test_renderer_layer.py` 7 项。
- **U11 ui-test-decoupling（`37e7b1d`）**：`ImageBrowserWidget` 公开 `card_keys` / `card_titles` / `activate_card`，`ImageViewerDialog` 公开 `current_name_text`；`test_image_ui.py` 从 10 处私有引用迁移到 0 且保留业务断言；`architecture_baseline.json` 私有引用总基线 `6398 → 6388`（逐文件只降不增）；`EXTENDING.md` 新增 §8/§9 指南。附带将 `tests/test_window.py` 两处设置保存失败断言对齐 U7 `ErrorPresenter` 契约（`682d403`），不改变产品代码。未改 schema / locale / 源码版本 / CI job 名；未 push / tag / Release；R-08 等既有风险状态不变。

## 29. 功能切片守卫与选择器 / 导入刷新修复（2026-12-29，U9 / F-07 / F-14）

- **U9 功能切片组织**：`ui/features/__init__.py` 以字面量 `FEATURE_SLICES: dict[str, tuple[str, ...]]` 登记 `common` / `images` / `mixed` / `shell` / `storage` / `theme` 六个现有切片及稳定入口模块；`check_architecture.py::feature_slice_violations` 通过 AST 读取清单，拒绝未登记切片、缺失切片 / 入口、缺 `__init__.py` 文档字符串以及切片内导入 `main_window*`，不搬迁旧平铺模块、保持旧 imports / 测试兼容；`EXTENDING.md` §10 记录切片内 view / viewmodel / state / commands / descriptors / 局部 helper / feature 测试约定与 `tests/test_feature_slices.py` 的临时 fake feature 示例。
- **F-07 取消语义**：`image_page._add_pictures` 与 `mixed_manager_dialog._add_members` 改为先判断 `exec_and_release(picker) == QDialog.DialogCode.Accepted`，未接受时直接忽略选择结果，取消无写入 / 无 changed 信号，确认路径保持原有写入与 changed；与 `collections_dialog.py` / `reading_queue_panel.py` 的既有模式一致。
- **F-14 导入后刷新**：`SettingsDialog` 新增 `metadataImported = Signal(object)`，`settings_dialog_storage.import_done` 状态文案更新后发出结果；`MainWindow._open_settings` 连接公开槽 `apply_metadata_import_result`，仅对 `MetadataImportResult` 且 `changed_item_ids` 非空时 `_reload_items(preserve_selection=True)`、刷新仍存在的当前项详情并刷新馆藏统计，空变更 / 非法结果直接返回 `False`；失败路径不触发信号 / 不刷新。
- **验证与边界**：失败回归 `tests/test_picker_metadata_refresh.py` 4 项先红（4 failed）后绿（4 passed）；`tests/test_feature_slices.py` 3 项；定向回归 74 passed、窗口 / 布局审计 / 架构 / 版本 / 扩展指南 87 passed（`-W error`、离屏）；Ruff 559 files、Ruff check 通过、mypy 295 source 通过、`repo_metrics` 295 source / 169 UI / 200 test、`check_architecture.py --check`、`check_release.py` 1.17.2、`test_version.py` 与仓库卫生通过。未改 schema / locale / 版本 / CI job；未 push / tag / Release；R-08 / R-09 / R-10 / R-13 / R-15 / R-17 等既有风险状态不变。

## 30. 全屏运行态徽标与独立解析 worker（2026-12-29，F-16 / W1）

- **F-16（`cabfd2a`）**：`GameFullscreenCard` 运行中徽标背景取 `selected_bg`、前景取 `title_selected`，非运行态取 `offline_bg` / `offline_text`，消除原 active / inactive 同色分支；保留 `active` 构造参数与 `set_active()`、状态文本、几何、焦点 / 点击逻辑与无障碍名称。`test_game_fullscreen.py` 新增浅 / 深主题 active 与非 active 徽标背景像素断言。
- **W1 进程模型与协议**：新增 `media_worker.py`（独立子进程，`sys.executable -m media_library.media_worker`；冻结态经 `gui.main` 识别 `--media-worker` 使用同一可执行文件；原 `app.main`，2027-01-01 拆出 Qt 入口，见 §33）、`media_worker_client.py`（`MediaWorkerClient` 长生命周期子进程、互斥请求、版本化 4 字节长度前缀 JSON 帧、请求 1 MiB / 响应 16 MiB 上限、30s 可覆盖超时、超时 / 退出 kill 并在下一次请求重启、Windows `CREATE_NO_WINDOW`、白名单环境变量不含代理 / 凭据）与 `media_parse.py`（窄门面与默认客户端关闭钩子）。worker 只接受允许操作（`ping` / `load_book` / `extract_source` / `read_comic_page` / `probe_comic_pages` / `render_thumbnail` / `parse_local_media`）与绝对存在的媒体路径，不写文件、不联网、不读配置 / 凭据；错误映射回 `ReaderError` / `SourceTooLarge` / `SourceUnsupported` 等既有类型。
- **W1 接入与边界**：`ReaderDialog` 首次书籍加载与 `text_index` 文本抽取走隔离门面（保留 `text_index.extract_source` 显式测试补丁 seam）；`ThumbnailCache` 缩略图生成改为 worker 返回有界 JPEG 字节后由父进程写缓存；`LocalMetadataService` 的漫画归档 / EPUB / 音频文件候选解析走 worker；漫画页读取与探测 helper 提供隔离 API。`packaging/media_library.spec` 增加 worker 隐藏导入。进程隔离用于崩溃 / 卡死 / 内存回收，不是权限沙箱；剩余直接解析入口（图片查看 / 对比直接 Decode、QtPdf 视图与重复页扫描、主进程内已受限的 NFO / ComicInfo / LRC 字节解析）与理由记录于 `SECURITY.md` 与 `SECURITY_MODEL.md`，R-17 继续跟踪该边界。新增 `tests/test_media_worker.py` 8 项覆盖帧校验、未知 op / 版本、绝对路径校验、解析一致性、并发、worker 被杀重启、超时 kill、启动失败、缩略图与冻结入口；不改 schema / locale / 源码版本。（初始实现边界；后续补完与残余入口审计见 §31。）
- **验证与边界**：定向 worker / 阅读器 / 索引 / 本地元数据 / 缩略图相关测试通过（`-W error`、离屏）；Ruff / mypy / `repo_metrics` / 架构 / release / version / hygiene 通过；未 push / tag / Release，既有风险状态不变。

## 31. W1 补完：全用户媒体入口迁入 worker 与阅读器异步（2026-12-29，W1）

- **协议与解析扩展**：`media_worker` 新增白名单操作 `decode_image` / `image_dhash` / `scan_pages` / `pdf_probe` / `pdf_render_page` / `normalize_cover` / `bookmark_icon` / `read_lrc`，`parse_local_media` 增加 `nfo_file` / `comicinfo_file` / `lrc_file` kind；图片解码在 worker 统一 48 MP 上限并返回受控 PNG / JPEG；PDF / 重复页在 worker 内以离屏 QtPdf 打开与渲染、每次开合避免 Windows 文件锁；`media_parse` 暴露对应隔离门面，客户端校验结果与 `ImageTooLargeError` 跨进程重建。
- **阅读器异步与 PDF 视图**：`ReaderDialog` 非 PDF 加载改为应用级解码池异步任务（`_BookLoadBridge` / `_BookLoadTask`，递增 generation），先展示 loading 态，关闭 / 切换后丢弃迟到结果并断开桥；漫画尺寸探测在同一任务内完成；文本恢复位置在异步 `_setup_text` 后经 singleShot 调度；`pdf_reader_view.py` 重写为 worker 探测 / 按需渲染页面 + 竖向滚动视图，保留导航、缩放预设、页码 / 滚动比例位置与错误态信号。
- **全入口迁移**：图片查看 / 对比（`image_viewer.load_qimage*`）、相似图片 dHash、重复页 CBZ / PDF 扫描、封面归一化（`covers.save_cover_from_path`）、书签图标导入、本地元数据 NFO / ComicInfo / LRC、漫画页读取 / 探测与 LRC 读取全部经 worker；保留主进程的仅网络提供方返回字节解析（`save_cover_jpeg` / `dlsite_sync`）、自检合成图与 import 检查、派生缓存读取、应用自有 ZIP 格式与 worker 内部原语，理由与上限记录于 `SECURITY.md` / `SECURITY_MODEL.md`。
- **验证与证据**：定向回归 667 + 52 passed（`-W error`、离屏）、Ruff 563 files、mypy 298 source、架构守卫、`check_release.py` 1.17.2、repo_metrics 298/169/201、hygiene、version 18 通过；新增性能内存基线、冻结 worker 启动 / 操作验证与 `--self-check` 证据；R-17 关闭（残余为已文档化的非权限沙箱与可信边界）；未改 schema / locale / 版本号，未 push / tag / Release。

## 32. 近期稳定性与供应链收敛索引（2026-12-30）

> 本节收敛近期实现与风险状态，避免早期带日期条目中的当时决策被当作现行规则；最新风险状态始终以 `<local-evidence>/v1.17.3/execution/RISKS_FUTURE.md` 与 `docs/STATUS.md` 为准。

- **Worker 协议与进程池**：协议已升级为 v2 JSON 控制头 + 二进制尾帧（业务预算与传输控制头分离，透明通道统一无损 PNG 回传，不再使用 §30 初始实现的 16 MiB 一刀切响应帧与白底 JPEG 回退）；进程池采用 2 槽 worker lane（独立写锁、按 request_id 分发、协作取消与分槽超时重启），stdin 关闭与帧写入互斥。
- **恢复与凭据状态**：R-01、R-03～R-06、R-13、R-15、R-16 已修复关闭（本地提交未 push）——持久回滚快照与启动中断自动回滚、全表内容摘要核验、单库恢复 Journal、导出对账、对话框任务迁 `TaskScope`、凭据失败迁移立即剥离磁盘明文均生效；已 `done` 恢复增加 `applied` 标记幂等保护不被重启误回滚，恢复入口加跨进程互斥锁防多实例并发交叉操作。
- **Actions 引用策略更新**：覆盖 N3（2026-12-28）“Actions 维持 major tag”的当时策略——GitHub Actions 现全部按 40 位 commit SHA 固定并保留 `# v7` 注释供 Dependabot 周检（R-16 closed）。当前 `accepted` 仅剩 R-02、R-11，`open` 仅 R-10、R-27（绑定 V2～V4）。

## 33. 分层解耦与依赖守卫（2027-01-01）

- **入口分层**：新增 `gui.py` 作为唯一 Qt 桌面入口，承载 `main()` 与 `--media-worker` / `--self-check` 分发；`app.py` 改为无 UI 的组合根（`bootstrap()` / `AppContext` / 五段 wiring / `release_instance_lock()`），单实例锁的 `QLockFile` 仅在 `bootstrap(single_instance=True)` 时按需导入。`__main__.py`、`pyproject.toml` 的 console script、`packaging/entry.py` 与 worker 入口测试改指 `gui.main`。核心 `playback/` 不再携带开发用验证窗口：原 `playback/lab.py` 迁至 `scripts/playback_lab.py`，核心包与安装包不包含该手工 UI，`format_clock` 文本测试改从 `ui.formatting` 导入。

- **错误合同叶子**：`LibraryError`、`ImportPreviewError`、`ImportPreviewCancelled`、`BackupError`、`MoveError`、`MaintenanceError`、`OperationJournalError`、`ReaderError`、`UpdateCheckError` 统一在 `errors.py` 定义，原领域模块（`library.models`、`import_models`、`backup`、`moving`、`maintenance_common`、`operation_journal`、`reader_models`、`update_check`）保留名称重导出；`errors._classify_legacy_error` 移除 8 个领域模块的函数内导入，旧异常类型、字符串与 `.to_app_error()` 保持兼容。

- **基础设施与搜索叶子**：新增 `search_sql.py` 承载 CJK bigram SQL 函数与连接注册，`database.py` 直接导入该叶子，不再延迟导入 `search_index`；`search_index.py` 保留 `bigram_tokens` / `register_sql_functions` 重导出，`text_index.py` 直接使用叶子。`portable_metadata.py` 的 `BackupError` 改从 `errors` 导入，解除与 `backup` 的双向引用。

- **worker / reader 边界**：新增 `worker_results.py` 承载 `deserialize_book` 纯解码，`media_worker_client` 不再导入 `media_worker`，`media_worker` 保留兼容重导出；`ComicArchiveLimits`、`ComicProbeResult` 及归档预算常量移入共享 `reader_models.py`（`reader_comic.py` 与 `reader.py` 重导出旧路径），客户端与 `media_parse` 不再导入漫画实现；新增 `pdf_issue.py` 叶子承载 PDF 加密标记检测与 issue 原语，`worker_pdf` 不再导入 `duplicate_pages`。`backup` 仍可调用 `portable_metadata` 与 `search_index`，方向保持单向。

- **守卫与文档**：`scripts/check_architecture.py --check` 新增 `dependency_layer_violations`，强制导入时依赖无环、仅 `ui/**` 与 `gui.py` 可导入 UI（含延迟 / 类型导入）、仅 `__main__.py` 可导入 `gui`、`errors` / `pdf_issue` / `search_sql` / `worker_results` / `database` 叶子合同与 worker 边界；`tests/test_architecture_guard.py` 新增正负例覆盖。依赖规则、解耦清单与剩余 UI 内部环记录于 [DEPENDENCIES.md](DEPENDENCIES.md)，并在 ARCHITECTURE / PROJECT_MAP / EXTENDING / 根 README / 文档索引中链接。

- **结果**：模块导入时运行时 SCC 保持 0；完整图（含 `TYPE_CHECKING` 与函数内延迟导入）非 UI SCC 由 3 个（96 混合、26 核心、2 `database`/`search_index`）降为 **0**，剩余 5 个 SCC 全部在 `ui/` 内（7 / 4 / 3 / 2 / 2 模块）；非 UI 模块对 UI 的直接导入边由 7 条（`app.py` 2、`playback/lab.py` 5）降为 **2 条，且仅来自 `gui.py`**；`errors` 对领域模块的反向导入由 8 个降为 0。`ui/` 中仍存在 33 个模块仅在 `TYPE_CHECKING` 下引用 `app.AppContext`，为有意保留的类型耦合。

- **验证与边界**：4 分片全量 **2251 executed / 2247 passed / 4 skipped / 0 failed**（`-W error`，249.0 秒，分支覆盖率 **86.7790%**；固定 4 skip 为 symlink / POSIX FIFO 环境项），`coverage_trend.py --require-all-services` exit 0；Ruff check / format（582 files）、mypy（304 source files）、repo_metrics（304 / 169 / 208）、架构守卫、发布元数据 1.17.3、仓库卫生（627 tracked）、文档与契约测试 59 passed；无头 `import media_library.app` 不加载 `ui` / `PySide6.QtWidgets`，`scripts/playback_lab.py --help` 冒烟通过。定向回归含错误合同、短词索引、worker（含 `--self-check` 分发）、漫画预算、重复页、便携元数据、引导与新增架构守卫负例测试。证据在 `<local-evidence>/v1.17.3/ad/` 与 `<local-evidence>/v1.17.3/evidence/architecture-2027-01-01/`（未提交）。不改数据库 schema、设置 / 界面状态 schema、locale、版本号、CI 必需 job 或公开导入路径；未 push / tag / Release，未重建冻结产物。在提交 `0ad63a8` 时点既有冻结资产仍不对应当前 HEAD，**当时 R-38 为 open**；后续重建与关闭记录见 §34。

## 34. 恢复安全、验证隔离与发布来源（2027-01-01）

- **恢复与回滚边界**：完整恢复 / 回滚在替换 `covers/`、`bookmark_icons/` 前要求数据目录与目标为真实目录，拒绝符号链接 / junction / 未知重解析点；回滚数据库覆盖改用不自动迁移的原始 SQLite 连接，避免旧 schema 迁移失败阻断回滚。
- **恢复后的写隔离**：恢复成功后通过 `close_after_restore` 强制关闭设置对话框与主窗口，跳过“游戏运行中”确认且不记录旧游戏会话；`enter_restore_maintenance` 暂停游戏计时器，离开时再恢复；回滚失败后关闭设置对话框即退出应用并保留维护状态。
- **自检、worker 与入口**：`--self-check` 使用与 GUI 相同的单实例锁；`gui.py` 在 `--media-worker` / `--self-check` 分发后才导入 Qt / UI；WorkerLane 的 stdin 写入受请求超时约束，终止 / 关闭路径不再等待阻塞写锁，响应与失败结果在 pending 锁内发布；安装验证固定 `MEDIA_LIBRARY_HOME`、校验报告 `home` 并为 `/DIR`、`/LOG` 加引号。
- **发布来源与工具**：`packaging/build.ps1` 在 `.media-library-install` 记录 `source_commit` / `source_dirty` / `built_at` / `python` / `pyside6`；`scripts/build_provenance.ps1` 与 `publish_frozen_release.ps1` 要求干净构建、源提交为 HEAD 祖先、冻结输入在后续文档回填中未变化，并复核便携包标记；`release.ps1` 支持 `-Python` / `MEDIA_LIBRARY_PYTHON`，构建后端固定 `setuptools==84.2.1`，Inno Setup 检查 7.x。
- **验证与边界**：本地提交 `4a362be` 上全量 **2267 executed / 2263 passed / 4 skipped / 0 failed**（`-W error`，310.1 秒，分支覆盖率 **86.7994%**）；Ruff / format 585 files、mypy 304、架构 / 发布 1.17.3 / 仓库指标 304-169-211 / 卫生通过；构建源码提交 `4a362be`、`source_dirty=false`，安装器 / 便携包哈希见 [PACKAGING.md](../guides/PACKAGING.md) §6，冻结自检 / worker IPC / 隔离安装验证通过，**R-38 关闭**。未 push、未打 v1.17.3 tag、未创建 GitHub Release；剩余 R-10 为远端 CI / tag / Release 门。

## 35. 第二轮复审修复：跨版本回滚、资产来源与 worker 生命周期（2027-01-01）

- **跨版本回滚**：数据库回滚按快照原始 schema 恢复，不在覆盖阶段执行迁移；校验使用独立的原始 `sqlite3` 连接比较 schema 与全表逻辑摘要，成功后再由启动初始化统一迁移到 v26，避免旧 schema 快照在恢复阶段被误判失败。
- **构建与发布绑定**：`packaging/build.ps1` 的 dirty 检测纳入未跟踪（非忽略）文件，并在发行目录根写入 `build-manifest.json`（版本、来源提交、干净状态、工具链以及实际构建的 installer / portable 大小与 SHA-256；跳过的资产不写入条目）。`scripts/build_provenance.ps1` 新增 `Assert-BuildManifestBinding` 并接入 `publish_frozen_release.ps1`，把安装器和便携包完整字节绑定到同一来源提交；清单缺失、来源不符或任一资产大小 / 哈希不符都会拒绝发布。
- **Worker 取消与超时**：`cancel()` 先启动 grace 强制取消计时，再在相同截止时间内尝试取得写锁并写入取消控制帧；控制帧与请求帧共用 watchdog 写入路径，超时或放弃时清理 control id。请求超时在 pending 锁内登记 `_timed_out` 标记，迟到响应被丢弃；`_detach_current` 仅在 generation 匹配时接管，避免超时线程终止新 worker。
- **自检与强制退出**：`--self-check` 延迟导入 `.app`，先解析路径并验证可写，持有单实例锁直到报告写完与打印完成；`.app` 导入失败时仍输出结构化失败报告。恢复成功后的关闭启动 1.5 秒兜底计时器，仅在窗口仍可见时调用 `QApplication.quit()`，避免隐藏窗口测试或已关闭窗口被误退出。
- **验证与边界**：本地提交 `6d5f021` 上 4 分片全量 **2272 executed / 2268 passed / 4 skipped / 0 failed**（`-W error`，247.7 秒，分支覆盖率 **86.7819%**）；Ruff / format 585 files、mypy 304、架构 / 发布 1.17.3 / 仓库指标 304-169-211 / 卫生 631 tracked 通过；构建源码 `6d5f021`、`source_dirty=false`，`build-manifest.json` 626 B 绑定安装器与便携包，后续文档回填后来源预检仍通过；冻结自检、worker IPC、单实例锁探针、唯一 AppId 变体隔离安装验证与 `winget validate` 通过。最终正式 AppId 安装器未直接安装验证（与变体使用同一 app 构建目录，字节由清单绑定）；未 push、未打 tag、未创建 GitHub Release，剩余 R-10 为远端发布门。
