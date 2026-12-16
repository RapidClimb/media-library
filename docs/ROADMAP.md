# 阶段路线图

更新时间：2026-12-15

| 阶段 | 功能 | 验收标准 | 状态 |
|---|---|---|---|
| 0 | 需求、环境与工作约定 | 需求澄清、环境检查、版本管理和文件布局确定 | 已完成 |
| 1 | 工程骨架 | PySide6 窗口可打开；中英文可实时切换并保存；配置、日志、SQLite 迁移可用；测试通过 | 已完成 |
| 2 | libmpv 播放技术验证 | 在本机嵌入 libmpv，用合成测试视频验证播放、暂停、跳转、音声及外挂 ASS/SRT 字幕 | 已完成 |
| 3 | 扫描与馆藏界面 | 配置媒体目录，按顶层条目扫描入库，显示网格与详情，支持搜索；离线硬盘保留记录 | 已完成 |
| 4 | 内嵌播放与媒体计时 | 图片查看、视频/番剧/音声内嵌播放；记录最近播放时间和会话/累计时长 | 已完成 |
| 5 | 游戏启动与计时 | 选择并启动主程序，跟踪进程树；记录最近启动时间、累计时长和会话历史 | 已完成 |
| 6 | 元数据框架与 DLsite 边界 | 统一提供方接口、手动录入/绑定、候选与置信度；其他来源留空接口；DLsite 按边界验证 | 已完成 |
| 7 | “待整理”入口与安全移动 | 分类建议、确认、整项移动、跨盘复制校验和冲突处理；只用合成文件验证，移动记录可追溯 | 已完成 |
| 8 | 标签管理与筛选 | 标签增删改、合并、颜色、批量关联；组合筛选与全部/任一匹配；不覆盖手动标签 | 已完成 |
| 9 | 网站书签与界面完善 | 仅存网址、标题、图标、简介和标签；完善收藏/排序/搜索、双语和 Steam 风格详情页 | **已完成（待用户验收）** |
| 10 | 打包与安装程序 | PyInstaller + Inno Setup；可写目录检查，生成 `app\`、`data\` 和各类目录；升级/卸载不改媒体与数据 | **已完成（待用户验收）** |
| 10.1 | v1.1.0 播放器与安装路径改进（用户验收反馈） | 播放器改为 PotPlayer 风格：可拖动进度条、停止、音量 / 静音、快捷键、全屏、可折叠播放列表与底部播放记录；安装器全新安装默认第一个非系统固定硬盘，升级沿用旧目录 | **已完成（待用户验收）** |
| 10.2 | v1.2.0 DLsite 新条目自动元数据（用户验收反馈） | 仿照 Mysterken/DLsiteMetadata v1.17：只对新增的 games / anime / voice 且恰好匹配一个 RJ 的条目，调用 fetchProduct 获取标题、社团、发售日、简介、标签、封面；已有 / 其他条目 / 其他编号不查；10 秒间隔、403/429 停止 | **已完成（待用户验收；本机直连网络未通）** |
| 10.2.1 | v1.2.1 半自动获取与进度条（用户验收反馈） | 取消扫描后的自动联网；新增详情“重新获取”、工具栏“获取新媒体（N）”“全量获取（N）”；获取时显示“正在获取：RJ…”进度条；仅新 / 未获取条目进入“获取新媒体”；小功能只升修订号 | **已完成（待用户验收）** |
| 10.2.2 | v1.2.2 公开 API 与内代理（用户反馈直连被拒） | 改用 `dlsite.null-base.com` 归一化作品 API；每次请求动态读取系统代理并支持 `MEDIA_LIBRARY_METADATA_PROXY` 内代理；封面经代理从 img.dlsite.jp 下载；三个测试 RJ 实测成功 | **已完成（待用户验收）** |
| 10.3 | v1.3.0 Steam 风格设置页、默认/黑暗主题、版本号 | 界面不再显示“阶段 10”，改显示版本号；右上角“设置”打开 Steam 风格设置页，语言与外观模式（默认浅色 / 黑暗深色）移入设置页，切换即时生效并保存；两套 Steam 风格主题 | **已完成（待用户验收）** |
| 10.3.1 | v1.3.1 设置入口移到左下 | 按用户反馈把“设置”按钮从右上角挪到左侧栏左下部分（提示卡下方、版本号上方）；只升 patch，功能不变 | **已完成（待用户验收）** |
| 10.4 | v1.3.2 Step 1 发布工程基线（仍不公开发布） | 用户选定 GPL-3.0-only；新增 LICENSE、CI、贡献指南 / Issue 模板、README 截图；自检在无 libmpv 时可跳过；安装包随附 LICENSE | **已完成（发布待用户授权）** |
| 10.5 | v1.4.0 Step 2 元数据缓存、网络与代理设置 | schema v10 metadata_cache；缓存优先 / 失败回退 / 清除；限流冷却 60 秒持久化；设置页“界面与网络”支持系统 / 不使用 / 自定义代理、测试连接、应用设置与缓存统计；client 热更新代理 | **已完成（待用户验收）** |
| 10.6 | v1.4.1 Step 3 第一阶段：任务中心与元数据控制器 | 抽出 TaskCenter / MetadataController / PendingTaskStore；扫描与元数据 worker 迁出主窗口；失败任务持久化并在重启后可通过“重试失败（N）”重试；测试 160 通过；主窗口仍约 2180 行，继续拆分 | **进行中（尚未达到 <1200 行目标）** |
| 10.7 | v1.4.2 Step 3 收尾：设置控制器与回滚 | 抽出 SettingsController（语言 / 主题 / 网络校验、保存、应用）；网络设置应用失败时回滚旧配置与 client；按用户要求不再追求行数硬指标，Step 3 完成；测试 161 通过 | **已完成（待用户验收）** |
| 10.8 | v1.5.0 Step 4 第一项：播放位置记忆与续播 | schema v11 playback_positions；PlaybackPositions 服务与 is_resumable 边界；PlayerDialog 定位上次文件并续播、播放中 / 关闭 / 切换保存、EOF 清除、“重新播放”忽略续播；测试 166 通过 | **已完成（Step 4 部分完成，待用户验收）** |
| 10.9 | v1.6.0 Step 4 第二项：数据库备份 / 元数据导出 / 恢复 | BackupService：VACUUM INTO 备份 + 校验 + 原子替换；metadata JSON 导出；恢复前校验 / 自动安全备份 / SQLite backup API + 迁移；设置页“存储与备份”卡片与按钮；测试 170 通过 | **已完成（Step 4 部分完成，待用户验收）** |
| 10.10 | v1.7.0 Step 4 第三项：封面缩略图缓存 | ThumbnailCache 惰性生成 480×270 JPEG 到 data/thumbs，key 含路径 / mtime / 大小 / 尺寸；库卡片 delegate 优先读缩略图、失败回退原图；测试 173 通过 | **已完成（Step 4 部分完成，待用户验收）** |
| 10.11 | v1.8.0 设置页版本概要与软件使用指南 | 设置页内容改可滚动；新增“版本概要与使用指南”卡片（版本 / 许可证 / schema 概要 / 打开指南）；GuideDialog 9 章节中英双语；测试 174 通过 | **已完成（待用户验收）** |
| 10.12 | v1.9.0 Step 4：可选目录监视、后台缩略图预取与大库基准 | LibraryWatcher + 3s 防抖；设置 schema 3 watch_folders 默认关；设置页复选框；TaskCenter 后台缩略图预取（200 上限）；scripts benchmark + docs/BENCHMARK.md；测试 178 通过 | **已完成（Step 4 除播放器增强外完成，待用户验收）** |
| 10.13 | v1.10.0 Step 4 完成：播放器选项 + 自检优化 | 音轨 / 字幕下拉、倍速 0.5×–2×、A-B 循环（≥0.5s，切文件清除）；MpvEngine 相关属性方法；--self-check report_version 2 新增 DB 完整性、翻译完整、配置 / 目录 / 库统计、待处理计数；测试 179 通过 | **已完成（待用户验收）** |
| 10.14 | v1.11.0 Endfield 工业机能风 UI 重构 | 参考 endfield-ui-skill 与 YHMX（不使用游戏素材）；纸白 / 墨黑 / 单一荧光黄、深色命令栏、三色条、`//` 眉标、Saira 打包、直角卡片、`No.xxx` 记录、黄底选中、对话框 / 播放器 override、设置文案去 Steam；测试 182 通过 | **已完成（待用户验收）** |
| 10.15 | v1.12.0 QSS → QPainter 自绘控件 | 新增 ChamferButton（切角 / 编号导航 / hover / 选中 / 焦点）、CommandRail（深色侧栏斜线）、TechBackdrop（等高线 / 斜线背景）、CornerPanel（详情 / 设置切角）；卡片右下切角；主题 token 动态解析；测试 183 通过 | **已完成（待用户验收）** |
| 10.16 | v1.13.0 全量去除 QSS + 多来源元数据 | EndfieldStyle(QProxyStyle) + 程序化 polish + 全部弹窗 / 播放器自绘 / 配色；删除所有 setStyleSheet 与 style_for；Steam / Bangumi / VNDB / 可选 TMDB provider，显式来源搜索、后台线程、限速、代理、缓存、手动确认；调研 docs/METADATA_SOURCES.md；测试 192 通过 | **已完成（待用户验收）** |

## 每阶段工作流

1. 只实现当前一个功能，写清验收条件。
2. 在短期功能分支上开发；不顺手加入后续功能。
3. 使用合成数据测试；运行 `pytest`、`ruff check`、`ruff format --check`。
4. 手动验证程序窗口和真实行为；检查 `git diff` 与 `git status` 无敏感或用户数据。
5. 合并到 `main`，推送并打标签（阶段完成时）。等待用户确认后再进入下一阶段。

## 阶段 1 已交付

- 项目与独立 `.venv`、本地 Git 仓库。
- 程序入口 `python -m media_library` 与 `media-library` 命令。
- 配置 `AppSettings`/`SettingsStore`：原子写入、未知/损坏内容回退默认值。
- 日志：包日志写入 `data/logs/application.log`，自动轮转。
- SQLite：`Database.connect()`、迁移记录表、基础迁移 v1、版本过新保护。
- 中英文翻译表与 `Translator` 实时通知，完整覆盖当前界面。
- 最小主窗口：六个分类的导航预览、阶段与状态面板、语言选择器、自绘程序图标。
- 自动化测试覆盖路径、翻译、设置、数据库迁移、启动初始化和窗口交互。

## 阶段 2 已交付

- 已下载并校验 mpv 官方 GitHub CI 的 libmpv LGPL 运行库（mpv `v0.42.0-dev-g97f1d5071`，x86_64，Windows；SHA-256 见 docs/THIRD_PARTY.md），放在 `.local\libmpv\`（忽略、不提交）；安装 python-mpv `1.0.8`。
- `media_library.playback.engine.MpvEngine`：将 libmpv 绑定到 Qt 原生窗口；按 `file-loaded` 事件同步加载本地文件；支持外挂 SRT/ASS、播放/暂停、绝对/相对跳转、轨道查询、日志桥接与同步销毁。
- `media_library.playback.sample_media`：用 FFmpeg 生成 8 秒 960×540 H.264/AAC MP4、6 秒 MP3、6 秒 FLAC，以及 UTF-8 SRT 和带黄色描边样式的 ASS 字幕；全部为合成素材。
- `media_library.playback.lab`：可运行的独立“播放验证”窗口，含四个样本按钮、暂停/前进/后退/重播、时间与进度、实际选中的轨道、当前字幕和 libmpv 日志。
- 真实桌面验收：
  - MP4 + 外挂 SRT 在 Qt 窗口内渲染；显示“视频 · h264 · 960×540 / 音轨 · aac · 1ch · 48000Hz / 字幕 · subrip · 外挂”；
  - 暂停后约 1.1 秒内时间保持 `00:02 / 00:08` 不变，视频停在当前帧；
  - 暂停状态前进 2 秒后跳到 `00:04 / 00:08` 并显示第二条 SRT；恢复播放后时间继续前进；
  - ASS 样本选中 `ass` 外挂字幕，画面显示黄色描边及中英文两行文本；
  - MP3 与 FLAC 样本分别解码为单声道 48 kHz 音轨，日志使用 WASAPI 输出并持续推进播放时间；
  - 从暂停的 ASS 视频切换到音声时曾发现“保持暂停”问题，已修复（每次显式加载都开始播放）并加入回归测试。
- 自动化验证：真实 libmpv 测试覆盖文件加载、轨道识别、暂停时间冻结、暂停中跳转、恢复播放、结束状态、外挂 SRT/ASS 与 MP3/FLAC；全套 **29 项测试通过**，Ruff 检查与格式检查通过。
- 主窗口阶段徽标/侧栏进度已更新为阶段 2，下一阶段提示为“扫描与馆藏界面”。
- 已知说明：当前 libmpv 使用开发版构建（非稳定版）并包含 LuaJIT；pytest 配置关闭 faulthandler 以避免 LuaJIT 首次机会异常的噪音。正式发布前在打包阶段再评估固定版本、LGPL 许可随附和干净环境验证。

## 阶段 3 已交付

- SQLite 迁移升级到 **schema v2**：新增 `library_roots`（分类、卷序列号/卷标、相对路径、最后已知路径、是否默认、扫描时间与错误）和 `library_items`（所属目录、顶层相对路径、名称/标题、分类、类型、大小/修改时间、缺失标记、索引时间）；唯一约束避免重复条目。
- `media_library.library`：
  - `WindowsVolumeResolver` 通过 Win32 `GetVolumeInformationW` 读取卷序列号，按“卷序列号 + 相对路径”定位目录；移动硬盘换盘符后仍可解析，未挂载时返回离线。
  - `LibraryService` 负责首次创建并登记五个默认分类文件夹（`游戏`、`番剧`、`视频`、`图片`、`音声`）；登记只做一次，之后用户移除某默认目录不会被自动加回。
  - 扫描只读取各目录顶层文件/文件夹（`os.scandir`，不递归游戏目录），忽略点文件、`Thumbs.db`、`desktop.ini` 等；文件标题取去扩展名后的名称，文件夹保持原名；被忽略的辅助内容不会成为馆藏。
  - 离线目录扫描直接保留原有条目；目录内消失的条目先标记为缺失（`missing`），重新出现则恢复，不丢数据库 ID。
  - 搜索按标题/文件名子串匹配（SQLite `LIKE … ESCAPE`，`%` 与 `_` 按字面量处理），支持当前分类或全部馆藏；移除目录只删索引，不删除本地文件。
  - 所有 SQLite 连接在每次操作后显式关闭，避免 Windows 上占用卷/数据库文件；扫描在后台线程执行，不阻塞界面。
- 主窗口已替换为馆藏界面：
  - 左侧“全部馆藏”加六个分类导航（00–06），右侧上方为标题、界面语言、搜索、管理目录与扫描按钮、条目统计与扫描摘要。
  - 自绘卡片网格（3 列/可随窗口宽度换列）：分类渐变封面占位、标题、分类与类型、离线/缺失覆盖标记；支持单选、键盘选择与滚动。
  - 详情面板显示封面占位、标题、可用/离线/文件缺失徽标、分类、类型与大小、完整位置、媒体库目录、最近索引时间。
  - 空馆藏、无搜索结果、正在扫描、网站书签占位各有对应说明，并显示当前分类的已配置目录；“网站书签”搜索框禁用。
  - “管理目录”对话框可按分类查看在线/离线目录及默认标记、添加或移除目录（移除前确认，只删索引）；移除后自动重扫。
  - 中英文切换实时更新导航、按钮、占位提示、卡片元信息和详情内容，并保留当前分类、搜索词与选中条目。
- 真实桌面验收（使用隔离的 `.local/verify-home` 合成馆藏，16 个顶层条目）：
  - 初始启动扫描后显示 3 列卡片与首项详情；搜索 `Neon` 立即只保留 1 张卡片并自动更新详情；切到“番剧”显示 3 项；卡片选择与类别切换更新详情正常。
  - 打开“管理目录”显示当前分类的在线默认目录；界面排版正常。
  - 临时移走合成的“番剧”目录以模拟断开的媒体盘：点击“扫描媒体库”后显示“已索引 13 个条目 · 1 个目录离线”，3 个番剧条目仍保留并全部显示“离线”，详情徽标同步为“离线”。
  - 恢复目录再次扫描：显示“已索引 16 个条目”，3 个番剧条目恢复“可用”。
- 自动化验证：**40 项测试全部通过**（覆盖卷标识、目录迁移/挂载变化、顶层扫描、搜索转义、离线保留、缺失/恢复、目录增删不删文件、界面搜索/分类/详情/双语、目录对话框），Ruff 检查与格式检查通过。
- 范围说明：真实封面/元数据与封面缓存尚未接入（当前为分类占位图）；正式内嵌播放与计时（阶段 4）、游戏启动与计时（阶段 5）、标签、移动与安装程序仍未开始。网站书签目前只有占位页。

## 阶段 4 已交付

- **数据库 schema v3**：新增 `playback_sessions`（自增 ID、顶层条目外键、开始/结束 UTC 时间戳、持续秒数且非负约束），并建立条目/时间索引；删除条目时级联清理对应会话。统计从会话聚合：最近播放 = 最近一次会话的开始时间，累计时长 = 全部已结束会话之和，会话数随记录增加。
- `media_library.playback.history`：
  - `PlaybackHistory` 提供写入会话、单条目统计和批量统计；每次操作后关闭连接。
  - `PlaybackSessionTracker` 使用单调时钟测量本次会话，可注入时钟与 UTC 时钟用于自动测试；`start()` 会先结算未结束的旧会话，`finish()` 写入数据库并返回秒数；`reset()` 可丢弃未入账的测量。
- `media_library.media_files`：
  - 按分类限定可播放/可查看的扩展名（视频/番剧共用视频格式，音声用音频格式，图片用 Pillow 可解码格式）。
  - 对顶层文件夹递归发现其内部媒体文件，用自然排序（第 1、2、10 集顺序正确），忽略点文件/目录及 `__MACOSX`；顶层文件条目则直接作为一个文件。统一返回 `relative_path` 与磁盘路径，不向数据库新增子条目。
  - 提供“播放 / 查看图片 / 无操作”和按钮是否可用的判断（离线、缺失、不支持的顶层文件不可用）。
- 扫描器更新：
  - 辅助字幕/歌词文件（`.srt`、`.ass`、`.ssa`、`.sub`、`.idx`、`.vtt`、`.sup`、`.lrc`）不再计入顶层馆藏，避免 `视频.zh.srt` 变成一张卡片。
  - 重扫时会先从索引中删除已归为辅助文件的旧条目，升级自阶段 3 的数据库不会留下“文件缺失”的字幕卡片。
- 主窗口：
  - 视频/番剧/音声条目显示“播放”，图片显示“查看图片”，游戏与书签不显示操作；离线/缺失或不支持的顶层文件按钮禁用；双击卡片同样打开。
  - 详情新增“播放记录”字段（仅音声/番剧/视频显示），显示“最近播放：… / 累计时长：…”。未播放时显示“尚未播放 / 00:00”。
  - 播放器返回后自动刷新条目与累计数据；最小窗口高度从 760 调到 800，实测 1120×800 逻辑尺寸下详情完整可读。
  - 修复了仅改变选中项（例如 Windows 辅助功能 `SelectionItem.Select` 或程序化选择）时详情不跟随的问题：除 `currentChanged` 外也监听 `selectionChanged`，并用 `QTimer.singleShot(0, …)` 把“当前索引同步”延后到事件循环，避免在辅助功能/COM 调用中途重入界面更新。
- `media_library.ui.player_dialog.PlayerDialog`（内嵌播放器，模态）：
  - 复用 `MpvEngine` 嵌入 Qt 原生视频面；新实例额外设置 `sub_auto=fuzzy` 以自动加载同名外挂字幕；启动后自动播放首个文件。
  - 控件：播放/暂停、上一个、下一个、后退/前进 10 秒、重新播放、进度条、时间标签与状态徽标（就绪/加载中/播放中/已暂停/已结束/播放失败）。
  - 右侧“媒体文件”列表显示相对路径（用于文件夹条目的分集/分轨切换）；“播放记录”面板显示本次会话、累计时长、最近播放。
  - 会话生命周期：文件成功载入后开始；到片尾（检测 `ended`）立即结算且不会重复结算；切换文件时先结算上一段；关闭按钮、Esc、窗口关闭与程序退出前均会结算当前段。加载失败不开始会话；关闭播放器时日志与 libmpv 同步销毁。
  - 会话时长按实际经过时间计算并包含暂停时间（界面提示与 README 已写明）；跨会话恢复播放位置不在本阶段范围。
- `media_library.ui.image_viewer.ImageViewerDialog`：
  - Pillow 解码 PNG/JPG/JPEG/WebP/BMP/GIF/TIF/TIFF，经过 `ImageOps.exif_transpose`，转为 RGBA → QImage → QPixmap；自适应当前画布大小并保持宽高比，缩放重绘。
  - 支持多图文件夹的上一张/下一张与左右方向键、文件名（过长中间省略）和 `当前 / 总数` 计数；损坏图片显示错误提示但可继续浏览其它图片；没有播放计时、没有历史记录写入。
- 共享格式化工具 `ui.formatting`：`format_clock`（未知为 `--:--`）、`format_size`、`format_local_time`；阶段 2 的 `lab` 继续复用 `format_clock`。新增依赖 `Pillow==12.3.0`；中英文翻译表补齐阶段 4 的 60 余个键和阶段徽标。
- 自动化验证：**56 项测试全部通过**。新增覆盖：会话写入/聚合/外键级联/非法时长、可注入时钟的会话计时（含未结束切段、重放、重置）、媒体文件自然排序/隐藏与不支持格式过滤/离线、播放器界面（以假引擎验证开始/暂停/跳转/切集/到片尾单次结算/重播新会话/加载失败不记录）、图片查看器（缩放载入、三图浏览、损坏图片、图片不写会话）、主窗口详情操作与累计数据展示、仅选中变化同步、空文件夹提示、字幕/歌词过滤与旧条目清理。
- 真实桌面验收（隔离的 `.local\verify-home`，12 个顶层条目；有效合成视频/音声/图片，未触及示例下载目录）：
  - `City Timelapse`（顶层 MP4，同名 `.zh.srt`）：从详情点“播放”打开 1340×860 播放器，libmpv 内嵌渲染合成视频，自动选中外挂 `subrip` 字幕并显示两段中英文字幕；状态为“播放中”，时间/进度推进。
  - 到 8 秒片尾：状态变“已结束”，时间 `00:08 / 00:08`、进度满格；右侧累计时长与最近播放立即更新，库日志写入一条约 8.74 秒会话；关闭后主窗口详情显示“最近播放：2026-12-14 23:41 / 累计时长：00:08”。
  - 番剧 `Aurora Chronicles`（文件夹，含 `episode 1.mp4`、`episode 2.mp4` 及各自同名 SRT）：播放器显示“番剧 · 2 个文件”，可自动匹配第一集外挂字幕；点“下一个”切到第二集后列表选中与时间正确重置，第一段约 5.53 秒已先入账；关闭后该条目累计 7.98 秒／2 个会话。
  - 音声 `Starlight Voice.mp3`：内嵌播放在 6 秒片尾自动结算约 5.99 秒；重播后点暂停，约 1.1 秒内时间保持 `00:01 / 00:06`，恢复/关闭后新会话入账；累计时长显示为 10.04 秒。
  - 图片 `Summer Sky.png`（1600×1000 合成风景）与 `Concept Art Collection`（3 张 PNG/JPG/WebP）：图片查看器正常等比显示、显示 `1 / 1` 与 `1 / 3`，下一张后为 `2 / 3`；数据库确认图片条目会话数为 0。
  - 验证过程中发现并修复：顶层 `.srt` 被当作馆藏卡片（辅助文件过滤 + 旧条目清理）；仅改变选中项时详情不更新，且早期在 `selectionChanged` 槽内同步修改当前索引时，通过 Windows 辅助功能调用曾触发一次 Qt6Gui 访问冲突（`0xc0000005`）。改为延后同步后，在普通（不启用 faulthandler）启动下重新完成“选择图片 → 查看 → 关闭 → 退出”，应用日志显示退出码 0，系统事件日志没有新增崩溃事件。另以真实平台连续 15 轮（30 次）打开/切换/关闭图片查看器进行压力验证，退出码 0。
- 范围说明：真实封面/元数据框架（阶段 6）、游戏启动与计时（阶段 5）、标签、待整理移动、网站书签和安装程序仍未开始。

## 阶段 5 已交付

- **数据库 schema v4**：新增 `game_targets`（条目主键、主程序相对路径、更新时间；外键级联删除）和 `game_sessions`（自增 ID、条目外键、开始/结束时间、非负会话秒数、所用主程序相对路径、主程序退出码）；会话按 `(item_id, started_at)` 建索引，删除条目时一并清理。
- `media_library.games.GameService`：
  - `target_for_item(item)`：顶层 `.exe` 条目直接以该文件为目标；游戏文件夹读取 `game_targets` 并校验路径仍位于条目目录内、为存在的 `.exe`；离线/缺失/无效目标返回 `None`。
  - `set_target(item, path)`：只允许为可用的游戏文件夹选择**条目目录内真实存在的 `.exe`**；拒绝目录外路径、非 `.exe`、不存在文件、离线/缺失条目，以 POSIX 相对路径保存并支持覆盖更改；`clear_target` 可清空。
  - `record_session(...)`、`stats(item_id)`、`recent_sessions(item_id, limit=…)`：分别保存已完成会话（合法非负时长）、聚合最近启动时间/累计时长/会话数、按开始时间倒序读取历史；非法时长抛出 `ValueError`、不存在条目由外键拒绝。
- Windows 进程树启动器（`games.py`，ctypes 调用 kernel32）：
  - `CreateProcessW` 以 `CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP` 及默认 `CREATE_NO_WINDOW` 启动 `.exe`，随后 `AssignProcessToJobObject` 加入新 Job Object，再 `ResumeThread`；避免主程序在加入 Job 前抢先派生子进程。工作目录固定为可执行文件所在目录；默认无额外控制台窗口；支持测试用附加参数。
  - `GameProcessSession.active_process_count()` 使用 `QueryInformationJobObject(JobObjectBasicAccountingInformation)` 读取活跃进程数；`exit_code()` 用 `GetExitCodeProcess`；`close_tracking()` 只释放进程/Job 句柄。Job 不设置 `KILL_ON_JOB_CLOSE`，停止跟踪或退出程序不会杀掉游戏。
  - 启动失败（不是有效 `.exe`、工作目录不存在、系统调用失败、Job 分配/恢复线程失败等）抛出 `GameLaunchError`，并清理已创建的句柄/挂起的进程。
- 主窗口与历史窗口：
  - 游戏条目详情增加“主程序”字段与“选择…/更改…”小按钮、“游玩记录”字段与“查看历史”小按钮；主按钮为“启动游戏”；顶层 `.exe` 主程序显示自身文件名且不出现选择按钮；非候选文件不显示启动/主程序入口；双击卡片与点击按钮走同一分发逻辑。
  - 游戏文件夹没有目标时点“启动游戏”会自动打开文件选择框，选择成功后落库并继续启动；文件选择器起始目录为游戏条目目录，过滤器为 `*.exe`；无目标/无效选择/启动异常各有提示且不写入会话。
  - 详情页包进 `QScrollArea`，窗口最小尺寸 1120×800 时也能完整查看新增字段；将主程序和游玩记录的小按钮放在对应值右侧，使默认尺寸下游戏详情无需滚动即可完整展示。
  - 新全局状态标签（信息行）显示“游戏运行中：标题 · 已运行时间”；多个游戏同时运行时显示数量与最长运行时间。顶部主按钮在运行时禁用并显示“游戏运行中”，详情实时显示“正在运行：mm:ss / 最近启动 / 累计时长（含当前会话）”；每 0.5 秒通过 `QTimer + _poll_games()` 轮询进程树。
  - 整个 Job 活跃进程数归零后调用 `_finish_game_session`：使用单调时钟计算时长、写入 `game_sessions`、读取退出码、关闭跟踪句柄并刷新界面；记录失败只记日志，不遗留监听状态；无活跃进程时停止定时器。
  - `GameHistoryDialog`（使用 `PLAYER_STYLE`）显示标题、`共 N 次已完成会话 · 累计 …` 摘要、按最新优先的开始→结束→时长列表、主程序相对路径 tooltip；无记录时显示空态。“查看历史”在没有已完成会话时禁用，结束时自动启用。
  - `closeEvent` 在仍有游戏运行时用 `QMessageBox.question` 询问（默认 No）：No 保持窗口与计时；Yes 结算当前会话到退出时刻并关闭程序，但游戏进程继续运行且不再被跟踪。无活跃游戏时正常退出。非正常退出未结算的会话不写入数据库。
  - 新增中英文翻译键（主程序、启动、运行中、游玩记录、选择/更改、关闭确认、启动历史等）并把阶段徽标/侧栏进度切到第 5 阶段。
- 自动化验证：**67 项测试全部通过**，Ruff 检查与格式检查通过。新增覆盖：主程序相对路径选择/更改拒绝目录外/非 `.exe`/离线条目、顶层 `.exe` 自动识别、会话统计/历史排序/时长校验/外键级联、**真实 Windows Job Object 跟踪 Python 主进程退出后仍存活的子进程**（0.35 秒父进程退出、1.4 秒子进程，Job 活跃数保持到子进程退出、最终退出码 0）、`GameHistoryDialog` 多会话与空态、主窗口游戏字段/双语/文件选择器/无目标自动选择后启动/列表与详情联动/启动失败提示、假进程驱动启动→运行中→进程树结束入账→历史按钮可用、关闭确认 No 保持与 Yes 结算。
- 真实桌面验收（`.local\verify-home` 中的合成 C# 小游戏 `Launch Test Game`：父进程运行约 1.2 秒后退出，子进程继续运行约 3.5 秒并写时间日志；未触及示例下载目录）：
  - 真实文件选择器：对 `星海远征 Stellar Voyage` 点“选择…”，对话框在游戏目录内打开并过滤 `.exe`，选中 `Game.exe` 后详情由“尚未选择/选择…”变为 `Game.exe/更改…`。
  - 第一次启动：点击“启动游戏”后约 0.9 秒显示“游戏运行中：Launch Test Game · 00:00”标签，按钮禁用为“游戏运行中”，游玩记录显示“正在运行：00:00 / 最近启动 12:27 / 累计 00:00”。父进程在 12:27:49.893 退出后子进程继续到 12:27:52.234，会话直到子进程退出后才在 12:27:52.621 以 3.990 秒结算（主程序退出码 0）；界面显示“最近启动 12:27 / 累计 00:03”，历史窗口列出“开始 12:27 → 结束 12:27 · 时长 00:03”。
  - 第二次启动：启动后立即尝试关闭主窗口，确认框显示“仍有 1 个游戏正在计时。退出程序会停止本次计时，但不会结束游戏。仍要退出吗？”；点 No 后窗口保持、计时继续，子进程退出后自动结算（3.995 秒、退出码 0），累计显示 00:07。
  - 第三次启动：运行中关闭窗口并点 Yes，程序先写入当前会话 2.344 秒后再以退出码 0 关闭；辅助进程日志显示子进程在程序退出约 1.3 秒后才自行退出，确认退出未被 Job 杀掉游戏；数据库共 3 条记录累计 10.329 秒。
  - 重启程序：`Launch Test Game` 详情直接显示“最近启动：2026-12-15 12:28 / 累计时长：00:10”，历史窗口摘要“共 3 次已完成会话 · 累计 00:10”并正确按最新优先列出三条记录。
  - 应用日志记录三次 Game launched、三次 Recorded game session（时长 3.990/3.995/2.344 秒，退出码均为 0）和正常退出；启动重复测试后没有遗留游戏进程。
- 范围说明：`.exe` 之外的主程序、启动参数、环境变量、自动猜测主程序、结束游戏按钮、异常退出后的会话恢复均不在本阶段；真实封面/元数据框架（阶段 6）、标签、待整理移动、网站书签和安装程序仍未开始。

## 阶段 6 已交付

- **数据库 schema v5**：新增 `item_metadata_fields`（条目、字段、来源 `manual`/`provider`、值、provider_id、更新时间，主键 `(item_id, field, origin)`）和 `item_metadata_links`（条目主键、provider、provider_item_id、source_url、置信度 0–100、匹配原因、绑定/更新时间）；都以外键关联条目并级联删除。
- `media_library.metadata.models`：`METADATA_FIELDS`（title、original_title、creator、release_date、description）、字段长度上限、`MetadataQuery`、`MetadataCandidate`（验证 provider/id、整数置信度 0–100、http(s) 来源链接）、`MetadataLink`、`EffectiveMetadata`、`MetadataError`/`MetadataValidationError`。
- `MetadataService`：
  - `set_manual_fields(item_id, values)`：传入非空值 → 写/更新 `origin='manual'` 行；空值/None → 删除该字段手动覆盖；未传入的字段保持不动；校验未知字段和长度。只触碰 manual 行。
  - `apply_candidate(item_id, candidate)`：校验候选字段后，删除该条目的全部旧 provider 行并写入新候选非空字段，再插入/更新链接（provider、编号、链接、置信度、原因、时间）。manual 行从不删除或覆盖；返回应用字段与被手动字段覆盖的字段列表。
  - `clear_binding(item_id)` 只删除 provider 行与链接；`clear_manual_fields` 删除手动行；`effective(item_id)` / `effective_many` 以 manual 覆盖 provider，并附带每个字段的来源与当前链接。
  - `manual_fields(item_id)` 只取手动行；`effective()` 对不存在/无记录条目返回空元数据。
- **有效标题与搜索**：`LibraryItem` 增加可选 `display_title` 与 `effective_title` 属性；`LibraryService.list_items` 通过 `LEFT JOIN item_metadata_fields` 读取 manual 或 provider 标题作为 `display_title`，按有效标题排序，SQL 搜索同时匹配有效标题、扫描标题和文件名。卡片、详情、播放器、图片查看器、游戏历史窗口全部改用有效标题；原始文件名与磁盘路径不变。
- **统一提供方框架**（`media_library.metadata.providers`）：
  - `MetadataProvider` 运行时协议：provider_id、display_name、configured、online_lookup_enabled、identify_only、`find_candidates(query)`。
  - `MetadataProviderRegistry`：注册（重复 id 报 ValueError）、查找、列出全部/已配置提供方、生成状态列表。
  - `default_registry()`：已配置活动的 DLsite + 未配置的占位 `IGDB`、`Steam`、`Bangumi`、`TMDB`（无凭据、无网络代码、返回空候选）。
  - `MetadataMatcher.search(query)`：只调用 configured 的提供方；捕获单个提供方异常并记日志；忽略回报错误 provider id 的候选；按 `(provider_id, provider_item_id)` 去重保留最高置信度，按置信度降序排列。
- **DLsite 边界**（见 [docs/DLSITE_BOUNDARY.md](DLSITE_BOUNDARY.md)）：
  - `DlsiteProvider` 只做本地识别：从条目名称 / 文件名或用户输入中提取 6–8 位 RJ 编号（支持大小写与 DLsite 作品链接），生成带规范化作品链接的候选；用户输入编号/链接置信度 100，条目名称中的编号置信度 95。`online_lookup_enabled=False`、`identify_only=True`，**不执行网络请求**，不携带抓取字段。
  - 本机对 `https://www.dlsite.com/robots.txt` 与 `/maniax/` 的低频未登录请求均 20 秒超时，未能读取 robots/条款；公开二手资料指出无面向普通用户的官方商品 API、R18 楼层有成人向确认。因此本阶段不启用页面抓取，不使用账号、Cookie、验证码/年龄确认绕过或非官方内部接口。
- **元数据对话框**（`ui/metadata_dialog.py`，`METADATA_STYLE`）：
  - 从详情状态徽标右侧的“元数据…”按钮打开；标题在保存手动标题后即时更新。左栏手动字段（4 个单行输入 + 简介多行输入，占位提示显示来源继承值或文件名）；右栏候选与来源绑定。
  - 打开时自动按条目名称识别 RJ 编号；也可输入编号/DLsite 链接后点“查找候选”。候选列表显示来源、编号、置信度、匹配原因与字段预览；空态、id-only 边界提示、来源状态列表（DLsite 仅识别；其他未配置）均显示。
  - 绑定按钮只有选中候选才可用；绑定后“当前绑定”显示来源、编号、置信度、链接、本地绑定时间，解除绑定按钮可用。“解除绑定”需确认，只删来源行与链接。
  - 手动保存与候选绑定分开：手动字段不会因为候选绑定/解绑而丢失；清空输入再保存可取消手动覆盖；长度为 301/100/6001 等超限时显示警告且不改数据；关闭对话框后未保存的输入丢弃。详情“元数据”摘要只显示原文标题、作者 / 社团、发售日期、简介（超过 110 字截断）和来源行；有效标题已由主标题统一显示。
- 中英文翻译新增元数据字段、说明、候选、置信度、绑定/解绑、来源状态等约 50 个键；阶段徽标/侧栏切到第 6 阶段。
- 自动化验证：**79 项测试全部通过**（阶段 6 新增 12 项），Ruff 检查与格式检查通过。新增覆盖：手动字段写入/清空/省略/长度与未知字段校验、provider 候选应用与二次替换、manual 保留、非法候选不改状态、解绑、级联删除、`effective_many`；RJ 提取边界（6/8 位、大小写、链接、超长/前后缀拒识）、DLsite 仅识别与 95/100 置信度、提供方注册/排序/去重/错误隔离/占位未配置；有效标题显示与搜索；元数据对话框手动保存、标题即时更新、候选自动识别、URL 查找 100、绑定/解绑、重新打开保留、假提供方来源字段应用与手动标题不被覆盖、长度警告、主窗口按钮打开对话框与双语。
- 真实桌面验收（隔离 `.local\verify-home`，14 个顶层条目；新增合成音声文件 `RJ01234567 夜の合成サンプル.mp3`）：
  - 在“音声”中选择该条目，详情标题为文件名、状态徽标旁出现“元数据…”；点击后打开约 1120×800 的元数据对话框，标题为“RJ01234567 夜の合成サンプル · 元数据”。右栏自动出现候选“DLsite · RJ01234567 · 置信度 95%”（原因“识别自条目名称中的 RJ 编号”，并注明仅建立编号/链接绑定、不联网读取商品信息）；来源状态列出 DLsite 仅识别、IGDB/Steam/Bangumi/TMDB 未配置。
  - 手动填入标题“夜之合成 · 手动标题”、作者/社团“合成社团”、简介“这是一段通过元数据对话框录入的合成简介。”并点“保存手动元数据”：窗口标题/标题标签即时更新，状态显示“手动元数据已保存。”。
  - 选中候选点“绑定所选候选”：状态显示“已绑定 DLsite · RJ01234567。来源字段已应用，手动字段保持不变。”当前绑定显示置信度 95%、规范化链接与本地绑定时间；随后在查找框粘贴 `https://www.dlsite.com/maniax/work/=/product_id/rj01234567.html` 并查找，候选变为“置信度 100% · 识别自输入的编号或链接”，再次绑定后当前绑定变为 100%，手动字段仍保留。
  - 关闭对话框：主窗口该条目卡片标题与详情标题都变为“夜之合成 · 手动标题”，详情“元数据”摘要显示作者“合成社团”、简介截断文本与“来源：DLsite · RJ01234567 · 置信度 100%”；搜索框输入“手动标题”显示“找到 1 个条目”并只剩该条目。详情区的滚动条在新增字段后正常出现。
  - 应用退出后通过自动化测试和日志确认保存/绑定数据库记录；实际没有发出任何 DLsite 网络请求，也没有修改媒体文件。
- 范围说明：真实封面下载/缓存仍未实现（分类占位图保留）；未启用 DLsite 在线字段读取；标签管理（阶段 8）、待整理移动（阶段 7）、网站书签、安装程序仍属后续阶段；未申请任何第三方 API 账号。

## 阶段 7 已交付

- **数据库 schema v6**：新增 `move_history`（来源 / 目标完整路径、原名称、最终名称、目标分类、方式 `rename`/`copy_verify_delete`、是否重名保留两者、状态 `completed`/`partial`/`failed`、文件数、移动字节数、错误信息、开始 / 结束 UTC 时间）及结束时间索引；保留后不删除，作为整理审计记录。
- `AppPaths.inbox_dir` 指向运行根目录的 `待整理`；`bootstrap` 每次启动确保它存在，但不把它登记为馆藏分类或 `library_roots` 行。
- `media_library.inbox`：
  - `InboxEntry` / `InboxService.entries(query)` 动态读取待整理顶层条目，跳过隐藏 / 系统元数据 / 字幕歌词 / 符号链接 / junction；搜索只按标题 / 文件名，不写入 `library_items`。
  - `to_library_item()` 把条目包装成负数临时 id、`category='inbox'` 的 `LibraryItem` 供现有卡片 / 详情复用；`availability` 仍为 `available`，界面用“待整理”徽标而不是离线 / 缺失状态。
  - `suggest_categories(entry)` 纯本地分类建议：单文件按扩展名（`.exe` 游戏 95%，视频 80%/番剧 55% 或番剧 85%/视频 55%，音频 90%，图片 90%）；文件夹递归查看最多 2000 个文件，发现 `.exe` 即只建议游戏 90%（避免将游戏内部音视频资源误判为音声 / 视频），否则按视频家族（集数 / 番剧样式优先番剧 85%、视频 55%；否则视频 80%、番剧 55%）、音频 90%、图片 90% 给出带原因的候选；空 / 不识别返回空列表。
- `media_library.moving`：
  - `MovePlan` / `MoveResult` / `MoveRecord` / `MoveError`；`MoveService.plan_move()` 校验来源是待整理顶层、目标为存在的在线目录、分类合法、目标不是来源自身 / 其内部，并预先生成不冲突目标名。
  - 重名：目标存在时**绝不覆盖**，计划阶段生成 `stem (2).ext`（文件保留后缀）或 `name (2)`（文件夹）；界面黄色警告显示保留两者的新路径。执行前再次检查目标是否已被创建，若已存在则拒绝并保留来源。
  - 同盘：`os.rename(source, destination)` 成功后记录 `method='rename'`；跨盘：捕获 `EXDEV` / Windows `winerror 17`，进入复制校验流程：
    - 递归生成源清单（目录、普通文件大小与 SHA-256、符号链接目标；识别不支持的特殊文件并失败）；
    - 复制到目标目录内 `.名称.media-library-tmp-<随机>` 临时条目（`copytree(symlinks=True, copy_function=copy2)` 或 `copy2`）；
    - 重新生成副本清单，与源清单、文件数、总字节完全一致才把临时条目改名为最终目标；
    - 验证成功后才删除来源。复制 / 校验失败清理临时副本，来源保留、目标最终名不出现；目标落成后删除来源失败返回 `partial`，记录来源仍保留；成功返回 `completed`。
    - 任何移动尝试在物理失败时也写入 `failed` 记录（文件数 / 字节数为 0，并带错误摘要）；数据库记录失败只记日志，不撤销已完成的移动。`recent_history(limit)` 按结束时间倒序读取。
- 主窗口：
  - `NAV_ENTRIES` 变为 8 项：新增“06 待整理”，原网站书签变为 07；待整理使用独立卡片渐变 / “待整理”封面占位、结果计数、搜索、空状态（显示待整理目录路径）与无条目提示。
  - 待整理详情隐藏元数据、播放 / 游玩 / 计时、索引时间等馆藏字段，显示待整理徽标、分类、类型 / 大小、位置与媒体库目录；主按钮改为“整理到媒体库…”，双击同样打开。
  - 工具栏只在待整理分类显示“整理记录”按钮；`MoveHistoryDialog`（`PLAYER_STYLE`）显示记录数 / 空态与每条记录的标题、时间、方式、状态、文件数 / 大小、来源与目标路径、重名与错误信息。
  - `MoveDialog`（`METADATA_STYLE` + `moveWarning`）：来源信息、本地建议（带置信度 / 原因）、分类下拉框（默认最高建议，可改 / 可空）、在线目标根下拉框（默认根优先，可切换额外根 / 跨盘根）、目标路径、重名警告、说明、状态、确认 / 取消；执行时显示 `正在移动…` 与等待光标（同步执行），完成后按钮变“完成”，显示移动结果（含 partial 警告），禁止再改分类 / 目标。无在线目录、无建议需手选、规划失败会禁用按钮 / 给出提示。
  - 主窗口在对话框 `moved` 后刷新待整理列表并后台重扫全部馆藏，使移动后的条目进入目标分类索引；测试 / 日志确认。
  - 修正验收中发现的待整理卡片问题：初始把待整理临时条目的 `availability` 设为 `staged` 时，卡片 delegate 走“非可用”遮罩并显示原始 `staged` 文字；改为可用状态 + 详情徽标使用“待整理”文案后卡片显示干净（卡片仅靠“待整理”封面与元信息体现）。
- 新增中英文 `inbox.*` / `library.status.staged` / 空状态 / 按钮 / 提示等 60 余个翻译键；阶段徽标 / 侧栏切到第 7 阶段。
- 自动化验证：**92 项测试全部通过**（阶段 7 新增 13 项），Ruff 检查与格式检查通过。新增覆盖：待整理顶层过滤 / 搜索 / 临时 LibraryItem、单文件 / 文件夹分类建议（含 `.exe` 优先、番剧命名、空 / 未知）、同盘文件重命名 + 历史、文件夹 / 文件重名保留两者且旧目标内容不变、模拟跨盘复制校验后删除来源（清单、临时名、额外根、字节数）、校验失败不改来源、清理临时副本并记 `failed`、目标竞态不覆盖、移动界面（建议 / 重名预览 / 执行 / 状态 / 完成 / 英文切换）、主窗口按钮移动后刷新待整理并重扫目标、整理记录对话框多条 / 空态 / 工具栏按钮、待整理空态与详情字段 / 搜索。
- 真实桌面验收（隔离 `.local\verify-home`，使用合成待整理文件；额外在 C: 临时目录注册视频根，未触碰真实媒体）：
  - 待整理视图显示 4 个合成条目（`Conflict Voice.mp3`、`Cross Volume Clip.mp4`、`Game Draft` 文件夹、`S01E01 合成番剧.mp4`），卡片 / 搜索结果和详情正常，主按钮为“整理到媒体库…”，工具栏出现“整理记录”。
  - `Conflict Voice.mp3`：对话框建议“音声 90% · 包含音频文件”，目标 D: 音声目录已存在 31 字节原文件；警告“保留两者并使用新名称”：`Conflict Voice (2).mp3`。确认后对话框显示“已移动：Conflict Voice (2).mp3 → 音声”，点击完成后待整理剩 3 项、扫描条目 15 → 16；核对旧 `Conflict Voice.mp3` 仍为 31 字节原文，新 `Conflict Voice (2).mp3` 为 96,868 字节有效音频，历史记录 `rename / completed / conflict=True`。
  - `Game Draft` 文件夹：建议“游戏 90% · 包含可执行程序”；移动到 D: 游戏，保留 2 个文件（5,144 字节），无冲突；`S01E01 合成番剧.mp4`：建议首行“番剧 85% · 包含视频文件, 名称含集数或番剧样式”，第二候选视频 55%；移动到 D: 番剧。
  - `Cross Volume Clip.mp4`：在目标下拉框通过键盘选择额外 C: 根 `C:\Users\Public\AppData\Local\Temp\media-library-verify-cross-volume`，确认后程序实际跨盘移动 1,536,655 字节；历史记录方式为 `copy_verify_delete`、已完成；源待整理项消失，C: 目标 SHA-256 与源合成 MP4 一致，目标目录无 `.media-library-tmp-*` 残留。
  - 待整理清空后显示空态与待整理路径；扫描后总馆藏 19 项，`Game Draft` 进入游戏、`S01E01 合成番剧` 进入番剧、`Cross Volume Clip` 进入视频（额外 C: 根）、`Conflict Voice (2)` 进入音声，原 `Conflict Voice` 仍在。打开“整理记录”显示 4 条，依次为跨盘 / 番剧 / 游戏 / 重名音声，分别显示 `同盘重命名` / `跨盘复制校验后删除来源`、时间、文件数与大小、来源 / 目标路径、重名保留两者说明；应用正常退出。
  - 额外确认：文件 / 目录冲突均未覆盖原目标；跨盘成功通过完整清单校验；`Game Draft` 内两层文件仍在；数据库迁移到 schema v6，日志无错误。
- 范围说明：没有批量整理、自动整理 / 计划任务、取消正在进行的移动、进度条、撤销 / 回收站 / 去重、文件重命名编辑器或在线元数据驱动分类；分类建议纯本地。标签管理（阶段 8）、网站书签、安装程序仍未开始。

## 阶段 8 已交付

- 标签种类依照 DLsite 官方“ジャンル一覧”的 7 个分组（2026-12-15 核对；来源、日期、非官方直接核对的边界及更新流程见 [DLSITE_TAGS.md](DLSITE_TAGS.md)）：`こだわり/アピール`、`シチュエーション/系統`、`プレイ/えっち傾向`、`アイテム/道具`、`キャラクター/衣装`、`外見/身体的特徴`、`R-18G/マニア`，对应 `highlights / situations / play / items / characters / appearance / mania`，界面显示中文 / 英文类型名并同时显示日文原分组名。没有预装官方标签库或联网同步。
- **数据库 schema v7（tags_and_filters）**：新增 `tags`（唯一 `name_key`、7 类 `kind` CHECK、`#RRGGBB` 颜色、时间）与 `item_tags`（`(item_id, tag_id, origin)` 主键，`origin='manual'|'metadata'`，两个外键级联、标签 / 条目索引）。`AppContext.tags` 新增 `TagService`。
- `TagService`：
  - 标签 CRUD、名称清理与 40 字符上限、忽略大小写唯一；`kind` 仅允许 7 个 DLsite 类型，`color` 仅允许 `#RRGGBB`；错误通过 `TagError.code` 转为中英文界面提示。
  - 列表按 DLsite 类型顺序 + 名称排序，并统计 `manual_count` / `metadata_count` / `total_count`。
  - **来源分离**：`tags_for_item` 返回每个标签的 `origins`；`set_manual_tags` 仅替换手动行；`set_metadata_tags`（预留给未来提供方 / 抓取）仅替换元数据行；`add_tags_to_items` / `remove_tags_from_items` 可指定来源（默认手动）。重新匹配元数据不会清掉手动标签，手动编辑不会清掉元数据标签。
  - `merge_tags` 将源标签的条目关联逐条 `INSERT OR IGNORE` 到目标，按来源保留并去重；目标名称 / 类型 / 颜色不变，源标签删除；返回转移数量。`delete_tag` 由外键级联只解除标签关联，不删除馆藏条目或媒体。
- `LibraryService.list_items(category, query, *, tag_ids=(), tag_match='any')`：SQL 中使用 `EXISTS`（任一）或 `COUNT(DISTINCT tag_id)`（全部）与分类、有效标题 / 文件名关键词搜索组合；非法匹配模式抛 `LibraryError`；未知标签不会错误地返回全部。
- 界面：
  - `TagManagerDialog`：7 类分组列表（组标题含中文 + 日文原名）、颜色圆点、每标签关联数、标签总数 / 关联总数；新建 / 编辑 / 合并 / 删除按钮随选择启用；空态；“删除标签”确认说明关联与媒体影响不删条目不改文件。
  - `TagEditorDialog`：名称、DLsite 类型（下拉 + 日文分组提示）、8 色调色板、内联校验错误、标签命名 / 颜色说明；创建 / 保存。
  - `MergeTagDialog`：源标签、目标下拉（排除自身）、按源关联数生成的转移说明；确认合并；内联错误。
  - `TagAssignmentDialog`：单条目为“手动标签集合”编辑器（勾选 / 取消并保存）；显示“（元数据）”已勾选但禁用，修改只更新手动来源；批量模式可在“添加标签 / 移除手动标签”之间切换，添加只增量添加不取消旧标签，移除只删手动来源，未选择标签时提示并保持打开。
  - `TagFilterDialog`：按 7 类分组复选，`任一满足 / 全部满足` 单选，清除选择、应用、取消；空态说明。
  - 主窗口：工具栏新增“标签筛选…”“批量标签（N）…”“标签管理…”（待整理视图隐藏；阶段 9 起网站书签也显示标签筛选、新建 / 删除书签与收藏排序控件，标签管理 / 批量标签仅在素材库显示）；活动筛选摘要条（筛选模式 + 标签名 + 更改… / 清除筛选）仅在标签筛选生效时可见；结果为“找到 N 个条目”；标签筛选无结果时显示专用空态。网格改为可 Ctrl / Shift 多选，当前条目详情保持、批量按钮显示所选数量。详情徽标旁新增“标签…”，并新增“标签”字段按类型分组显示手动 / 元数据 / 两者标记。扫描、搜索、分类切换、标签改动后刷新与裁剪已删除的筛选标签。
  - 中英文约 100 个新键；窗口阶段徽标 / 侧栏切到阶段 8；DPIScale 下工具栏按钮完整显示（固定尺寸策略避免挤压省略）。
- 自动化验证：**104 项测试全部通过**（阶段 8 新增 12 项：服务 / 数据 5 项、界面 7 项），Ruff 检查与格式检查通过。新增覆盖：七类断言与名称 / 类型 / 颜色 / 重名 / 长度校验；手动与元数据来源隔离、重刮削保留手动、合并去重计数、删除只解除关联且外键生效；`list_items` 的 any / all 与分类 / 搜索组合、元数据来源参与筛选、清除元数据不影响手动；标签管理新建 / 编辑 / 合并 / 删除全流程（含按钮状态、分组标题、选中保留）；单条目标签保存与元数据只读、重刮削保护；主窗口详情标签摘要、多选批量添加、单条目按钮；筛选 any / all + 分类 + 搜索 + 清除 + 空态 + 视图隐藏；编辑校验与英文界面；空标签状态；批量移除模式仅移除手动关联并保留元数据关联。
- 真实桌面验收（隔离 `.local\verify-home`，合成馆藏 19 条目，原无标签）：
  - 通过“标签管理…”实际新建 8 个标签，覆盖全部 7 类与 8 种颜色：ASMR（特色 / 青绿）、癒し（特色 / 琥珀）、耳かき（情境 / 天蓝）、ささやき（玩法 / 紫罗兰）、おもちゃ（道具 / 珊瑚）、メイド（角色 / 玫瑰）、白髪（外貌 / 薄荷）、猟奇（R-18G / 灰蓝）；界面显示各组中文 + 日文原名，滚动、计数、按钮状态正常。
  - 给合成音声“夜之合成 · 手动标题”加 ASMR / 癒し / 耳かき；给 Midnight Radio 加 ASMR；给合成视频 Holiday 2026 加 癒し / ささやき；通过 UIA 多选 Midnight Radio + Starlight Voice 后点“批量标签（2）…”，批量添加白髪，两条目均成功且详情显示“特色 / 卖点: ASMR / 外貌 / 身体特征: 白髪”。
  - 通过标签筛选选择 ASMR + 耳かき：任一满足为 2 个条目（Midnight Radio、夜之合成 · 手动标题），筛选摘要和“标签筛选（2）”计数正确；在“更改…”中切到全部满足后仅 1 个（夜之合成 · 手动标题）；清除筛选回到 6 个音声。筛选对话包含全部 7 类型与 8 个标签。
  - 通过标签管理将“癒し”（2 个条目）合并到 ASMR，结果 ASMR 为 3 个条目，状态明确“转移 1 个手动关联、0 个元数据关联”（重复的部分自动去重）；删除未使用的“猟奇”，确认框列出关联 0、说明不动媒体；关闭后主界面标签与筛选按钮刷新。
  - 额外在关闭应用后用 `TagService.set_metadata_tags()` 给 Holiday 2026 写入一个元数据标签“おもちゃ”，重开后标签对话框该复选框显示“おもちゃ（元数据）”、已勾选且禁用；详情显示“道具 / 物品: おもちゃ（元数据）”，手动标签 ASMR / ささやき保留。
  - 应用正常退出；核实 `.local\verify-home` 标签共 6 个（合并 / 删除后）、ASMR 3 条目、白髪 2 条目、おもちゃ 1 条元数据、Media 文件未改动。
- 范围说明：无官方标签库预置 / 在线同步 / 自动标签建议；无导入导出；批量移除只作用于手动来源；标签筛选尚未与收藏、可选排序组合（阶段 9）；“网站书签”仍为空占位；没有开始安装程序。

## 阶段 9 已交付

- **数据库 schema v8（bookmarks_and_favorites）**：`library_items` 增加 `favorite` 列；新增 `bookmarks`（网址、标题、简介、本地图标文件名、收藏、创建 / 更新时间）与 `bookmark_tags`（书签 / 标签关联、双外键级联）。书签不建立媒体文件夹，不写 `library_items`、`library_roots`。
- `BookmarkService`（`AppContext.bookmarks`）：
  - 网址强制 http/https，缺失协议时补 `https://` 后再校验；拒绝空值、空白 / 控制字符、超长、危险协议（javascript / file / data / ftp 等）和无主机名。标题可空（回退域名）、最长 200 字符；简介最长 4000 字符。
  - 创建 / 读取 / 更新 / 删除、收藏切换、搜索（标题 / 网址 / 简介，`LIKE` 转义）、标签 any/all、收藏过滤，排序 `default/recent`（创建时间倒序）、`title`、`modified`（更新时间倒序）、`favorite_first`。
  - 不下载或归档网页；无网络请求、无 favicon 抓取。仅当用户在书签对话框选择本地图片时，Pillow 校验、转 RGBA PNG、缩到 ≤96×96，并复制到 `data\bookmark_icons\<uuid>.png`；源限制 4 MB。换 / 移除 / 删除书签时清理旧图标副本；文件名仅允许数据目录内 basename。取消对话框不会写书签（已导入但未引用的图标副本暂无 GC）。
- `TagService` 与标签界面接入书签：`tags_for_bookmark` / `set_bookmark_tags`、`Tag.bookmark_count`、`usage_count`、`TagMergeResult.moved_bookmark_links`；标签计数 / 合并 / 删除 / 管理器摘要与确认文字都包含书签（“X 个条目 / Y 个书签”），删除标签只解除书签关联，不删除书签。
- **收藏与排序**：`LibraryService.set_favorite`；`list_items(..., favorites_only=True, sort=...)` 支持 `default/title/recent/modified/size/favorite_first`；扫描 upsert 不清除收藏。书签也支持收藏、只看收藏和排序。非法排序 / 标签匹配模式明确报错；待整理不可收藏，标签 / 收藏 / 排序不作用于待整理。
- **主窗口界面与双语**：
  - 第一行工具栏只保留搜索 / 管理目录 / 扫描（加待整理的整理记录）；新增按视图显示的**视图控制栏**。素材库显示标签筛选、批量标签、标签管理、只看收藏、排序；书签显示标签筛选、新建书签、删除书签、只看收藏、排序；待整理隐藏整条控制栏。标签筛选、活动摘要与清除现在也适用于书签视图，状态在视图间共享。
  - 书签使用既有网格 / 详情：卡片优先绘制导入的本地图标，否则显示“网站书签”渐变封面；详情显示图标、书签徽标、收藏按钮、编辑书签、打开网站、保存时间、网址、简介、标签；字段标题在书签下动态显示为“保存时间 / 网址”，素材库仍为“类型与大小 / 位置”。收藏按钮为星标样式；打开网站调用 `QDesktopServices.openUrl`（仅 http/https）。
  - `BookmarkDialog`：网址、标题、简介、图标选择 / 预览 / 移除、按 DLsite 类型分组的标签复选框、内联错误与英文文案；创建 / 编辑时保存书签及标签；“只保存字段、不抓网页”的说明常驻。删除书签确认说明只删除本机书签和关联，不删文件夹 / 媒体 / 数据目录；删除按钮随选择启用。
  - 书签搜索启用，书签空态替换原占位；空态按标签筛选、搜索、收藏筛选、待整理、书签、全馆藏 / 分类情况给出不同说明；结果标签对收藏 / 标签 / 搜索过滤显示“找到 N 个条目”。新增约 80 个中英文键，阶段徽标 / 侧栏切到阶段 9。
- 自动化验证：**114 项测试全部通过**（阶段 9 新增 10 项：后端 4、界面 6），Ruff 检查与格式检查通过。新增覆盖：书签网址 / 字段校验与规范化、CRUD / 搜索 / 标签 any-all / 收藏 / 各排序 / 标签计数与合并去重、本地图标格式 / 缩放 / 清理、素材收藏与排序 / 重扫保留、书签视图详情 / 搜索 / 收藏 / 打开网站调用、书签排序与标签筛选组合、主窗口新建 / 编辑 / 删除书签、书签对话框校验 / 图标选择器 / 英文、素材收藏与排序控件。
- 真实桌面验收（隔离 `.local\verify-home`，只操作合成数据，未打开外部网址、未请求网页）：
  - 数据层用合成 160×160 PNG 导入本地图标并创建“阶段 9 图标合成书签”（ASMR / 白髪标签、已收藏）。进入“网站书签”：卡片显示缩放后的图标，详情显示图标、标题、“书签”徽标、★ 已收藏、编辑书签、打开网站、保存时间、网址、简介与分组标签；控制栏为“标签筛选 / 新建书签 / 删除书签 / 只看收藏 / 排序”。
  - 真实通过“新建书签…”输入 `example.com/stage9-new`、标题“阶段 9 新建书签”、简介并勾选“耳かき”；保存后列表 2 条，详情网址自动补全为 `https://example.com/stage9-new`，标签“情境 / 类型: 耳かき”。点击“☆ 收藏”后变“★ 已收藏”；点击“只看收藏”显示 2 条（新建书签也已收藏）；用真实排序下拉从默认切到“标题”，列表顺序由 新建 → 图标 改为 图标 → 新建。
  - 在书签视图打开标签筛选，选“耳かき”任一满足，只剩新建书签，摘要“标签筛选（任一满足）：耳かき”；通过“编辑书签…”把标题改为“阶段 9 已编辑书签”、更新简介并追加 ASMR，保存后标题、简介与标签摘要更新为“特色 / 卖点: ASMR / 情境 / 类型: 耳かき”，筛选结果仍正确。
  - 清除筛选并关闭只看收藏后点“删除书签”，确认框显示只删除 1 个网站书签、不动文件夹 / 媒体 / 数据目录；确认后剩“阶段 9 图标合成书签”1 条。图标副本位于 `.local\verify-home\data\bookmark_icons\`；应用正常退出，未创建书签文件夹、未抓取或打开网页。
  - 最终重启验证：书签详情的字段标题正确显示为“保存时间 / 网址”，素材库仍显示“类型与大小 / 位置”；书签图标、收藏状态与 ASMR / 白髪标签均保留。
- 范围说明：无浏览器书签导入导出、在线标题 / favicon 抓取、网页归档、书签文件夹层级、批量书签编辑或云同步；没有单独“收藏”侧栏入口（使用控制栏“只看收藏”）；无自动封面 / 在线元数据；阶段 10 打包随后完成，见下节。

## 阶段 10 已交付（v1.0.0）

- 最终版本 **1.0.0**；SQLite 仍为 **schema v8**（本阶段无新迁移）。阶段 1–10 功能全部完成，等待用户整体验收。
- **打包**：`packaging/entry.py` 用 `media_library.app.main`；`packaging/media_library.spec` 用 PyInstaller onedir / windowed，收集 `locales\*.json` 到 `_internal\media_library\locales`、`hiddenimports=['mpv']`。`packaging/build.ps1` 校验 libmpv SHA-256、构建、复制 libmpv + `LICENSE.LGPL` + `build-details.md` + `THIRD_PARTY.md`、写受管标记 `.media-library-install`、生成便携 zip 与 Inno Setup 安装器。`pyproject.toml` 新增 `build = ['pyinstaller==6.22.3']` 可选依赖；`.gitignore` 放行 `!packaging/*.spec`。
- **安装器** `packaging/MediaLibrary.iss`：Inno Setup 7.1.1 编译成功；每用户安装（`PrivilegesRequired=lowest`，默认 `{localappdata}\Programs\MediaLibrary`），固定 AppId，输出 `MediaLibrary-Setup-1.0.0.exe`，中 / 英界面与语言文件。`[Files]` 仅 → `{app}\app`；`data`、`待整理` 与五分类用 `uninsneveruninstall`；[InstallDelete] 改为 `CurStepChanged(ssInstall)` 中仅当 `app\.media-library-install` 标记存在时清理受管 app，目录选择页发现已有无标记 `app\` 时阻止安装；目录写探针与 UNC 拒绝；升级只替换 app\；卸载保留数据。文件版本改为 `{#AppVersion}.0` 动态值。
- **运行时**：`AppPaths.ensure_writable()` 对 `data\`、`logs\`、`covers\` 写读/删除探针；`bootstrap` 使用它；启动 OSError 显示中英双语可写目录提示。`selfcheck.py` / `--self-check` 为无窗口打包与诊断接口：写 `data\self-check.json`（版本、frozen、home、schema ≥ v8、翻译、根数、libmpv 路径 / mpv 版本、标签与书签数、异常回溯），退出码 0/1。
- **自动测试**：**116 项全部通过**，Ruff 检查与格式检查通过。阶段 10 新增 `--self-check` 与“书签 / 标签同一事务”测试（URL 协议边界也新增断言）；最终审阅后还回归了批量书签标签、可写探针、安全检查与界面阶段 10 徽标。
- **最终构建实测**：
  - 工具：PyInstaller 6.22.3、Inno Setup 7.1.1（本机 `%LOCALAPPDATA%\Programs\Inno\ISCC.exe`）；最终构建成功。`dist\MediaLibrary` 约 248 MB，便携 zip `dist\MediaLibrary-1.0.0-portable.zip` 106.6 MB，安装器 `dist\installer\MediaLibrary-Setup-1.0.0.exe` 78.5 MB；Qt 平台插件、locales、libmpv 与许可齐全。0.9.0 旧便携 zip 已从 dist 删除。
  - 最终便携 zip（`.local\packaging-verify\portable-final`）：`--self-check` 退出码 0、frozen=true、ok=true、schema 8、libmpv loaded、mpv 1.0.8；正常启动后 OS 窗口标题“媒体库”、Responding=True，日志 1.0.0 / schema v8 / 5 roots / 0 errors；CloseMainWindow 后退出码 0；打包内嵌 `stage.badge` 为“阶段 10 · 打包与自检”。
  - 安装器静默验收 `packaging\verify_install.ps1` **PASS**（`.local\install-verify`）：全新安装 → 目录 / exe / libmpv / data / 分类完整；写入 data 与视频哨兵、app 旧残留 → 再次安装：旧残留被清掉，哨兵 SHA-256 不变；静默卸载后 exe 删除，`data\library.db`、`self-check.json`、哨兵与全部分类 / 待整理目录保留。脚本检测到已有正式安装（注册表卸载项或开始菜单分组）会拒绝执行，避免改写正式安装。
  - 最终审阅修复已验证：安装标记防误删、验证隔离保护、书签 / 标签同事务、`https:example.com` / 查询串 `://` / host:port URL 边界、书签标签批量查询、data/logs/covers 写探针、Inno 动态版本。
- **文档**：[PACKAGING.md](PACKAGING.md) 记录构建 / 安装 / 自检与修改接口；README / DECISIONS 同步。
- **限制**：CUA 对打包后的 `MediaLibrary.exe` 窗口句柄调用 30–90 秒超时，未用 CUA 做打包后 GUI 交互；改用 OS 窗口标题 / Responding / 日志 / 自检验证启动与 libmpv。未在第二台干净电脑 / 无 Python 环境验证；未签名、无自动更新 / GitHub Release；libmpv 许可与替换库方式在公开分发前需复核。

## v1.1.0 已交付（2026-12-15，基于 v1.0.0 用户验收反馈）

- 用户在 v1.0.0 实际安装验收中提出三项：安装器默认不要放 C 盘；想了解 / 启用 DLsite 等在线元数据；播放器需要有进度条、前进后退暂停且界面尽量仿照 PotPlayer 64 bit。确认结果：安装器**自动选第一个非系统固定硬盘**；步长保持 **10 秒**、播放记录功能保留并收进播放列表底部 / 小菜单，布局、进度条与控制方式像 PotPlayer 即可。
- **播放器**：`PlayerDialog` 重写为深色紧凑布局（画面区 + 底部控制栏 + 右侧可折叠播放列表 + 底部播放记录）；新增自绘 `SeekBar`（点击 / 拖动，拖动只预览，松开才 seek）、停止、音量滑条与静音、快捷键（空格、←/→ ±10s、↑/↓ 音量 ±5、M、S、F、Esc）、双击画面全屏与全屏控制栏自动隐藏；`MpvEngine` 新增音量 / 静音 API。原有播放 / 暂停、上一文件 / 下一文件、±10 秒、重播、计时与写入记录语义保留；停止也会结束并结算当前会话。
- **安装器**：`DefaultDirName={code:GetDefaultInstallDir}`；`GetDriveTypeW` 按 A→Z 跳过系统盘取第一个固定硬盘（本机 `D:\MediaLibrary`），无其他固定盘回退 `{localappdata}\Programs\MediaLibrary`；`PrivilegesRequired=lowest`、固定 AppId、`UsePreviousAppDir=yes` 不变，因此用户现有 `C:\MediaLibrary` 安装升级时不会搬走。
- **版本 / 数据库 / 测试**：`1.1.0`，schema 仍 v8，无迁移；测试 **122 项**（新增 seek 拖动、音量 / 静音 / 键盘、停止 / 重播、播放列表 / 全屏、引擎音量 API、安装器脚本断言），Ruff 检查与格式检查通过。
- **重建与验收**：产物 `dist\MediaLibrary-1.1.0-portable.zip`、`dist\installer\MediaLibrary-Setup-1.1.0.exe`（旧 1.0.0 产物已从 dist 移除）。便携包 `--self-check` 退出码 0（version 1.1.0、frozen、schema 8、libmpv 1.0.8），正常启动 / 关闭正常。因机器上运行着用户正式 v1.0.0 安装（`C:\MediaLibrary`），仓库的 `verify_install.ps1` 预检按设计拒绝；改用同内容、不同 AppId / 显示名的隔离验证安装器完成安装 → 自检 → 升级 → 卸载 PASS，并复查正式安装注册表项 / 开始菜单 / exe / 进程均未受影响。详细证据见 [PACKAGING.md](PACKAGING.md)。
- **DLsite / 其他元数据未开工**：目前仍是本地识别 RJ 编号 / 链接 + 手动录入，不联网、无封面抓取。用户打开了已登录的 Firefox DLsite 页面供查看；我只做了窗口截图查看，没有点击、刷新或向 DLsite 发送任何请求，也没有读取浏览器 Cookie。后续需用户确认是否要做在线抓取、哪些来源 / 字段，以及是否接受“仅用户点击触发、单条、低频 ≥10 秒间隔、不登录 / 不绕年龄门、遇 403/429 / 校验立即停止”的保守方案；未确认前不写网络代码。
- **真实数据边界**：本轮只使用合成媒体 / `.local` 临时 home，未对 `C:\MediaLibrary` 或任何真实媒体执行写入、移动、删除或升级。

## v1.2.0 已交付（2026-12-15，DLsite 新条目自动元数据）

- 用户确认：按 `Mysterken/DLsiteMetadata` 插件的做法做在线元数据，**只查询新增的游戏、音声、番剧，其他不做查询，仅查询匹配的 RJ 号**；需要的字段：标题、社团/作者、发售日、简介、标签、封面。
- **接口**：`metadata/dlsite_online.py` 实现 `DlsiteOnlineClient`，请求 `https://www.dlsite.com/api/product/{site}/fetchProduct/{RJ}?product_id={RJ}&product_type=work&locale=ja_JP`（与插件 v1.17 一致）；初始 `maniax`，`meta.code=400` 时按 `correct.site_id` 重试一次；`product_id` 不匹配拒收；`locale=ja_JP`，只发 `locale` / `loginchecked=1` 非账号 Cookie，不读取浏览器会话。未实现 Nuxt 页面兜底。
- **范围（严格限制）**：`ScanReport.new_item_ids` 只包含本次扫描首次插入的行；`DlsiteMetadataSync.eligible_targets()` 只选 `games` / `anime` / `voice` 且 `title`/`name` 中恰好一个 `RJ\d{6,8}`、尚无 metadata link 的条目。视频、图片、书签、待整理、已有条目、多个 RJ、无 RJ 的条目均不查询。重复点击扫描不会重复查询。
- **写入**：`title`（work_name）、`creator`（maker.maker_name，回退 created_by）、`release_date`（JST 日期）、`description`（introductions 转纯文本、曲目列表，≤6000 字）、来源链接（confidence 100, reason `dlsite_product_api`）；`genres` 作为 `origin='metadata'` 标签，新 kind `dlsite_genres`；`image_main` 经 Pillow 校验缩放为 ≤640px JPEG，保存到 `data\covers\dlsite_<RJ>.jpg`，网格与详情显示封面。手动字段、手动标签保留；同编号的空候选重新绑定不会清掉已抓取字段。
- **数据库**：schema **v9**（迁移 `dlsite_metadata_genres`）：重建 `tags` 以允许第 8 个 kind `dlsite_genres`，先备份并恢复 `item_tags` / `bookmark_tags`；`tests/test_database.py` 验证 v8→v9 迁移保留两个关联表并接受新 kind。`selfcheck.py` 最低 schema 检查改为 `schema_at_least_9`。
- **节流 / 安全**：后台 `QRunnable` 顺序执行，请求间隔 10 秒（含换站重试）；403 / 429 立刻停止整批并在状态栏显示受限；关闭窗口唤醒取消；`urlopen` 不再重试；对 404 / `hiddenByCountry` 记失败并继续；封面失败不影响元数据。`bootstrap(..., online_metadata=False)` 或环境变量 `MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE=1` 可禁用（测试 conftest 默认禁用，新测试显式注入假客户端）。
- **界面**：网格卡片封面居中裁切；右侧详情显示完整封面；详情标签按新 kind 分组，元数据对话框状态文案更新（对话框仍不联网；新增条目由后台自动查询）；扫描状态栏显示进度 / 结果 / 受限停止。
- **测试**：**140 项**全部通过，Ruff check / format 通过。新增 `test_dlsite_online.py`（11 项）、`test_dlsite_sync.py`（6 项）、`test_dlsite_ui.py`（1 项）、`test_database.py` v9 迁移（1 项）；fixture 来自 Mysterken/DLsiteMetadata 的 MIT 录制响应，放在 `tests/fixtures/dlsite/`，不联网。本机离屏预览图 `.local\verification\stage12_dlsite_preview.png`。
- **真实网络**：本机直连 `fetchProduct` 20 秒超时（与阶段 6 的直连超时一致），另一工具通道也超时；没有收到任何 HTTP 响应。因此**未在本机完成真实在线验证**；需要在能访问 DLsite 的网络 / 代理（系统代理或 `HTTPS_PROXY`）中复验。不得把 fixture 测试说成真实网络已验证。
- **未包含**：其他元数据来源、按名称搜索、批量 / 重新抓取已有条目按钮、声优 / 画师等细分创作者字段、富文本 / 内嵌图片简介、Nuxt 页面兜底、代理设置界面。

## v1.2.1 已交付（2026-12-15，DLsite 半自动获取）

- 用户反馈：添加手动重新获取和全量获取按钮；取消自动获取、改为半自动（仅当新的符合条件媒体入库时才获取新媒体）；获取时显示“正在获取的”进度条；小功能不要升大版本。版本号采用 **1.2.1**，schema 仍 v9，无迁移。
- **取消自动触发**：`MainWindow._on_scan_finished()` 不再排队 / 启动 `_MetadataSyncWorker`；扫描只做索引与按钮计数。测试验证扫描新条目后 `FakeClient.calls == []`，手动重扫也不产生请求。
- **手动入口**：
  - 详情徽标旁 `重新获取`（仅 library view 中符合分类 + 单 RJ 当前条目显示）：`_refetch_current_metadata` → `sync.target_for_item(id)` → 单条 `force=True` 获取，已绑定 / 已获取的也会重查。
  - 工具栏 `获取新媒体（N）`：`DlsiteMetadataSync.new_media_targets()` = 符合分类 + 单 RJ + 尚无 `origin='provider'` 元数据字段的条目（新增、之前失败、仅本地编号绑定都算；已成功获取后从计数消失）。
  - 工具栏 `全量获取（N）`：`DlsiteMetadataSync.full_targets()` = 全部符合分类 + 单 RJ 的条目（含已获取）；点击后弹确认框说明数量 / 10 秒间隔 / 会重查 / 保留手动字段与标签。
  - `DlsiteMetadataSync.sync(..., force=True, on_started=...)` 增加允许已绑定条目的开关与开始回调；`_MetadataSyncWorker` 固定 `force=True`。
- **进度条**：主窗口信息行下方新增 `metadataProgressPanel`（`QLabel#metadataProgressLabel` + `QProgressBar#metadataProgress`，APP_STYLE 青绿色）；`_MetadataSyncSignals` 增加 `item_started(str RJ)`，进度面板显示 `正在获取：RJ…（done/total）`，按 worker `progress(done,total)` 更新，结束隐藏；获取期间新 / 全量 / 重新获取按钮禁用；状态行完成汇总沿用 v1.2.0；403/429 停止机制保留。`theme.py` 的进度样式最初误放进 METADATA_STYLE，已移到 APP_STYLE 并重渲染截图确认。
- **测试**：**142 项**全部通过，Ruff check / format 通过。新增 `test_manual_action_targets_and_force_refetch`（full / new 目标列表、仅编号绑定仍算未获取、force 重查、默认跳过已绑定、on_started）；重写 `test_dlsite_ui.py` 为 2 项：手动获取新媒体→重查→重扫→确认全量流程 + 请求被 gate 阻塞时进度面板文字 / 进度值 / 按钮禁用检查。离屏证据 `.local\verification\stage13_v121_toolbar.png`、`stage13_v121_progress.png`、`stage13_v121_done.png`。
- **实际网络**：本机系统代理由 FlClashCore 监听 `127.0.0.1:7890`，新 Python 进程经系统代理 `fetch_work("RJ01123467")` 1.35 秒成功（标题 / 社团 Lusty*Kiss Production / 2023-12-23 / 8 个标签 / 封面 URL / 简介 2134 字）。`urllib` 默认 opener 在进程内首次调用时读取代理，之前 19:22 启动的 E 盘进程超时；重启后新进程可读取当前代理。本机实际 UI 自动获取仍未用 CUA 完整点验，由 fixture / 假客户端测试与真实客户端单次请求验证。
- **未新增**：不自动重试、不后台轮询、不改已有自动规则之外的条件；不新增其他来源 / 代理设置界面。

## v1.2.2 已交付（2026-12-15，改用公开 API + 内代理）

- 用户反馈浏览器能打开 DLsite，但应用日志连续出现 `WinError 10061 目标计算机积极拒绝`；要求“设置一个内代理”“换一个链接 DL 的方案”。版本采用 **1.2.2**，schema 仍 v9。
- **数据源切换**：`metadata/dlsite_online.py` 的 `DlsiteOnlineClient` 不再请求 `www.dlsite.com/api/product/...fetchProduct`，改为 `GET https://dlsite.null-base.com/v1/works/{RJ}`；默认站点映射 `maniax`，404 时重试 `?site=home`。映射 `title`、`circle.name`、`releaseDate`、`description`、`genres`、`images.main`、`url`、`workType`；`id` 与请求 RJ 不一致则拒绝。测试全量重写为归一化 API 响应；旧 Mysterken 插件 fixture 已删除（MIT 归属不再需要）。
- **内代理 / 动态系统代理**：`DlsiteOnlineClient._proxy_map()` 在每次请求时解析：显式 `proxy` 参数（`http://127.0.0.1:7890` 或裸 host:port；`none/direct/off` 禁用）优先，否则每次读取 `getproxies()`（系统代理/环境变量）。`_default_http_get` 每次构建独立 `build_opener(ProxyHandler(...))`，避免旧进程缓存直连配置；`DlsiteMetadataSync` 默认从 `MEDIA_LIBRARY_METADATA_PROXY` 读取内代理。封面下载走同一 opener，带浏览器 UA 与 Referer，无 Cookie。
- **实测**：系统代理 127.0.0.1:7890 开启时，使用新客户端实查用户三个测试条目全部成功：`RJ01123467` 0.45s（8 标签，封面 236,442 B 0.65s）、`RJ01124502` 0.70s（8 标签）、`RJ315852` 0.88s（5 标签）。均返回标题 / 社团 / 发售日 / 简介 / 标签 / 封面。未再请求 DLsite fetchProduct。
- **保留**：v1.2.1 取消自动获取、半自动“获取新媒体 / 全量获取 / 重新获取”、进度条、10 秒间隔、403/429 停止整批、仅 games/anime/voice + 单 RJ 等全部不变。新 API 的 403/429 同样停止；404 先尝试 `site=home`，再次 404 记 unavailable。
- **文案修复**：元数据对话框 `intro` / `id_only` / `provider.identify_only` 去掉“后台自动查询”，改为提示用主界面的获取按钮（用户截图所示过时文案）。
- **测试**：142 项全过；新增客户端：公开 API 映射、缺失可选字段 / 错编号、请求头和 URL、404→home 重试、403/429/503/非法 JSON、非 RJ 不发请求、10 秒重试间隔、动态系统代理 / 显式内代理 / none、封面与 CDN 状态码。未新增网络请求依赖；`tests/fixtures/dlsite` 旧 fixture 已删。
- **已知限制**：null-base 为个人免费服务无 SLA；简介比旧插件 `introductions` 短；creator 仅 `circle.name`（无细分作者/声优）；失败不回退直连 DLsite。

## v1.3.0 已交付（2026-12-15，Steam 风格设置页与主题）

- **v1.3.1 小修**：设置按钮 `_settings_button` 从 header 移到 `_build_sidebar` 底部（note 提示卡下、版本号上），新增 `settingsSidebarButton` QSS；版本号升 1.3.1（patch）；截图 `stage15_*_preview.png` 重渲染确认位于左下；测试仍 144 项；构建/安装验收见 PACKAGING v1.3.1。

- 用户要求：软件内“阶段 10”改成版本号；添加黑暗模式与默认模式；添加设置页面，把语言、黑夜/默认开关放进去；整体 UI 仿照 Steam。版本 **1.3.0**（minor，含设置页 / 主题系统 / 界面改版），schema 仍 v9。
- **版本号文案**：`stage.badge` → `v{version} · 本地优先的媒体馆藏`（en：`v{version} · A local-first home for your media`）；`sidebar.stage` → `版本 v{version}`（en：`Version v{version}`）。MainWindow 重译时传 `__version__`。主界面顶部旧语言下拉移除，换 `设置` 按钮。
- **设置页**：新增 `ui/settings_dialog.py::SettingsDialog`（Steam 风格：左侧“外观与语言”分类 + 底部版本号，右侧两张设置卡片）。界面语言下拉 + 外观模式两个可切换选项（默认模式 / 黑暗模式），更改立即生效并写 `config.json`；对话框随语言实时重译、切换主题后重设自身样式。MainWindow `_open_settings()` 用模态 `exec()` 打开。
- **设置模型**：`AppSettings.theme = "default"`；`THEMES=("default","dark")`；SettingsStore 校验并保存 `theme`（旧 config 无 theme 时默认 default）。`test_settings` 更新 payload 断言并增加 theme 往返 / 非法主题回退 / 保存拒绝。MainWindow `set_language` 与新增 `set_theme` 都更新 `context.settings` 并持久化，失败则回滚并弹双语警告。
- **主题系统**：保留深色主题为 `dark`；用 HSL 亮度反转（同色相）由现有 QSS 生成 `default` 浅色主题（四套 app/lab/player/metadata）；`style_for(kind, theme=None)`、`set_active_theme`、`active_theme`、`theme_color`、`card_palette`。所有对话框（bookmark / metadata / move / tag manager / tag picker / roots / image viewer / history）改为 `style_for`，播放器保持 PotPlayer 风格；网格卡片 delegate 的颜色改为 `card_palette`；详情封面背景使用 `theme_color`。APP_STYLE 中新增设置页专用 QSS（settingsSidebar / settingsCard / themeChoiceButton 等）。
- **测试**：**144 passed**（新增设置页切换语言 / 主题实时生效与持久化、主题保存失败回滚、未知主题拒绝、设置存储 theme 往返等）；Ruff 通过。离屏预览（1440×900、900×600）：`.local\verification\stage15_default_preview.png`、`stage15_dark_preview.png`、`stage15_settings_preview.png`，默认浅色蓝灰界面与深色 Steam 风界面均可读；设置页左侧栏 + 卡片布局正常。
- **说明**：将“默认模式”实现为浅色，“黑暗模式”为现有深色 Steam 风格；如果用户意图相反（默认=深色、黑暗=更深），只需交换/调整 `_DARK_STYLES`/`_LIGHT_STYLES` 映射，设置页与存储不变。旧 `hero.*` / `status.*` 阶段文案未用，不在本轮。
- **构建 / 安装验收**：见 `docs/PACKAGING.md` v1.3.0 节；旧 1.2.2 dist 产物删除。

## 进入下一阶段前

- 用户验收 v1.0.0 与阶段 10 的打包 / 安装流程；阶段 10 功能上已完成。
- 用户已指示连续完成阶段 8 → 9 → 10；本会话已完成最终自检、安装验证与交接文档。各阶段均有独立提交、测试与标签（v0.8.0 / v0.9.0 / v1.0.0）。后续工作以 README、ROADMAP 与最新提交为准。
- libmpv 运行库不提交到 Git；打包脚本会带入 DLL、LGPL 许可文本及第三方声明并校验哈希。正式公开分发前需复核 LGPL 合规与在干净环境验证安装包。
- GitHub 私有远程已配置：`origin` 指向 `https://github.com/RapidClimb/media-library.git`，`main` 已推送并跟踪 `origin/main`。


## v1.14.0 已交付（2026-12-16，猫娘 Logo + 元数据工作流 + 搜索筛选 + 标签层级/评分）

- Logo：用户提供的 Gemini 生成猫娘图标；`rounded_dark.ico` 用于 exe / 安装器 / 卸载项 / 窗口与任务栏，透明 PNG 48×48 用于左上角 BrandMark；桌面快捷方式默认勾选；侧栏「网站书签」「待整理」顺序对调。
- 元数据工作流：批量多源匹配对话框（手动逐条确认）、持久在线候选缓存（7 天 TTL）、画师/声优字段、绑定后封面下载缓存、资料体检面板、部分/全部来源失败提示。
- 搜索/筛选：FTS5 trigram 索引（短词与故障回退 LIKE）、高级筛选（评分/年份/作者/画师/声优/可用状态）、评分排序、保存的筛选方案、视图状态持久化。
- 标签/评分：单父标签树、别名、防环/合并/删除规则、树形选择与筛选（父标签含后代）、0–5 星媒体评分（不含书签）。
- 数据：数据库 schema v12、设置 schema v4；**219 passed**；`dist` v1.14.0 构建与便携/隔离安装验证通过。
- 下一迭代候选：媒体维护工具（重复检测、缺失 relink、批量重命名/移动预览与撤销）；全在线错误状态在单条对话框的细化；不可读扫描条目保留；插件/主题与外部集成。


## v1.14.1 补丁（2026-12-16）

- 修复空分类 / 空书签 / 空搜索结果等说明与已配置目录路径的换行截断（QLabel 在 `AlignHCenter` 布局项下不按 heightForWidth 分配高度；现按卡片宽度设明确宽度并 adjustSize，窗口缩放时重算）；新增 `tests/test_empty_state_layout.py`；220 passed；重建 1.14.1 便携包 / 安装器并完成便携自检 + 隔离安装验证。


## v1.15.0 已交付（2026-12-16，在线元数据来源设置 + 公开准备审计）

- 设置页「在线元数据来源」：Steam / Bangumi / VNDB / TMDB 来源开关；TMDB API Key / Read Access Token 密码输入（可显示）、本机保存、环境变量优先；设置 schema v5；保存立即生效；停用来源不出现在单条 / 批量 / 全部在线来源，显式指定也不请求。
- Provider / 日志：`source_enabled` 动态开关、`ProviderStatus.disabled`、TMDB v4 bearer / v3 query、传输错误脱敏（不回显 URL / 原始异常）。
- 公开准备：packaging data 添加 `assets/branding/*`、`project.urls`；新增 SECURITY.md；更新 CONTRIBUTING / Issue 模板 / README 概览 / About / 指南；清理当前树中的本地路径与用户名；新增 [PUBLIC_RELEASE_AUDIT.md](PUBLIC_RELEASE_AUDIT.md)。
- 验证：完整 **226 passed**；无本地 libmpv 的干净导出 **219 passed / 7 skipped**；wheel 包含 branding/fonts/locales；便携自检（1.15.0 / schema 12 / settings 5）与隔离安装→升级→卸载 PASS；`dist` 1.15.0 便携 zip / 安装器已构建（SHA-256 见 PACKAGING）。
- 已完成用户批准的历史重写脱敏：用 git-filter-repo 移除全部 `docs/HANDOFF*.md`，把旧本地路径/用户名/私有措辞替换为通用内容，并强推 main 与所有 tags；重写后历史无这些敏感命中。GitHub 安全设置、Actions 首次运行、第三方许可复核仍待维护者。


## v1.15.1 补丁（2026-12-16，下拉弹窗与桌面快捷方式图标修复）

- 修复 `EndfieldStyle.sizeFromContents` 未对 `CT_MenuItem` 等未处理内容类型委托 Fusion 基线导致 QComboBox / QMenu 弹窗项为 640×480、排序 / 设置语言等下拉无法选择的问题；新增回归测试。
- 安装器显式安装 `{app}\MediaLibrary.ico` 并为开始菜单 / 桌面快捷方式设置 `IconFilename` / `IconIndex: 0`，避免默认 `,0` 目标图标缓存导致的快捷方式图标错误；隔离变体验证新链接 IconLocation 为猫娘 ICO。
- **227 passed**；v1.15.1 便携自检与隔离安装验证通过；产物 SHA-256 见 PACKAGING v1.15.1 摘要（旧 1.15.0 dist 已删）；历史重写后重新 clone 的 `main` 继续向前提交并推送。

## v1.15.2（2026-12-16，全仓精简、健壮性修复与发布准备）

- 修复单条在线元数据「全部来源」部分失败时丢候选（现在保留候选并显示失败来源）、图片查看器中文长路径省略（`paint_kit.elide_middle`）、畸形 `view_state.tag_match` 导致 `TypeError`、备份显式目标父目录未创建、缩略图 / 书签图标 `DecompressionBombError`、DLsite 数字时间戳不可达分支与封面限流不停队列、批量元数据对话框运行中仍可绑定 / 重查、标签别名非事务写入、书签对话框取消后遗留临时图标。
- 全仓精简：清理无引用符号 / 只写属性；合并原子 JSON 写入为 `json_store.write_json_atomic()`、合并元数据匹配器 / 标签子树 / 设置网络校验的重复实现；测试 sqlite 连接显式关闭，`pytest -W error` 无 `ResourceWarning`。
- **233 passed**（标准与 `-W error`）；便携自检、GUI smoke、隔离身份安装→自检→升级→卸载与快捷方式验证 PASS；v1.15.2 产物 SHA-256 见 [PACKAGING.md](PACKAGING.md) 的 v1.15.2 摘要（旧 1.15.1 dist 已删）。
- GitHub 旧对象残留已由维护者授权删除并重建同名仓库清除；仓库随后正式改为 public，v1.15.2 Release 已发布（详见 [PUBLIC_RELEASE_AUDIT.md](PUBLIC_RELEASE_AUDIT.md)）。

## v1.15.3（2026-12-16，Pillow 13.0.0 依赖安全更新）

- GitHub Dependabot 对默认分支报告 43 条 Pillow 12.3.0 安全告警（5 critical / 24 high / 14 medium），全部标记在 Pillow 13.0.0 修复；`pyproject.toml` 的 Pillow 固定版本升到 `13.0.0`，版本号升到 1.15.3（schema 12 / settings 5 不变）。
- Pillow 13.0.0 下完整 **233 passed**（含 `-W error`）；便携自检、GUI smoke、隔离安装→自检→升级→卸载、快捷方式验证 PASS。
- 新产物 SHA-256 见 [PACKAGING.md](PACKAGING.md) 的 v1.15.3 摘要；v1.15.2 公开 Release 保留为历史并标注不再建议使用。
