# 更新日志与历史版本记录

本文件归档 Media Library 公开前 README 中的详细版本记录、阶段说明与开发笔记，覆盖到 v1.16.0。项目当前介绍见 [README](../README.md)。

> 以下内容按当时的版本状态编写；“计划 / 尚未实现 / 未公开”等表述只反映当时情况。当前行为以 [README](../README.md)、应用内使用指南与最新 Release 为准。

### 稳定性与发布工程（v1.16.0）

- **脱敏诊断包**：设置 → 存储与备份新增「导出脱敏诊断包…」，导出前先在对话框列出文件清单，确认后写入 `data/exports/MediaLibrary-diagnostics-<version>-<时间>.zip`。包内仅含 `diagnostics.json`（应用 / 系统 / Python 版本、schema、馆藏计数、数据库完整性、脱敏设置摘要）、`summary.txt` 与 `logs/application.log`（末尾最多 400 行）；不含媒体文件、标题 / 文件名、绝对路径、数据库或凭据。日志中的路径、含口令的 URL 用户信息、`api_key` / `token` / `password` 键值、Bearer 头与 JWT 会被替换为 `<path>` / `<redacted>`。新增 `src/media_library/diagnostics.py` 与中英文文案。
- **TMDB 凭据改用 Windows 凭据管理器**：新增 `src/media_library/credentials.py`（ctypes 调用 `advapi32` 的 `CredWriteW` / `CredReadW` / `CredDeleteW`，无新依赖）；凭据保存在当前用户凭据库的 `MediaLibrary/tmdb-api-key`。`SettingsStore` 在首次加载时把旧 `data/config.json` 中的明文 `tmdb_api_key` 自动迁入并移除该字段；凭据管理器不可用时读取回退为空、写入保存失败并保持原设置，不丢明文配置。环境变量仍然优先。设置 schema 升为 **v6**。
- **设置页缓存健壮性**：DLsite 元数据缓存统计、在线候选缓存统计以及两个缓存清除操作都捕获数据库异常，显示本地化「不可用 / 失败」提示并禁用清除按钮，不再向对话框外抛出异常；切换语言后重试同样安全。
- **版本规范**：`pyproject.toml` 改为动态版本（`tool.setuptools.dynamic.version = {attr = "media_library.__version__"}`），`src/media_library/__init__.py` 成为唯一版本号来源；新增 `tests/test_version.py` 与 `scripts/check_release.py`，要求 SemVer、`docs/CHANGELOG.md` 含对应小节、`docs/releases/v<version>.md` 存在且非空。
- **CI**：Windows 矩阵加入 Python **3.13**（3.12 + 3.13，`fail-fast: false`）；测试改为 `pytest -q -W error`；必需检查名 `Test (Windows, Python 3.12)` 保留。
- **发布脚本**：新增 `scripts/release.ps1`。默认流程：版本 / 干净工作树前置校验 → Ruff check / format → `pytest -q -W error` → `packaging/build.ps1` → 生成并自检 `dist/SHA256SUMS.txt`。仅 `-Publish` 才要求 `main` 上的 annotated tag `v<version>` 指向 HEAD 且与 `origin/main` 一致、推送缺失的 tag（不 force、不移动已有 tag）、创建草稿 Release、上传安装器 / 便携包 / `SHA256SUMS.txt` 并发布；已有 Release 或 tag 不一致时直接中止，不替换资产。GitHub 认证来自 Git Credential Manager，token 不打印。
- **代码签名**：新增 [docs/CODE_SIGNING.md](CODE_SIGNING.md) 评估（OV / EV、Azure Trusted Signing、开源签名计划、自签名无效、未来接入清单）；本版本未签名，不修改构建签名流程。
- **发布说明**：新增 `docs/releases/v1.16.0.md`；`scripts/release.ps1 -Publish` 以它作为 Release 正文。

---

一个本地优先的 Windows 10/11 桌面多媒体库管理程序。目标是统一管理游戏、番剧、视频、图片、DLsite 音声/ASMR 和仅作书签的网站，并提供类似 Steam 的馆藏界面。

> 当前进度：**v1.15.3（升级 Pillow 至 13.0.0，修复 Dependabot 报告的 Pillow 安全告警；其余同 v1.15.2）**。阶段 1–10 的功能均已实现并验证：媒体馆藏、内嵌播放 / 查看、游戏启动计时、元数据与 DLsite 编号边界、待整理与安全移动、DLsite 七类标签、网站书签 / 收藏 / 排序，以及 PyInstaller + Inno Setup 发行版。v1.1.0 完成了 PotPlayer 风格播放器（可拖动进度条、停止、音量 / 静音、快捷键、全屏、可折叠播放列表）与安装器默认选第一个非系统固定硬盘。**v1.2.0** 仿照 Playnite 插件 Mysterken/DLsiteMetadata 的 v1.17 数据接口，实现了“**只对新增的 游戏 / 番剧 / 音声 条目、且标题/文件名中恰好有一个 RJ 编号**”的 DLsite 自动元数据：标题、社团、发售日、简介、DLsite 标签、封面；其余条目与已有条目都不会自动查询。安装包与便携 zip 由 `packaging\build.ps1` 生成；正式安装布局为 `app\` + `data\` + 分类 / `待整理` 目录，升级只替换 `app\`，卸载保留用户数据。**v1.2.1** 按用户反馈取消了扫描后的自动联网：所有 DLsite 获取都需点击按钮——详情里的“重新获取”（当前条目）、工具栏的“获取新媒体（N）”（仅尚无 DLsite 来源元数据的符合条件条目）与“全量获取（N）”（全部符合条件条目）；获取时显示“正在获取：RJ…”文字与进度条，不再自动请求。**v1.2.2** 因本机直连 DLsite 的 `fetchProduct` 被拒绝/超时，改用公开只读的 `dlsite.null-base.com` 作品 API；应用每次请求动态读取系统代理（或 `MEDIA_LIBRARY_METADATA_PROXY` 内代理），封面仍从 `img.dlsite.jp` 经代理下载；实测三个测试 RJ 均成功。**v1.3.0**：界面内的“阶段 10”文案全部换成版本号；新增 Steam 风格“设置”页面（顶部按钮打开），把界面语言与外观模式（默认浅色 / 黑暗模式）集中到设置页，切换立即生效并保存；新增基于同一套 Steam 风格配色的默认/黑暗两套主题。**v1.3.1** 把“设置”按钮从右上角移动到左侧栏左下部分（本地优先提示卡下方、版本号上方）。**v1.3.2** 采用 **GPL-3.0-only**（安装包 / 便携包随附 `LICENSE`）；新增 Windows CI、贡献指南、问题模板与界面截图；按用户要求仍**不公开发布**。**v1.4.0**：Step 2——新增元数据缓存（schema v10）与限流冷却；设置页新增“网络与元数据”卡片，可在系统 / 不使用 / 自定义代理间切换并测试连接、管理元数据缓存。**v1.4.1**：Step 3 第一阶段——抽出 `TaskCenter`、`MetadataController` 与 `PendingTaskStore`，元数据失败任务持久化到 `data/pending_tasks.json`，重启后可点“重试失败（N）”；扫描与元数据同步共用统一任务中心。**v1.4.2**：抽出 `SettingsController`（语言 / 主题 / 网络设置的校验、保存、应用与失败回滚），网络设置应用失败时恢复原设置；按用户要求不再追求固定代码行数，以职责清晰和稳定性为准。**v1.5.0**：Step 4 第一项——播放位置记忆与续播（schema v11，`playback_positions`）；重新打开条目会回到上次播放的文件与位置，播完自动清除，“重新播放”忽略续播从头开始。**v1.6.0**：新增数据库备份 / 元数据 JSON 导出 / 从备份恢复（含校验、自动安全备份、恢复后需重启）；设置页新增“存储与备份”卡片。**v1.7.0**：封面缩略图缓存（`data/thumbs`，按源文件路径 / mtime / 大小 / 尺寸自动失效），库网格绘制改读缩略图，减少每次重绘读取原始大封面的开销。**v1.8.0**：设置页新增“版本概要与使用指南”卡片和可滚动的《软件功能与使用指南》对话框（9 个章节，中英双语）；设置页内容改为可滚动。**v1.9.0**：可选“监视媒体目录变更”（默认关闭，防抖 3 秒后触发重扫，不自动联网）；后台缩略图预取（最多 200 个一批）；新增 1k / 10k 合成库基准（见 docs/BENCHMARK.md）；设置 schema 升 3。**v1.10.0**：播放器右侧新增播放选项（音轨 / 字幕切换、倍速 0.5×–2×、A-B 循环），`--self-check` 报告升至 v2（新增数据库完整性、翻译完整性、配置 / 目录 / 库统计等检查）。**v1.11.0**：整体 UI 重构为受《明日方舟：终末地》启发的工业机能风（浅色纸面 / 墨黑 / 单一荧光黄强调、切角方形、// 眉标、编号记录、细线分区、宽体 Saira 拉丁文字）；默认 / 黑暗两套完整主题，侧栏为深色命令栏；不搬用任何游戏素材。**v1.12.0**：主窗口与设置的核心控件从 QSS 改为 QPainter 自绘（切角按钮 ChamferButton、深色命令栏 CommandRail、纸面等高线 / 斜线背景 TechBackdrop、切角面板 CornerPanel、带编号与选中黄底的自绘导航）；QSS 只保留给输入框 / 下拉框 / 列表 / 复杂弹窗作兼容基础。**v1.13.0**：彻底移除所有 Qt QSS，改为 `EndfieldStyle(QProxyStyle)` + 自绘控件 + 程序化字体 / 调色板；元数据对话框新增多来源按名称搜索（Steam、Bangumi、VNDB、全部在线来源，TMDB 可选），后台线程、限速、代理与内存缓存，全部需手动确认绑定。同类项目刮削调研见 [docs/METADATA_SOURCES.md](METADATA_SOURCES.md)。后续改进架构与分阶段计划见 [docs/IMPROVEMENT_ARCHITECTURE.md](IMPROVEMENT_ARCHITECTURE.md)。

## 界面预览

| 默认模式（浅色） | 黑暗模式（Steam 风格） |
|---|---|
| ![默认模式](screenshots/default-light.png) | ![黑暗模式](screenshots/dark.png) |

![设置页面](screenshots/settings.png)

![在线元数据来源设置](screenshots/settings-sources.png)

![软件功能与使用指南](screenshots/guide.png)

## 当前功能概览（v1.15.0）

- **馆藏与媒体**：Windows 媒体库，管理游戏、番剧、视频、图片、音声与网站书签；顶层目录扫描、卷标识与离线 / 缺失状态、搜索、收藏、安全移动（待整理）、游戏启动计时、内嵌 libmpv 播放与续播、图片查看。
- **元数据**：DLsite 手动触发的元数据获取；Steam / Bangumi / VNDB / 可选 TMDB 按名称在线查询；单条「元数据…」与多选「批量匹配元数据…」都只返回候选，**必须手动确认才绑定**。支持画师 / 声优、封面缓存、资料体检、7 天在线候选缓存。**设置 → 在线元数据来源** 可启用 / 停用各来源并填写 TMDB API Key / Read Access Token（v1.16.0 起保存在 Windows 凭据管理器，环境变量可覆盖；不写入日志、不进入仓库）。
- **整理**：单父标签树与别名、合并 / 删除规则、标签联合筛选（父标签含后代）、0–5 星媒体评分、FTS5 全文搜索、高级组合筛选、排序、已保存筛选方案、视图状态持久化。
- **其他**：数据库备份 / 元数据 JSON 导出 / 恢复；`--self-check` 诊断；中英双语；两套主题；Windows 安装器 / 便携包构建脚本。
- **尚未实现 / 明确延后**：媒体维护（重复检测、缺失文件重联、批量重命名 / 移动）、通用自定义字段、插件 / 外部服务同步、自动更新、代码签名、macOS / Linux 支持。
- **说明**：下文按版本追加的历史记录保留了每个阶段的原始说明；其中“尚未 / 未开始 / 未配置 / 占位”等表述只代表**当时版本**。当前行为以本节、v1.14 起的版本说明与「设置 → 版本概要与使用指南」为准。

## 技术栈

- Python 3.12+（本机开发环境为 Python 3.14.6）
- PySide6（Qt Widgets）
- SQLite（schema v12：馆藏目录配置、顶层条目索引、播放 / 游戏会话、元数据与来源绑定、整理记录、标签树/别名与条目关联、网站书签与收藏、DLsite 元数据标签、元数据/在线候选缓存、保存的筛选方案、媒体评分、FTS5 全文索引）；配置 schema v6（v1.16.0 起）
- Git；GitHub 仓库：<https://github.com/RapidClimb/media-library>（GPL-3.0-only）
- 播放内核：libmpv + python-mpv（阶段 2 已验证内嵌视频、音声、暂停、跳转与外挂 SRT/ASS 字幕）
- 图片解码：Pillow（程序内查看，自动处理 EXIF 方向）
- 合成测试素材生成：imageio-ffmpeg（仅开发依赖）；独立 FFmpeg/ffprobe 工具留待媒体探测阶段

## 本地运行

在 PowerShell 中执行：

```powershell
Set-Location C:\path\to\media-library
.\.venv\Scripts\python.exe -m media_library
```

也可以使用安装后的命令：

```powershell
.\.venv\Scripts\media-library.exe
```

首次启动会在本机自动创建数据库和配置文件。开发模式下，运行数据位于项目根目录的 `.dev-home\data\`，该目录已被 Git 忽略。安装后的正式版本使用安装目录下的 `data\`。

### 馆藏与扫描（阶段 3）

- 首次运行会在运行根目录下创建并登记五个默认分类文件夹：`游戏`、`番剧`、`视频`、`图片`、`音声`。分类文件夹只创建一次；以后在界面里移除默认目录，不会在下次启动时自动加回。阶段 7 起首次运行还会创建独立的 `待整理` 入口文件夹，它不登记为馆藏分类，也不会被普通扫描计入馆藏。
- 启动时自动扫描一次；点击右上角“扫描媒体库”可手动重扫。扫描只读取各分类文件夹的**顶层**文件/文件夹，每个顶层条目计为一项，不会把游戏内部资源拆成馆藏；扫描不移动、重命名或修改任何媒体文件。
- 顶部搜索框按标题或文件名搜索当前分类（“全部馆藏”下跨分类搜索）。点击“管理目录”可为每个分类添加额外的本地文件夹（例如移动硬盘上的文件夹）或移除目录；移除目录只清理索引，不删除本地文件。
- 馆藏网格在没有封面时使用按分类着色的原创封面占位图；后续版本已加入 DLsite 封面缓存（v1.2+）与其他在线候选封面缓存（v1.14+），显示标题可以来自元数据（见下文）。
- 移动硬盘/目录无法访问时，条目仍保留在网格和搜索中，并显示“离线”。重新连接后再次扫描即恢复可用。目录内被删除的条目会保留为“文件缺失”，重新出现后再次扫描可恢复。
- 目录身份以 Windows 卷序列号 + 相对路径记录，不依赖固定盘符；同一卷换到另一个盘符后，只要卷序列号能匹配，扫描时会解析到新的挂载位置。索引数据库仍保存在本机安装目录的 `data\`，不随移动硬盘移动。
- “网站书签”在 v1.9.0 起已支持新增、编辑、搜索、标签、收藏与本地图标（见下文）；阶段 3 曾为占位。

### 内嵌播放与计时（阶段 4）

- 在“视频 / 番剧 / 音声”中选中条目后，右侧详情会出现“播放”按钮；图片条目显示“查看图片”；也可以双击卡片打开。离线或缺失的条目按钮不可用，没有支持媒体文件的空文件夹会给出提示。
- 顶层目录条目不再只有第一层内容可用：播放器会递归发现其内部支持的视频/音声文件（不把这些文件拆成馆藏条目），在右侧“媒体文件”列表中按自然顺序展示（例如第 2 集排在第 10 集之前），可用“上一个 / 下一个”或直接点列表切换；每个顶层条目累计为一项馆藏。
- 内嵌播放器基于 libmpv：播放/暂停、停止、上一个 / 下一个文件、后退或前进 10 秒、重新播放、可点击 / 拖动的进度条与时间显示、音量滑条与静音、快捷键（空格、←/→、↑/↓、M、S、F、Esc）与双击画面全屏。v1.1.0 起窗口改为 PotPlayer 64 bit 风格的深色紧凑布局：画面区在左，右侧是可折叠播放列表与底部的“本次会话 / 累计时长 / 最近播放”记录，控制栏位于底部。视频和音声共用同一窗口，音声条目在视频区域显示黑底。目录中与视频同名的 SRT/ASS 等字幕会自动载入（mpv `sub_auto=fuzzy`），不需要手动添加字幕。
- 播放时长规则：
  - 文件成功载入后才开始一次会话；到片尾、停止、切换文件或关闭播放器时结束并写入数据库。
  - 会话时长按实际经过时间计算，**包含暂停时间**；本阶段的“累计时长”是该条目所有已结束会话的总和。每个视频文件各算一段会话，切换文件时先结算前一段。
  - “最近播放”记录最近一次会话的开始时间；主窗口右侧“播放记录”显示最近播放时间和累计时长，播放器播放列表底部显示本次会话、累计时长与最近播放（v1.1.0 起）。
  - 播放记录保存在本机 `data\library.db` 的 `playback_sessions` 表（关联顶层条目）；移除条目所在目录索引时会随之清理这些记录。v1.5.0 起已支持跨会话恢复播放位置与续播（见下文）。
- 图片查看器用 Pillow 解码（PNG/JPG/WebP/BMP/GIF/TIFF 等，遵循 EXIF 方向），按窗口等比缩放并显示文件名与 `当前 / 总数`；多图文件夹可用“上一张 / 下一张”或方向键浏览。图片只在程序内查看，**不计入播放时长，也不产生播放记录**。
- 辅助字幕与歌词文件（`.srt`、`.ass`、`.ssa`、`.sub`、`.idx`、`.vtt`、`.sup`、`.lrc`）不会再作为顶层馆藏条目出现；阶段 3 数据库中曾登记过的这类旧条目会在下一次扫描时移除。
- 当前支持的内嵌视频扩展名：mp4、mkv、webm、avi、mov、m4v、ts、m2ts、wmv、flv、mpg、mpeg、ogv、3gp、rmvb；音声：mp3、flac、wav、m4a、aac、ogg、opus、wma、ape、mka、aiff、aif。能否实际解码还取决于 libmpv 的编解码器支持。
- 以上封面缓存、标签、文件移动、书签与安装程序在后续版本中均已实现（见下文各版本记录）。

### 游戏启动与计时（阶段 5）

- 在“游戏”分类选中条目后，右侧详情新增“主程序”和“游玩记录”字段，并出现“启动游戏”按钮；双击卡片也可以启动。
- 主程序的确定方式：
  - 游戏条目是一个文件夹时，需要先选择 `.exe` 主程序；点“选择…”或第一次点“启动游戏”会打开文件选择框，从该游戏条目目录内挑选主程序。只接受该条目目录内真实存在的 `.exe` 文件，选择后以相对路径保存在本机数据库的 `game_targets` 中；之后可以点“更改…”重新选择。
  - 游戏条目本身是顶层 `.exe` 文件时，该文件就是主程序；游戏分类里的其他顶层非 `.exe` 文件不会显示启动按钮。
  - 离线、缺失或主程序已不存在的条目不能直接启动；选择失败、启动失败会给出提示，不会写入游戏会话。
- 启动与进程树跟踪：
  - 程序先用 `CreateProcessW` 以挂起状态创建游戏进程，把它加入一个独立的 Windows Job Object，再恢复主线程运行，避免主程序在加入 Job 之前就派生子进程。子进程默认继承该 Job，因此主程序退出后只要后台子进程还活着，会话仍保持“运行中”。
  - Job Object 不设置 `KILL_ON_JOB_CLOSE`：停止跟踪或退出程序不会终止用户的游戏。
  - 游戏以自身可执行文件所在目录为工作目录启动；默认使用隐藏控制台，不额外弹出一个控制台窗口。目前只支持 `.exe` 主程序，不支持附加启动参数、环境变量或自动猜测主程序。
  - 程序每 0.5 秒查询一次 Job 中活跃进程数量；只有整棵进程树（主进程及其子进程）都退出后才结束会话并写入 `game_sessions` 表。记录包含开始/结束 UTC 时间、会话秒数、使用的主程序相对路径和主程序退出码（界面历史列表不显示退出码）。
- 计时口径与界面：
  - 启动成功后才会创建一次会话；最近启动时间 = 最近一次会话的开始时间；累计时长 = 过去所有已结束会话的总和。会话时长采用单调时钟的实际经过秒数。
  - 游戏运行时，条目状态区显示“游戏运行中：标题 · 已运行时间”，页面右上信息行也有运行状态徽标；条目的启动按钮变为禁用的“游戏运行中”，详情“游玩记录”实时显示“正在运行”、最近启动与累计（包含当前会话）。可以同时启动多个不同游戏；同一游戏在运行中不能重复启动。
  - 游戏进程树全部退出后，按钮恢复“启动游戏”，“游玩记录”显示最近启动与累计时长，“查看历史”可用；弹窗列出该条目已完成会话的开始、结束和时长，按最近优先排列，并在重启程序后保留。
  - 正在运行游戏时关闭主窗口会弹出确认：选择 No 保持程序与计时；选择 Yes 会先结算当前会话（记录到退出时刻），然后退出程序，但**不会结束仍在运行的游戏**。由于此时程序已停止跟踪，游戏之后的时间不再计入。
  - 非正常退出（崩溃或被强制结束进程）时，正在进行的会话尚未写入数据库，不会保留该次计时；启动后的历史记录在下次启动时照常显示。
- 游戏启动记录保存在本机 `data\library.db` 的 `game_targets` 与 `game_sessions` 表；它们按顶层条目关联，移除目录 / 条目索引时一起清理。离线期间的历史仍可查看，条目重新上线后可继续启动。

### 元数据框架与 DLsite 边界（阶段 6）

- 在任意条目右侧详情的可用状态旁点“元数据…”，打开元数据对话框。可以手动填写的有：**标题（显示名）**、**原文标题**、**作者 / 社团**、**发售日期**、**简介**。留空的字段不会成为手动覆盖；保存的手动字段会锁定，之后重新绑定来源时不会被覆盖。想要取消手动覆盖，把该字段清空并再次保存即可。
- 手动字段保存在 `item_metadata_fields`（`origin='manual'`）；“保存手动元数据”只写该条目的手动行。关闭对话框会丢弃尚未保存的输入；来源候选的绑定按钮会立即绑定，但不会改变手动字段。
- **显示标题与搜索**：卡片标题、详情标题、播放器 / 查看器 / 历史窗口的标题使用“有效标题 = 手动标题 → 已绑定来源的标题 → 文件名标题”。搜索框会同时匹配有效标题、原始文件标题和文件名。实际磁盘文件名、所在路径从不被元数据改名；扫描也不会修改元数据。
- 详情中新增“元数据”摘要（有内容时显示）：原文标题、作者 / 社团、发售日期、简介（过长时截断），以及来源绑定的来源名、编号与置信度。
- **统一提供方接口与注册**：
  - `media_library.metadata` 提供 `MetadataProvider` 接口（`provider_id`、`display_name`、`configured`、`online_lookup_enabled`、`identify_only`、`find_candidates(query)`）、`MetadataProviderRegistry` 与 `MetadataMatcher`。
  - 匹配结果 `MetadataCandidate` 带有来源、来源内编号、0–100 置信度、匹配原因、可选元数据字段与来源链接；匹配器按置信度降序排序、按“来源 + 编号”去重并丢弃回报其他 provider id 的候选，单个 provider 失败只记日志。
  - `MetadataQuery` 包含条目文件名标题、名称、分类与用户输入文本。阶段 6 时在线来源仅为未配置占位；**v1.13.0 起** Steam / Bangumi / VNDB 已可用、TMDB 在配置 API Key 后可用（IGDB 仍为占位），并由 **v1.15.0 起**的设置页控制启用与凭据。
- **DLsite 边界（本阶段实际启用的能力）**：
  - 识别条目名称 / 文件名或用户输入的 6–8 位 `RJ` 作品编号（大小写不敏感，可从 DLsite 作品链接中提取）；同一条目多个编号会分别成为候选。置信度：编号来自用户输入（编号或链接）为 **100**，仅来自条目名称为 **95**。候选包含规范化作品链接 `https://www.dlsite.com/maniax/work/=/product_id/<RJ编号>.html`。
  - **不联网读取 DLsite 页面**：本阶段没有实现商品标题、社团、价格、封面等字段的网页抓取；候选的字段为空，只提供“编号 / 链接绑定”能力，并明确提示需要手动填写元数据。没有任何账号、Cookie、登录、验证码或年龄确认绕过逻辑，也不使用官方未公开接口。边界验证结果见 [docs/DLSITE_BOUNDARY.md](DLSITE_BOUNDARY.md)。
  - 在元数据对话框右栏输入 RJ 编号或 DLsite 作品链接后点“查找候选”；候选按置信度排在列表里。选中候选并点“绑定所选候选”后才会写入 `item_metadata_links`（来源、编号、链接、置信度、匹配原因、绑定时间）。再次绑定其他候选会替换此前来源字段与链接，但**手动字段始终保留**。
  - “解除绑定”会删除来源链接与所有来源字段，保留手动字段。“来源状态”区域列出所有注册提供方：DLsite 为仅编号 / 链接识别（本对话框不联网），Steam / Bangumi / VNDB / TMDB 显示在线、未配置或已在设置中停用（v1.15.0）。
- 数据与生命周期：元数据在 `item_metadata_fields`（主键 `条目 + 字段 + 来源`，来源为 `manual` 或 `provider`；手动行覆盖同字段的来源行）与 `item_metadata_links`（每条目至多一条绑定）中，随条目外键级联删除；离线 / 缺失、重新扫描和重启程序都不会丢失元数据。
- 范围说明（阶段 6 当时）：当时未启用 DLsite 在线字段抓取与封面下载；DLsite 自动获取、标签、待整理移动、网站书签和安装程序在后续版本中均已实现。

### 待整理与安全移动（阶段 7）

- 阶段 7 时侧栏在“音声”和“网站书签”之间新增“待整理”（编号 06）；**v1.14.0 起**侧栏顺序为网站书签 06、待整理 07，显示 `待整理` 文件夹的顶层文件 / 文件夹；这些条目是动态读取的，不加入馆藏数据库，只有移动、扫描后才会成为某个分类的馆藏。搜索过滤当前待整理列表；顶层隐藏文件、`Thumbs.db`、字幕 / 歌词等辅助文件同样不显示；符号链接 / junction 不列出也不移动。
- 左侧卡片使用“待整理”分类样式；详情显示待整理徽标、来源位置与待整理目录，隐藏元数据 / 播放 / 计时等不适用字段；主按钮为“整理到媒体库…”，双击卡片也会打开同一对话框。待整理为空时说明入口目录路径；只有切换到待整理分类时，工具栏才显示“整理记录”。
- **分类建议（纯本地规则，不联网）**：
  - 单文件按扩展名：`.exe` → 游戏（95%）；视频 / 音频 / 图片 → 视频、音声、图片（80–90%）；文件名或路径中含 `S01E01`、`EP01`、`episode 1`、`Season`、`第…话`、`番剧`、`动画`、`Anime` 等集数 / 番剧样式时，视频候选会同时给出“番剧 85%”和“视频 55%”等排序候选。
  - 文件夹会递归查看最多 2000 个文件，按内容家族给建议并附原因：只要包含 `.exe` 就优先且只建议“游戏 90%”（不把游戏内部音频 / 视频资源误当作音声 / 视频）；否则按视频（含集数样式时番剧优先）、音频、图片的顺序给候选；空文件夹或无法识别的类型不给建议，必须手动选择分类。建议只供参考，默认选中最高置信度分类，始终可以改选。
  - 对话框显示来源（路径、文件夹 / 扩展名与大小）、建议类别 + 置信度 + 原因、分类下拉框、该分类的在线目标目录下拉框、目标完整路径和重名警告。只有选中的分类在线目录可用；没有在线目录时禁用移动并提示先在“管理目录”添加 / 连接目录。
- **确认与移动**：
  - 用户点击“确认移动”后才执行，没有后台自动整理或计划任务；每次只移动一个顶层条目，整个文件夹连同内部文件移动，不拆散、不递归重命名内部文件。移动记录只写本机数据库，不移动时不会发网络请求。
  - 同一磁盘：优先 `os.rename`（原子重命名）到目标目录。若目标同名条目已存在，**不覆盖**：调用前后都会检查，计划阶段自动生成保留两者的新名称（文件保留扩展名，如 `clip (2).mp3`；文件夹如 `Pack (2)`），界面用黄色警告明确显示新路径，确认后移动的是新名称；原目标条目保持原样。
  - 跨盘：`os.rename` 报 `EXDEV` / Windows `ERROR_NOT_SAME_DEVICE` 时改为 **复制 → 校验 → 删除来源**：
    1. 先完整列出源清单（含空目录与符号链接；普通文件记录大小与 SHA-256，符号链接记录链接目标）；
    2. 复制到目标目录下的临时名（不占用最终名称）；
    3. 对临时副本重新生成清单，必须与源清单、文件数、总字节数完全一致，才将临时目录 / 文件改名为最终名称；
    4. 校验通过并落成最终目标后，才删除来源；任何复制 / 校验异常都会清理临时副本并保留来源，不会动旧同名目标；若目标已落成但删除来源失败，则记为 `partial` 并在对话框明确提示来源仍存在。
  - 失败记录：`failed`（来源未改动、临时副本已清理）、`partial`（已复制校验，来源未删除）、`completed` 三种状态。目标在计划和执行之间被其他程序创建时，执行会拒绝覆盖并报错，要求重新选择。
  - 对话框中的“确认移动”同步执行并暂时显示等待光标（大文件夹 / 跨盘期间窗口不响应）；移动成功后显示结果并切换为“完成”，随后程序刷新待整理并后台重扫目标索引。当前不提供取消正在进行的移动或进度条，也没有自动撤销。
- **整理记录**：每次物理移动尝试（包括失败）写入 `move_history`：来源 / 目标完整路径、原名称 / 最终名称、目标分类、方法（`rename` / `copy_verify_delete`）、是否因重名保留两者、状态、文件数、移动字节数、错误信息、开始 / 结束 UTC 时间。`MoveHistoryDialog` 由待整理工具栏“整理记录”打开，显示摘要、时间、方式、状态、文件数 / 大小、来源与目标路径，以及重名说明 / 错误详情；空时显示说明。数据库路径保存在本机，移除或更换媒体目录不会删除历史记录。
- 范围说明（阶段 7 当时）：本阶段不提供自动迁移、批量移动 / 取消、文件重命名编辑器、回收站 / 撤销、内容去重或基于在线元数据的分类；只使用合成文件验证。标签、网站书签和安装程序已在后续版本实现，媒体维护工具（去重 / 重联 / 批量重命名）仍明确延后。

### 标签管理与筛选（阶段 8）

- **标签类型依照 DLsite**：`TAG_KINDS` 固定为 DLsite 官方“ジャンル一覧”的 7 个分组（2026-12-15 核对）：`こだわり/アピール` → 特色 / 卖点；`シチュエーション/系統` → 情境 / 类型；`プレイ/えっち傾向` → 玩法 / 成人倾向；`アイテム/道具` → 道具 / 物品；`キャラクター/衣装` → 角色 / 服装；`外見/身体的特徴` → 外貌 / 身体特征；`R-18G/マニア` → R-18G / 猎奇。界面在类型选择下显示 DLsite 日文原分组名；来源、日期与更新说明见 [docs/DLSITE_TAGS.md](DLSITE_TAGS.md)。本阶段不预装全部 DLsite 标签、不联网同步：标签名和颜色由用户在各类型下创建；DLsite 分组如有变更，需要按文档更新 `tagging.py` 与数据库迁移。
- **标签数据**：`tags` 保存名称（40 字符上限、忽略大小写全局唯一）、`kind`（上述 7 种 DLsite 类型）、`color`（`#RRGGBB`）、创建 / 更新时间；`item_tags` 用 `(条目, 标签, 来源)` 作主键，来源为 `manual`（手动）或 `metadata`（元数据）。同一个标签可同时以两种来源关联同一条目；重新刮削只替换 `metadata` 行，手动标签绝不丢失。当前没有真实抓取提供方写入元数据标签，服务层已预留 `set_metadata_tags()` 并为测试 / 未来提供方使用；界面的“（元数据）”标签显示为只读。
- **标签管理**（工具栏“标签管理…”）：按 7 个 DLsite 类型分组列出标签，每组标题同时显示中文类型名与 DLsite 日文原名；条目带颜色圆点、名称和关联条目数，摘要显示标签总数与关联总数。可：
  - 新建 / 编辑标签：名称、DLsite 类型、8 色调色板（青绿 / 琥珀 / 珊瑚 / 紫罗兰 / 天蓝 / 薄荷 / 玫瑰 / 灰蓝），实时显示所选类型的 DLsite 日文分组名；非法名称、长度为 0 / 超过 40、未知类型 / 颜色、重名等错误在对话框内显示且不关闭。
  - 合并标签：选择目标标签，说明会转移的关联数量；源标签的所有手动 / 元数据关联转移到目标，`INSERT OR IGNORE` 去重；目标名称、类型、颜色保持不变，源标签删除。
  - 删除标签：确认框明确列出关联数量，并说明手动 / 元数据关联都会解除、媒体文件不会改动；只删本机关联，不删除馆藏条目或媒体。
- **单条目标签**：详情徽标旁“标签…”按钮打开标签对话框；勾选或取消手动标签并保存。来自元数据的标签显示“（元数据）”、已勾选但禁用，不能从该对话框移除；保存只增删手动来源，保留元数据来源。详情新增“标签”字段，按类型分组显示；手动标签、`（元数据）`、`（手动 + 元数据）` 有不同标记。
- **批量关联**：素材网格改为 `ExtendedSelection`，可用 Ctrl / Shift 多选；工具栏“批量标签（N）…”打开批量对话框，按类型列出全部标签。批量对话框顶部可选“添加标签”或“移除手动标签”：添加时只给所有所选条目增加勾选的手动标签，不取消它们已有标签，重复关联自动忽略（避免批量误删）；移除时只删除所选条目的对应**手动**关联，同名的元数据关联和其他手动标签不受影响；没有勾选时提示并保持对话框打开。
- **组合筛选**：工具栏“标签筛选…”（或筛选条上的“更改…”）打开分组复选对话框，可多选标签并选择“任一满足 / 全部满足”；与当前侧栏分类、搜索框同时生效。活动筛选在结果上方显示为 `标签筛选（任一满足）：ASMR, 耳かき` 等摘要条，带“更改…”“清除筛选”；工具栏按钮显示 `标签筛选（N）`。没有匹配时的空态有专用说明。阶段 8 时标签筛选只在全部馆藏 / 五个分类生效；阶段 9 已扩展为网站书签也使用同一标签筛选（待整理仍隐藏标签控件 / 控制栏；筛选状态在视图间保留）。
- **查询**：`LibraryService.list_items(category, query, *, tag_ids=(), tag_match="any")` 在 SQL 中追加 `EXISTS`（any）或按 `COUNT(DISTINCT tag_id)`（all）与分类 / 关键词过滤组合；匹配任意来源（手动或元数据）的关联。未改变标题排序 / 有效标题搜索行为。当前排序仍为分类后有效标题；收藏状态和可选排序保留到阶段 9。
- 数据库迁移 **v7（tags_and_filters）** 新增上述两表与外键级联、标签 / 条目索引；`TagService` 在 `bootstrap` 中作为 `context.tags` 提供。测试覆盖来源隔离、重新刮削不清除手动标签、合并去重、删除不伤条目、any/all 查询与界面、批量添加、颜色 / 类型校验等。
- 范围说明：本阶段没有 DLsite 在线标签抓取 / 官方标签库预置 / 自动标签建议；没有标签导入导出、收藏与自定义排序、书签标签（阶段 9 接入）；批量移除只针对手动来源，元数据标签只在未来提供方重新匹配时更新。标签种类来源与后续更新流程见 [docs/DLSITE_TAGS.md](DLSITE_TAGS.md)。

### 网站书签、收藏与排序（阶段 9）

- **范围**：网站书签只保存网址、标题、本地图标、简介、收藏状态和标签；不下载网页正文、不抓取网页元数据、不自动获取 favicon、不归档。书签不建文件夹，仅在本机数据库与数据目录中（可选图标副本）保存。当前没有浏览器书签导入 / 导出或云同步。
- 数据库迁移 **v8（bookmarks_and_favorites）**：
  - `library_items` 增加 `favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0,1))`。
  - 新增 `bookmarks`：`id`、`url`、`title`、`description`、`icon_filename`（可空，`data\bookmark_icons\` 内的相对文件名）、`favorite`、`created_at`、`updated_at`。
  - 新增 `bookmark_tags`（`bookmark_id`、`tag_id`、`created_at`，主键 `(bookmark_id, tag_id)`，双外键级联），标签与书签多对多，标签仍然复用 `tags` 及 DLsite 类型；书签标签没有元数据来源。
- `BookmarkService`（`AppContext.bookmarks`，依赖 `TagService`）：
  - 网址校验：空值、空格 / 控制字符、超过 2000 字符、非 `http/https`（包括 `javascript:`、`file:`、`data:`、`ftp:` 等）拒绝；缺少协议时补 `https://` 后校验有主机名。不发起任何网络请求。
  - 标题可选，空白时使用网址域名；折叠空白，最长 200 字符。简介最长 4000 字符，可空。默认按创建时间倒序；支持标题、最近加入、最近修改、收藏优先、收藏过滤、标签 any / all、关键词（标题 / 网址 / 简介，LIKE 通配符已转义）组合。
  - 本地图标：通过系统文件选择器选图片；Pillow 校验、转 RGBA PNG 并缩到不超过 96×96，存到 `data\bookmark_icons\<随机>.png`；源文件限制 4 MB。换图标、移除图标、删除书签时清理旧图标副本；图标文件名只允许数据目录内的 basename。取消对话框不会创建数据库书签（选择图标时可能留下未被引用的图片副本，本阶段未做垃圾回收）。
  - `create_bookmark` / `update_bookmark` / `delete_bookmark` / `set_favorite` / `get_bookmark`；`update_bookmark` 保持收藏状态（除非显式传入），更新 `updated_at`；`set_favorite` 也更新 `updated_at`。
- `TagService` 扩展：`tags_for_bookmark`、`set_bookmark_tags`；`Tag.bookmark_count` 与 `usage_count = total_count + bookmark_count`；`TagMergeResult.moved_bookmark_links`。标签合并会转移并去重书签关联，删除标签会级联删除书签关联但书签本身保留；标签管理对话框的摘要、条目数、删除确认、合并说明与成功消息均计入书签使用。
- **收藏**：`LibraryService.set_favorite(item_id, favorite)` 写入 `favorite`，扫描 upsert 不更新该列，因此重扫不丢收藏；`list_items(..., favorites_only=True, sort=...)` 支持 `default`（分类 + 有效标题）、`title`、`recent`（`indexed_at` 倒序）、`modified`（`modified_ns` 倒序）、`size`（字节倒序、文件夹最后）和 `favorite_first`（收藏优先，其余保持默认顺序）。`bookmarks` 支持 `favorites_only` 与 `default / title / recent / modified / favorite_first`。非法 sort / tag_match 返回明确错误。待整理条目不能收藏，标签筛选和收藏筛选不作用于待整理。
- 主窗口界面：
  - 工具栏分拆：第一行保留搜索框、“管理目录”“扫描媒体库”（以及待整理的“整理记录”）；第二行独立**视图控制栏**只在实际馆藏 / 书签视图出现。
  - 素材库控制栏：标签筛选、批量标签、标签管理、只看收藏、排序下拉。书签控制栏：标签筛选、新建书签、删除书签、只看收藏、排序下拉。待整理隐藏整个控制栏与标签控件。
  - “只看收藏”为可切换按钮；排序下拉按视图提供合适选项（书签不提供文件大小）；切换视图时如果旧排序不适用（如书签没有 `size`）回退默认。活动标签筛选摘要条现在也在网站书签视图显示；可更改 / 清除。
  - 网站书签使用现有网格与详情：卡片优先显示导入的本地图标，否则显示“网站书签”渐变占位；详情显示图标、标题、状态“书签”、收藏按钮、编辑书签、打开网站、保存时间、网址、简介、标签；字段标题在书签下改为“保存时间 / 网址”并在切换回素材时恢复。收藏按钮为金色描边的星标按钮，切换后重新加载并保持当前选择。
  - 搜索框在书签视图启用，可按标题 / 网址 / 简介搜索；书签可收藏、只看收藏、按标签筛选、排序；素材库同样获得收藏与排序。新增 `sort.label` 等中文 / 英文文案。结果标签继续显示“共 N 个条目” / “找到 N 个条目”；收藏 / 标签筛选无结果有专用空态；书签无内容显示新空态（不再占位）。
  - “新建书签…” / “编辑书签…” 打开 `BookmarkDialog`：网址、标题、简介、图标选择与预览、分组标签复选框、内联错误；保存时创建或更新书签并在同一流程写入标签。“删除书签”对所选书签确认后只删除本机书签和关联；工具栏删除按钮随选择启用。主操作“打开网站”通过 `QDesktopServices.openUrl` 使用系统浏览器打开 http/https 链接（本阶段测试用替身，不实际打开浏览器），双击卡片同样打开。
- 测试覆盖（阶段 9 交付时）：**114 项测试全部通过**（阶段 9 新增 10 项：后端 4、界面 6），Ruff 检查与格式检查通过。新增覆盖：网址规范化 / 协议与字段校验、书签 CRUD / 搜索 / 标签 any-all / 收藏筛选 / 各排序 / 元数据计数与合并去重、本地图标规范化与清理、素材收藏过滤与排序 / 重扫保留收藏、书签视图列表 / 详情 / 收藏 / 打开网站调用 / 搜索、书签排序与标签筛选组合、新建 / 编辑 / 删除书签主窗口流程、书签对话框校验 / 图标选择与英文、素材收藏与排序控件等。
- 真实桌面验收（隔离 `.local\verify-home`；不打开外部网址）：
  - 先在数据层为合成图标（160×160 PNG）导入并创建 1 个合成书签“阶段 9 图标合成书签”，设 ASMR / 白髪标签与收藏；进入“网站书签”后卡片显示缩放后的本地图标，详情显示图标、标题、“书签”徽标、收藏按钮（★ 已收藏）、编辑书签、打开网站、保存于时间、网址、简介与分组标签，顶部控制栏显示“新建书签… / 删除书签 / 只看收藏 / 排序”。
  - 通过“新建书签…”实际创建“阶段 9 新建书签”：输入 `example.com/stage9-new`、标题、中文简介并勾选“耳かき”标签；创建后列表 2 个条目，网址自动补为 `https://example.com/stage9-new`，标签显示“情境 / 类型: 耳かき”。
  - 点击“☆ 收藏”后按钮变为“★ 已收藏”；点击“只看收藏”显示 2 个（此前已将新建书签收藏）；通过排序下拉键盘选择“标题”，列表顺序从新建 / 图标切换为图标 / 新建；打开标签筛选选择“耳かき”任一满足，仅剩新建书签（活动摘要“标签筛选（任一满足）：耳かき”）。
  - 点“编辑书签…”修改标题为“阶段 9 已编辑书签”、更新简介并追加 ASMR；保存后列表、详情标题与标签摘要立即更新为“特色 / 卖点: ASMR / 情境 / 类型: 耳かき”，当前筛选仍只显示该编辑后的书签。
  - 清除筛选并关闭只看收藏后，点“删除书签”出现确认（说明只删除 1 个网站书签与本机信息，不删文件夹 / 媒体 / 数据目录）；确认后剩 1 个书签（图标合成书签）；应用正常退出。核实书签图标文件位于 `.local\verify-home\data\bookmark_icons\`，未创建任何网站书签文件夹，未发出网页抓取或打开浏览器。
  - 最终重启确认：书签详情字段标题正确显示为“保存时间 / 网址”，素材库仍为“类型与大小 / 位置”；书签图标、收藏与 ASMR / 白髪标签保留。
- 范围说明：没有浏览器导入、在线标题 / favicon 抓取、网页归档、书签文件夹层级、批量书签编辑或云同步；没有收藏的独立侧栏入口（使用“只看收藏”）；标签筛选状态在视图间共享，书签与素材各自只匹配自身标签；待整理仍不参与标签 / 收藏 / 排序。阶段 10（打包与安装程序）随后完成，见下节。

### 打包、安装与自检（阶段 10，v1.0.0）

- **版本与数据库**：最终版本 **1.0.0**，SQLite **schema v8**（阶段 10 没有新增迁移；阶段 8 的 v7 标签表、阶段 9 的 v8 书签 / 收藏表沿用）。
- **打包工具**：PyInstaller 6.22.3（新增可选 `build` 依赖，不随运行时安装）生成 windowed one-dir；Inno Setup 7.1.1 生成每用户安装程序。构建 / 安装脚本、spec、入口都在 `packaging\`；详细前置条件、命令、产物与后续修改接口见 [docs/PACKAGING.md](PACKAGING.md)。
- **`packaging\build.ps1`**（PowerShell 执行策略限制时用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\packaging\build.ps1`）：
  - 读取包版本并校验 `.local\libmpv\libmpv-2.dll` SHA-256；PyInstaller 入口 `packaging\entry.py` → `media_library.app.main`，spec 收集 `locales\*.json` 到 `_internal\media_library\locales`、`hiddenimports=['mpv']`，采用 onedir / windowed。
  - 把 libmpv、`LICENSE.LGPL`、`build-details.md` 复制到 `dist\MediaLibrary\libmpv\`，复制 `THIRD_PARTY.md`，在 app 根写受管标记 `.media-library-install`。
  - 生成 `dist\MediaLibrary-<version>-portable.zip`（解压后 `app\MediaLibrary.exe` + README）并调用 Inno Setup 生成 `dist\installer\MediaLibrary-Setup-<version>.exe`。参数：`-SkipInstaller` / `-SkipPortable` / `-SkipLibmpvHashCheck` / `-InnoCompiler <path>`。
- **安装布局与安全**：安装到 `{app}\app`；`{app}\data`、`待整理` 与五个分类目录用 `uninsneveruninstall`，卸载不删数据。安装器（v1.0.0 时默认 `{localappdata}\Programs\MediaLibrary`；v1.1.0 起全新安装自动选择第一个非系统固定硬盘，见下节）、`PrivilegesRequired=lowest`，固定 AppId、升级沿用旧目录。目录选择页拒绝 UNC，并写删目录探针拒绝不可写目录；若目标已有 `app\` 却没有媒体库标记则拒绝，避免误删无关目录。升级只在 `ssInstall` 清理带我们标记的 `app\` 再复制新程序。未签名的 exe 可能触发 SmartScreen。
- **运行时可写检查**：`AppPaths.ensure_writable()` 在 `data\`、`logs\`、`covers\` 各写读并删除探针；启动失败时显示中英双语“无法写入运行数据目录”并退出。
- **自检接口**：`MediaLibrary.exe --self-check`（开发模式 `.\.venv\Scripts\python.exe -m media_library --self-check`）初始化并加载 libmpv 后退出，写入当前 home 的 `data\self-check.json`，退出码 0/1；报告含版本、frozen、schema、≥v8、中英文翻译、libmpv 路径 / mpv 版本、标签 / 书签数量与异常回溯。用于安装后 / CI 无窗口验收，也是后续诊断入口。
- **自动测试**：**116 项全部通过**（阶段 10 增加书签 / 标签同事务测试与 `--self-check` 测试；同时回归了 URL 协议边界与可写探针），Ruff 检查 / 格式检查通过。项目仍用 Qt offscreen 做窗口测试。
- **本机实际构建与验收（2026-12-15，隔离目录，不触碰真实媒体）**：
  - 最终产物：`dist\installer\MediaLibrary-Setup-1.0.0.exe`（78.5 MB）、`dist\MediaLibrary-1.0.0-portable.zip`（106.6 MB）、`dist\MediaLibrary\`（约 248 MB）。`_internal` 含 Qt `qwindows/qoffscreen` 等插件与 locales，`libmpv` 与许可文件随 app 携带。
  - 便携 zip 解压到 `.local\packaging-verify\portable-final`：`--self-check` 退出码 0（frozen、schema 8、mpv 1.0.8、libmpv 加载、中英文翻译均正常）；真实启动窗口标题“媒体库”、Responding=True；日志 1.0.0 / schema v8 / 5 roots / 0 errors，正常关闭退出码 0；打包内嵌界面阶段徽标为“阶段 10 · 打包与自检”。
  - `packaging\verify_install.ps1` 对最终安装器静默验证 **PASS**：全新安装到 `.local\install-verify` 后目录 / exe / libmpv / data / 分类完整，`--self-check`（frozen）正常；写入 data / 视频哨兵和 app 旧文件残留后，再次运行安装器：app 中的旧残留被清掉、data / 分类哨兵 SHA-256 不变；最后静默卸载：exe 被删除，data\library.db、self-check、哨兵与分类 / 待整理目录全部保留。详细输出与说明见 [docs/PACKAGING.md](PACKAGING.md)。
  - 安装器安全审阅后修复并回归：受管 app 标记避免误删无关 `app\` 目录；验收脚本在检测到已有正式安装时拒绝运行（避免覆盖注册表 / 快捷方式）；书签与标签同事务保存；URL 边界；书签标签批量查询；写入探针覆盖 data / logs / covers；安装器文件版本动态。
  - **已知限制**：CUA 对打包后的 `MediaLibrary.exe` 窗口句柄获取在 30–90 秒超时，因此未用 CUA 完成打包后 GUI 交互验收；已用 OS 进程窗口状态、日志与自检验证启动 / 退出 / libmpv。未在第二台干净电脑 / 无 Python 环境的虚拟机验证；未做代码签名、自动更新、GitHub Release；libmpv 的 LGPL 许可文本 / 替换库方式需正式公开分发前复核。

### 播放器与安装默认路径改进（v1.1.0）

- **版本与数据库**：版本 **1.1.0**，SQLite 仍为 **schema v8**（没有新迁移）；自动测试 **122 项**。
- **PotPlayer 风格播放器**：`PlayerDialog` 重写为深色紧凑布局：画面区占据左侧主体；底部 Seek 条（`SeekBar` 自绘）支持点击定位和拖动，拖动期间时间标签实时预览目标位置、松开后才执行绝对跳转；下方一排图标按钮为 播放/暂停、停止、上一个 / 下一个文件、后退 10 秒、前进 10 秒、重新播放，接着是时间、音量图标 + 音量滑条、播放列表开关和全屏按钮。右侧“播放列表”标题 + 文件数与自然排序的文件列表可折叠；底部“播放记录”保留本次会话、累计时长、最近播放（悬停可看计时规则说明）。原先的顶部标题横幅与蓝色卡片样式不再用于播放器；图片查看器 / 历史窗口继续使用原来的 `PLAYER_STYLE`。
- **播放器行为**：`SeekBar` 拖动时主定时器不会覆盖预览位置；点击进度条任意位置即可跳转。新增 `MpvEngine.volume` / `set_volume` / `muted` / `set_muted` / `toggle_mute`；音量 0–100，滑条调到非 0 会解除静音。快捷键：空格 播放/暂停，←/→ 后退/前进 10 秒（`SEEK_STEP_SECONDS = 10.0`），↑/↓ 音量 ±5，M 静音，S 停止，F 切换全屏，Esc 退出全屏 / 窗口模式关闭；双击画面切换全屏。全屏时隐藏播放列表并暂时禁用列表开关，控制栏 2.6 秒后自动隐藏，鼠标移动或快捷键操作时重新显示；退出全屏恢复原来的播放列表状态。停止会结束当前会话并写入记录，再按播放从头载入当前文件；切换文件 / 片尾 / 关闭的计时规则不变（暂停时间仍计入）。
- **安装器默认目录**：`DefaultDirName={code:GetDefaultInstallDir}`。`GetDefaultInstallDir` 按盘符 A→Z 寻找第一个不是系统盘（`{sd}`）且 `GetDriveTypeW = DRIVE_FIXED` 的固定硬盘，返回 `<盘>:\MediaLibrary`；可移动盘、光驱、网络盘被排除；只有一个系统盘时回退旧默认 `{localappdata}\Programs\MediaLibrary`。在本机探测得到 `D:\MediaLibrary`（C 是系统盘，D 是第一个非系统固定盘；E 不会被选中为默认）。`PrivilegesRequired=lowest` 以及 `UsePreviousAppDir=yes` 保持不变，已安装用户（当前位于 `C:\MediaLibrary` 的 v1.0.0）升级时继续使用原目录，不会搬到 D 盘。安装向导的目录页仍允许手动改路径。
- **验证**：完整 pytest 122 项、`ruff check .`、`ruff format --check .` 通过。真实 libmpv 冒烟：合成 8 秒 MP4 在桌面窗口中内嵌播放、绝对跳转、暂停、±10 秒、停止并写入会话均正常。打包后便携 `--self-check` 退出码 0（`app_version=1.1.0`、frozen、schema 8、libmpv 1.0.8）；正常启动窗口标题“媒体库”、Responding=True，关闭退出码 0。新产物 `dist\MediaLibrary-1.1.0-portable.zip`（106.6 MB）与 `dist\installer\MediaLibrary-Setup-1.1.0.exe`（78.5 MB）。因本机已安装正式 v1.0.0 且正在运行，`packaging\verify_install.ps1` 的防误改保护按设计会拒绝；本轮改用相同安装内容、仅 AppId / 显示名称不同的隔离验证安装器，对 `.local\install-verify-v110` 完成 安装→`--self-check`→重装 / 升级→静默卸载 并 **PASS**，且核对正式安装的卸载注册表项（1.0.0 @ `C:\MediaLibrary\`）、开始菜单分组、exe 与运行中进程均未被改动。验证细节与命令见 [docs/PACKAGING.md](PACKAGING.md)。
- **未包含**：DLsite 或其他来源的在线元数据抓取 / 封面下载仍未启用（仍为本地识别 RJ 编号 + 手动字段 + 可选来源链接）；本项目实际安装目录、真实媒体与已有玩家数据均未被本轮自动化改动。

### DLsite 新条目元数据（v1.2.0；v1.2.1 起改为手动触发）

> 本节记录 v1.2.0 的初始实现；其中“扫描后自动开始获取”已被下面的 v1.2.1 取代，解析 / 写入 / 节流规则继续有效。

- **版本 / 数据库**：版本 **1.2.0**；schema 升到 **v9**（`dlsite_metadata_genres`：在 `tags.kind` 的 CHECK 中加入 `dlsite_genres`；重建 `tags` 时先备份并恢复 `item_tags` / `bookmark_tags`，旧标签关联不丢）。自动测试 **140 项**。
- **请求方式（仿照 [Mysterken/DLsiteMetadata](https://github.com/Mysterken/DLsiteMetadata) v1.17）**：`DlsiteOnlineClient` 调用 DLsite 前端自身使用的 `GET https://www.dlsite.com/api/product/{site}/fetchProduct/{RJ}?product_id={RJ}&product_type=work&locale=ja_JP`。先用 `maniax` 站；若响应 `meta.code=400` 并在 `meta.correct.site_id` 指明正确站点则重试一次。请求带插件的浏览器 User-Agent 和非账号 Cookie `locale=ja_JP; loginchecked=1`（不读取 / 不使用浏览器 Cookie 或账号登录态）；不使用 Playwright，不解析游戏搜索页，不做插件里的 Nuxt 页面兜底。
- **触发范围（严格限制）**：`LibraryService.scan()` 现在在 `ScanReport.new_item_ids` 中返回**本次扫描首次插入**的条目 id；已有条目、文件缺失后恢复的旧行都不算新增。`MainWindow` 只把 `new_item_ids` 交给 `DlsiteMetadataSync.eligible_targets()`，再按以下条件过滤：
  1. 分类只允许 `games`、`anime`、`voice`（**视频 / 图片 / 书签 / 待整理永不查询**）；
  2. 条目 `title` 或 `name` 中恰好能提取**一个** `RJ` + 6–8 位编号（多个 RJ、没有 RJ、其他编号类型都不查询）；
  3. 条目还没有 `item_metadata_links` 绑定（避免覆盖用户已做的操作）。
  响应里的 `data.product_id` 必须与请求的 RJ 相同，否则拒绝写入。
- **节流与停止**：每个请求（含换站重试）之间至少间隔 **10 秒**（`DLSITE_MIN_INTERVAL_SECONDS = 10.0`，对应第三方保存的 robots 快照 `Crawl-delay: 10`），同步在后台 `QRunnable` 线程顺序执行、不阻塞界面；已存在的同名 RJ 结果不会因为再次扫描重复请求。遇到 HTTP 403 / 429 或 `meta.restriction.hiddenByCountry`、404 等停止 / 跳过；**403 / 429 会立刻停止整批剩余条目**，状态栏显示 `DLsite 元数据：更新 X 条，失败 Y 条（请求受限，已停止自动查询）`；网络超时 / 解析错误只记失败并继续下一个。关闭窗口会设置取消事件，等待中的节流会被唤醒退出。
- **写入内容**：
  - `work_name` → `title`（provider 来源元数据，手动标题仍优先）；`maker.maker_name`（缺失时回退 `creators` 中 `created_by` 的姓名）→ `creator`；`release_date`（Unix 时间戳按日本时间 UTC+9 取日期）→ `release_date`；`introductions`（文字块 / 图片说明 / 曲目列表，转成纯文本并截断到 6000 字符）→ `description`；`source_url` 指向作品页；`confidence=100`、`reason=dlsite_product_api`。
  - `genres[].genre_name` → 本机 `tags`（kind 为新增的 `dlsite_genres`，界面显示“DLsite 标签（元数据）”；已有同名标签直接复用而不改其 kind / 颜色；只写 `origin='metadata'` 关联，手动标签完全保留）。
  - `image_main.original_url` → 下载并校验（Pillow）后转 JPEG、最长边 ≤640，保存到 `data\covers\dlsite_<RJ>.jpg`；网格卡片居中裁切显示封面，右侧详情显示完整封面。缓存文件名由 `item_metadata_links` 的 provider + RJ 推导（`metadata/covers.py`），无需新列；封面下载失败不影响已写入的元数据。
- **对话框文案 / 兼容行为**：元数据对话框里的 DLsite 候选仍是本地识别（不在此处联网）；新增自动查询的条目若再点“绑定所选候选”，`MetadataService.apply_candidate()` 对“同 provider + 同编号且候选字段为空”的情况保留已抓取的 provider 字段（不会因空候选清掉在线数据）。
- **测试覆盖**：新增 `tests/test_dlsite_online.py`（离线 fixture 映射、JST 日期、标签/封面/简介、站点重试、403/404/429/地区限制、间隔、拒绝非 RJ / 错编号）、`tests/test_dlsite_sync.py`（新条目判定、分类 / 单 RJ 过滤、手动字段与手动标签保留、元数据标签与封面、限流停止、错编号、封面失败、空候选保留在线字段）、`tests/test_dlsite_ui.py`（真实主窗口启动扫描只对符合条件的 voice 条目调用假客户端并刷新封面与详情）、`tests/test_database.py`（v8→v9 标签表重建不丢条目 / 书签标签关联）。fixture 来自 MIT 的 Mysterken/DLsiteMetadata，离线使用，测试期间不访问 DLsite。
- **本机真实网络限制（诚实说明）**：本机直接请求 DLsite 的 `fetchProduct` 在 20 秒后超时（与阶段 6 记录的直连超时一致），没有拿到任何 HTTP 响应；因此无法在本机完成真实在线验证。功能实现 / 解析以插件 v1.17 录制响应 fixture 验证，界面 / 覆盖逻辑用合成客户端验证。若运行程序需要代理，设置系统代理或启动前设置 `HTTPS_PROXY` 环境变量（`urllib` 会读取），本版本未新增代理设置界面。
- **仍未包含**：其他来源（Steam / Bangumi / IGDB / TMDB）、按名称搜索、批量查询已有条目、手动“重新抓取”按钮、简介 HTML 富文本 / 图片内嵌、创作者声优 / 画师独立字段、Nuxt 页面兜底。

### 半自动 DLsite 元数据与进度条（v1.2.1；v1.2.2 起改用公开 API + 内代理）

- **版本**：**1.2.1**（小功能迭代只升修订号），schema 仍为 **v9**，无新迁移；自动测试 **142 项**。
- **取消自动获取**：扫描完成/启动时不再自动联网。检测到新条目后只在工具栏显示 `获取新媒体（N）` 计数，不点击就不会有请求；再次扫描也不会自动查询。
- **三个手动入口**：
  - **重新获取**：右侧详情徽标旁，仅当当前条目属于 `games` / `anime` / `voice` 且 `title`/`name` 恰好含一个 `RJ` + 6–8 位编号时显示；只查这一条，已获取过的也会重新获取。
  - **获取新媒体（N）**：工具栏。N = 所有符合上述分类 / 单 RJ 条件、且**还没有 DLsite provider 元数据字段**的条目（包括新入库、之前查询超时 / 失败未获取、仅做过本地编号绑定的条目）；点击后只按顺序获取这 N 条。
  - **全量获取（N）**：工具栏。N = 所有符合分类 / 单 RJ 条件的条目，无论是否已获取；点击后先弹确认（说明数量、10 秒请求间隔、会重新获取已有条目、手动字段 / 手动标签保留），确认后逐条获取。
- **获取进度**：所有获取动作（新 / 全量 / 单条重新获取）都在信息行下方显示 `正在获取：RJ…（已完成/总数）` 标签和青绿色进度条；后台线程逐条执行、完成 / 失败每条更新进度，结束后自动隐藏。获取期间三个按钮禁用；完成状态继续在扫描状态行显示“更新 X 条，失败 Y 条”；403 / 429 时立即停止并在状态行提示请求受限。关闭窗口会取消等待中的节流。
- **保留的规则**：仅 `games` / `anime` / `voice`、顶层条目 `title`/`name` 中恰好一个 RJ、不查视频 / 图片 / 书签 / 待整理；接口仍是插件 v1.17 的 `fetchProduct`（`locale=ja_JP`，站点自动重试一次），请求间隔 ≥10 秒、串行、无账号 Cookie、无 Nuxt 页面兜底；手动字段 / 手动标签 / 已有标签的 kind 与颜色不被覆盖；封面缓存失败不影响元数据。要重查已入库条目时用“重新获取”或“全量获取”，不要改文件 / 数据库。
- **测试**：新增 2 项（手动操作目标列表与强制重查、主窗口手动获取流程 / 进度面板 / 重查 / 全量 / 再扫描不联网），重写并拆分为 2 个 UI 测试；`tests/conftest.py` 仍默认禁用真实在线；fixture 与合成客户端验证，未新增真实网络请求。离屏截图证据：`.local\verification\stage13_v121_toolbar.png`、`stage13_v121_progress.png`、`stage13_v121_done.png`。
- **代理 / 网络**：本机系统代理（127.0.0.1:7890）现由 FlClashCore 监听，新 Python 进程经系统代理请求 `RJ01123467` 成功（1.35 秒返回标题 / 社团 / 发售日 / 标签 / 封面 URL / 简介）；运行中的旧进程曾在代理生效前启动而超时，完全退出重开后即可读取当前代理。若仍直连，`urllib` 支持 `HTTPS_PROXY`。

### 改用公开 DLsite 元数据 API 与内代理（v1.2.2）

- **版本**：**1.2.2**（patch）；schema 仍 v9，无迁移；自动测试 **142 项**。
- **为什么换路线**：用户机器上直连 DLsite 的 `fetchProduct` 出现 `WinError 10061 目标计算机积极拒绝` / 超时（最终用户日志 20:32–20:33），而浏览器可正常打开。之前尝试的 `urllib` 默认 opener 在进程启动时缓存代理配置；系统代理 127.0.0.1:7890 后来开启后旧进程仍走直连，导致失败。
- **新数据源**：`DlsiteOnlineClient.fetch_work(RJ)` 改为请求 `GET https://dlsite.null-base.com/v1/works/{RJ}`（只读公共元数据 API；先试默认 `maniax`，404 时再试 `?site=home`）。返回字段映射：`title` → 标题；`circle.name` → 作者 / 社团；`releaseDate` → 发售日；`description` → 简介（**接口提供的是较短的商品简介**，纯文本，最长 6000 字）；`genres` → DLsite 标签（仍写 `dlsite_genres` 元数据标签）；`images.main` → 封面 URL；`url` / `workType` 作来源链接与作品类型。`id` 必须与请求 RJ 一致，否则拒绝。
- **内代理 / 系统代理**：`DlsiteOnlineClient` 改为**每次请求重新读取系统代理**（`urllib.request.getproxies()`）并用显式 `ProxyHandler` + 独立 opener，不再依赖会缓存旧直连状态的全局 opener。也支持用环境变量 `MEDIA_LIBRARY_METADATA_PROXY=http://127.0.0.1:7890` 固定内代理（`none` / `direct` 关闭）。封面 `img.dlsite.jp` 下载走同一个代理感知 opener；请求头带浏览器 User-Agent，不发账号 Cookie。
- **保留**：v1.2.1 的全部按钮与语义（取消自动获取；“获取新媒体”“全量获取”“重新获取”；获取进度条；10 秒请求间隔；403/429 停止整批；仅 games/anime/voice 且单个 RJ；手动字段、手动标签保留）。新 API 的 429 也停止整批。
- **实测（本机）**：系统代理 `127.0.0.1:7890` 运行时，新客户端对用户的三个测试条目 **全部成功**：`RJ01123467`（0.45 秒，8 个标签，封面下载 236,442 字节 / 0.65 秒）、`RJ01124502`（0.70 秒，8 个标签）、`RJ315852`（0.88 秒，5 个标签）；三条都能拿到标题、社团、发售日、简介、标签与封面 URL。未再直接请求 DLsite 的 `fetchProduct`。
- **元数据对话框文案修复**：截图里“新增条目后台自动查询”已过时，改为“仅识别编号 / 链接（对话框不联网；请用主界面的获取按钮）”；候选说明与 intro 也改为提示使用主界面的“获取新媒体 / 重新获取 / 全量获取”。
- **测试**：重写 `tests/test_dlsite_online.py` 以测试归一化 API 响应映射、404 后 `site=home` 重试、403/429/503/非法 JSON、间隔、动态系统代理 / 显式内代理 / `none`、封面下载；旧 `fetchProduct` fixture 已删除。`tests/test_dlsite_sync.py`、`tests/test_dlsite_ui.py` 继续通过；全套 142 项，Ruff 通过。
- **限制**：`dlsite.null-base.com` 是社区个人运行的免费 API（非官方，无 SLA）；简介比旧插件版短，作者只有社团名（不提供声优 / 画师细分）。接口失效时应用会把该条记失败并在状态行显示，不会回退直连 DLsite（避免再触发连接拒绝 / 风控）。

### 版本号、Steam 风格外观与设置页面（v1.3.0）

> v1.3.1 更新：按用户要求，把 `设置` 按钮从主界面右上角移到左侧栏左下部分（本地优先提示卡下方、版本号上方），使用 `settingsSidebarButton` 样式；其余功能、主题与设置页内容不变，测试仍 144 项。

- **版本 / 测试**：**1.3.0**（minor：新增设置页面、两套主题与界面改版）；schema 仍 v9，无迁移；自动测试 **144 项**（新增设置页语言 / 主题切换与持久化、主题保存失败回滚、未知主题拒绝、设置存储 theme 往返等）。Ruff 通过。
- **界面内版本号**：`stage.badge` 与 `sidebar.stage` 不再写“阶段 10”：主界面眉标题改为 `v{version} · 本地优先的媒体馆藏`，侧栏底部改为 `版本 v{version}`（英文对应）。其他如 `hero.*`/`status.*` 中旧阶段文案不在主界面流程中，本次未改。
- **设置页面（Steam 风格）**：主界面右上角的语言下拉框移除，改成一个 **`设置`** 按钮；点击打开 `SettingsDialog`（`ui/settings_dialog.py`）。对话框布局仿 Steam 设置：左侧分类栏（当前“外观与语言”、底部版本号）、右侧标题 + 说明 + 两张设置卡片：
  - **界面语言**：下拉选择（简体中文 / English），选择后立即切换整个界面并保存 `config.json`；对话框自身会随语言实时重译。
  - **外观模式**：`默认模式`（明亮浅色）与 `黑暗模式`（Steam 风格深色）两张可切换选项卡，点击立即生效并保存。
- **主题系统**：`AppSettings` 新增 `theme: str = "default"`（`settings.py` 校验 `default` / `dark` 并随配置保存）；`theme.py` 保留原深色蒸汽风格样式为 `dark`，并通过同色相亮度反转生成完整的 `default` 浅色 QSS（`app` / `lab` / `player` / `metadata` 四套）；`style_for(kind, theme)`、`theme_color()`、`card_palette()`、`set_active_theme()` 供各界面使用。`MainWindow` 启动按 `settings.theme` 应用；`set_theme()` 写配置、调用 `setStyleSheet`、刷新网格代理绘制颜色与详情内联封面颜色。`LibraryCardDelegate` 的卡片 / 标题 / 元数据 / 离线状态颜色改为调色板；`bookmark_dialog`、`metadata_dialog`、`move_dialog`、`tag_manager_dialog`、`tag_picker_dialog`、`roots_dialog`、`image_viewer`、历史窗口都改为 `style_for(...)`（播放器仍保持 PotPlayer 风格不随主题变化）。
- **验证 / 截图**：离屏预览 `.local\verification\stage15_default_preview.png`（默认浅色）、`stage15_dark_preview.png`（黑暗）、`stage15_settings_preview.png`（设置页）已检查；`tests/test_window.py` 覆盖：初始版本号文案、通过设置页切换语言 / 主题并立即重译 + 重绘 + 写入 config.json、保存失败回滚、未知语言 / 主题拒绝。构建与安装验收见 [docs/PACKAGING.md](PACKAGING.md) v1.3.0 节。
- **说明**：`默认模式`按常见叫法实现为浅色界面，`黑暗模式`为深色 Steam 蓝灰风格；若之后希望默认保持当前深色、把“黑暗”改为更深配色，只需调整两套主题映射，不影响设置页与持久化。

### 元数据缓存、网络代理与错误冷却（v1.4.0）

- **版本 / 存储**：**1.4.0**（minor）；schema **v10** 新增 `metadata_cache(provider_id, provider_item_id, payload_json, fetched_at, last_error, error_code)` 表与 `fetched_at` 索引；设置 schemaVersion 升 **2**，新增 `proxy_mode`（`system` / `none` / `custom`）、`proxy_url`、`metadata_cache_ttl_days`（默认 30）；旧 v1 config 与 v9 数据自动兼容读取 / 迁移。测试 **156 passed**，Ruff 通过。
- **缓存**：`metadata/cache.py` 的 `DlsiteMetadataCache` 存储归一化后的作品 JSON（成功）与最近错误（`put_error` 不覆盖已有 payload）；`clear()` 清空缓存但不重置限流冷却。`DlsiteMetadataSync` 新增 `prefer_cache`：
  - 工具栏 **`获取新媒体（N）`** 用 `prefer_cache=True`：若缓存中的作品仍在 TTL（30 天）内，直接应用缓存、不向元数据 API 发请求；若已过期则照常联网，网络失败时回退到旧的缓存作品并记录错误（封面缺失时会尝试下载，失败不影响元数据）。
  - **`重新获取` / `全量获取（N）`** 仍联网刷新，不用缓存结果掩盖刷新失败。
  - 成功与失败写入 `metadata_cache`；设置页显示“缓存 X 条可用 · 失败 Y 条 · 共 Z 条”。
- **限流冷却**：元数据 API 返回 403/429 时，除停止当前队列外，把 `metadata_cooldown_until`（60 秒）与原因写入 `app_meta`；冷却期内再次点获取会直接跳过整批（界面沿用“请求受限，已停止自动查询”汇总），不会向 API 发新请求。过期后自动恢复；重启应用仍生效。
- **设置页「界面与网络」**：`SettingsDialog`（940×760）新增“网络与元数据”卡片：
  - 代理模式：`使用系统代理`、`不使用代理`、`自定义代理`；自定义地址支持 `127.0.0.1:7890` 自动补 `http://`，仅接受 HTTP/HTTPS 代理（不支持 SOCKS），保存前校验。
  - **`测试连接`**：用当前选择的代理发 1 次元数据 API 请求（`RJ01123467`），显示成功 / 失败原因；**`应用网络设置`**：校验并写入 config.json，同时热更新当前 `DlsiteOnlineClient`，无需重启。测试连接同步执行，最长约 8 秒，期间显示等待光标。
  - 缓存统计与 **`清除元数据缓存`** 按钮。环境变量 `MEDIA_LIBRARY_METADATA_PROXY` 仍存在时优先于设置页。
- **客户端**：`DlsiteOnlineClient` 新增 `proxy_mode` / `proxy_url`、`set_proxy()` 与一次性的 `check_connection()`；每次请求仍动态构建带 `ProxyHandler` 的 opener；`bootstrap` 把设置传入同步器。API 与封面请求都用所选代理。设置页 `网络与元数据` 卡片截图更新于 [docs/screenshots/settings.png](screenshots/settings.png)。
- **测试**：新增设置 v1→v2 默认值 / 代理校验 / 旧字段回退；客户端代理模式 / 环境变量优先级 / `set_proxy` / `check_connection`；缓存成功/错误存储与清空、新鲜缓存零请求、过期缓存网络失败回退、429 冷却持久化与 60 秒后恢复；设置页网络保存 / 无效地址 / 测试连接结果 / 主窗口持久化与热更新。共 **156 passed**。
- **仍待后续**：仍是单一 `dlsite.null-base.com` 来源；缓存只存元数据（不缓存封面二进制）；测试连接与获取都会请求元数据 API（手动触发）；其他元数据来源、Step 3 任务中心 / 主窗口解耦留待下一步。

### 任务中心、元数据控制器与失败任务重试（v1.4.1，Step 3 第一阶段）

- **版本 / 测试**：**1.4.1**（patch）；schema 仍 v10；本次不新增设置字段。测试 **160 passed**（新增 TaskCenter / MetadataController / PendingTaskStore 测试 4 项），Ruff 通过。
- **`tasks/center.py::TaskCenter`**：统一后台任务执行器，持有 `_ScanWorker` / `_MetadataWorker` 与信号；`start_scan()` 拒绝并发扫描、`start_metadata()` 拒绝并发元数据同步；`cancel_metadata()`、`metadata_active` / `scan_active`、`metadata_worker` 属性。扫描与元数据 worker 已从 `main_window.py` 迁出。
- **`ui/metadata_controller.py::MetadataController`**：接管 DLsite 同步状态（active / total / done / updated / failed / stop_reason / summary_visible / current_rj）、开始 / 取消 / 新条目 / 全量 / 单条目标解析、完成信号；`MainWindow` 仅保留按钮事件与进度条 / 标签刷新。
- **`tasks/pending.py::PendingTaskStore`**：把失败条目（item_id、RJ、分类、错误码、消息、failed_at）原子写入 `data/pending_tasks.json`；新一次同步按 touched item 合并（成功清除旧失败，跳过项保留），损坏文件安全返回空。
- **重试失败按钮**：工具栏新增 **`重试失败（N）`**，在存在持久化失败记录时显示；点击后以 `prefer_cache=False` 重试这些条目，成功后清除记录。重启应用后保留（由文件读取）。
- **验收**：`tests/test_tasks.py` 覆盖 pending 存储 / 合并 / 损坏、失败落盘后新控制器重试成功、TaskCenter 拒绝并发元数据任务与取消流程；`tests/test_dlsite_ui.py` 新增失败后“重试失败（1）→ 重试成功 → 按钮隐藏”的 UI 流程。全套 **160 passed**。
- **Step 3 尚未完成的部分**：`main_window.py` 现约 2180 行（从 2274 行减少约 90 行），尚未达到 `< 1200` 行目标；`ThemeManager` 与 `DetailPanel` / 游戏控制器等大块仍在主窗口，下一轮继续拆分。真实安装未触碰。

### 设置控制器与网络设置回滚（v1.4.2，Step 3 收尾）

- **版本 / 测试**：**1.4.2**（patch）；schema 仍 v10；测试 **161 passed**（新增 SettingsController 网络应用失败回滚测试），Ruff 通过。
- **`ui/settings_controller.py::SettingsController`**：集中处理界面语言、主题、网络代理设置的校验 / 持久化 / 应用；保存失败记录 `last_error_key`，由 MainWindow 弹原有警告；`set_language` 仍触发翻译器信号，`set_theme` 通过 `theme_changed` 让窗口刷新样式；`_settings` / `_settings_store` 在 MainWindow 保留只读 property 兼容现有测试与调用。
- **网络设置回滚**：`set_network_settings` 先保存新配置并应用到当前 client；如果应用失败，恢复旧配置、写回 config.json 并尽量把 client 恢复到旧设置，返回 `error.apply_network` 提示。避免“配置已变但运行状态没变”的半成功状态。
- **Step 3 收尾说明**：按用户 2026-12-15 的指示“不用太执着代码行数，只要程序简洁可读，鲁棒性和稳定性较好就可以”，不再以 `<1200` 行作为验收硬指标。实际已将 worker、元数据状态 / 重试、设置持久化与回滚迁出 MainWindow；剩余 UI 装配仍留在主窗口，`main_window.py` 约 2136 行。Step 3 视为完成，下一阶段进入 Step 4（自动化与播放体验：播放位置记忆、缩略图缓存、备份等）。

### 播放位置记忆与续播（v1.5.0，Step 4 第一项）

- **版本 / 存储**：**1.5.0**（minor）；schema **v11** 新增 `playback_positions(item_id PRIMARY KEY, media_relative_path, position_seconds, duration_seconds, updated_at)`，外键随条目删除级联；`AppContext.playback_positions` 由 `bootstrap` 构造。自检新增必需项 `schema_at_least_11`；测试 **166 passed**（新增 5 项），Ruff 通过。
- **位置服务**：`playback/positions.py::PlaybackPositions`（`get` / `save` 原子 upsert / `clear`）与 `is_resumable(position, duration)`：只有距开头 ≥3 秒且距结尾 ≥3 秒的位置才自动续播（太短或接近片尾不续播，避免“打开就结束”）。
- **`PlayerDialog` 续播行为**：
  - 打开条目时先读取位置：若保存的文件仍在文件列表中，**默认选中并加载上次播放的那个文件**；加载完成后自动 seek 到保存的位置，并记录日志。
  - 播放 / 暂停期间每约 2 秒及关闭 / 停止 / 切换文件时保存当前位置与时长（不保存到媒体文件，只写本地 SQLite）；到达片尾、接近结尾或已结束时清除记录。
  - **`重新播放`** 以及结束后按播放都会忽略续播并从该文件开头开始，并清除已保存位置；仍保留原有会话计时规则。
- **测试**：`tests/test_playback_positions.py` 覆盖位置边界、保存 / 截断 / upsert / 清空；`tests/test_media_dialogs.py` 新增：从上次文件与位置续播并在关闭时保存、接近片尾不续播、`重新播放` 忽略并清除位置、播放中 tick 保存与 EOF 清除。
- **Step 4 仍待后续**：可选文件监听 / 新媒体队列、封面缩略图缓存与大库基准、备份 / 恢复 / 导出、音轨 / 字幕 / 倍速 / A-B 循环。

### 数据库备份、元数据导出与恢复（v1.6.0，Step 4）

- **版本 / 测试**：**1.6.0**（minor）；schema 仍 v11（无新表）；测试 **170 passed**（新增 `tests/test_backup.py` 3 项 + 设置页存储按钮 UI 测试 1 项），Ruff 通过（107 个文件）。
- **`backup.py::BackupService`**（`AppContext.backup_service`）：
  - **数据库备份**：`backup_database()` 使用 SQLite `VACUUM INTO` 写入 `data/backups/library-YYYYMMDD-HHMMSS.db`（自动唯一命名），临时文件 + 原子替换，并对快照做 `PRAGMA integrity_check`、必需表与 schema 版本校验；不覆盖已有目标。
  - **元数据 JSON 导出**：`export_metadata()` 导出可读 JSON 到 `data/exports/metadata-*.json`，包含馆藏根 / 条目、元数据链接与字段、标签与关联、书签与关联、游戏目标、播放位置（不含 `metadata_cache`）；带格式版本与导出时间。
  - **从备份恢复**：`restore_database(source)` 先校验源文件完整性 / 必需表 / 不是未来 schema；自动先在 `data/backups` 创建 `library-pre-restore-*.db` 安全备份，再用 SQLite backup API 写回当前数据库并迁移到当前 schema（v11）。恢复期间不删除用户文件。
- **设置页“存储与备份”卡片**（设置对话框高度增至 860）：`立即备份数据库` / `导出元数据 JSON` / `从备份恢复…` 三个按钮；操作结果在卡片状态行显示完整路径；恢复前会弹确认框，完成后提示**关闭并重新打开应用**。截图更新于 [docs/screenshots/settings.png](screenshots/settings.png)。
- **测试**：备份一致性 / 唯一命名 / 恢复回滚与安全备份、导出 JSON 表内容、非法文件 / 非本应用 DB / 未来 schema 拒绝、已有目标不覆盖、设置页按钮 / 状态 / 恢复确认流程。共 **170 passed**。
- **Step 4 仍待后续**：可选文件监听与新媒体队列、封面缩略图缓存与大库基准、音轨 / 字幕 / 倍速 / A-B 循环。

### 封面缩略图缓存（v1.7.0，Step 4 性能项）

- **版本 / 测试**：**1.7.0**（minor）；schema 仍 v11；测试 **173 passed**（新增 `tests/test_thumbnails.py` 3 项 + 主窗口 delegate 绑定断言），Ruff 通过。
- **`thumbnails.py::ThumbnailCache`**：`get_or_create(source_path)` 惰性生成长边不超过 480×270 的 JPEG 缩略图，写到 `data/thumbs/<sha256[:32]>.jpg`；key 包含源文件解析路径、mtime_ns、文件大小、目标尺寸与缓存版本，所以封面重新下载或更换后自动失效；源缺失或损坏返回 `None`；写入使用临时文件 + `os.replace`；`clear()` 只清理缓存，不动原封面。`AppPaths.thumbs_dir` 纳入运行时目录创建与可写检查。
- **界面接入**：`AppContext.thumbnails` 由 `bootstrap` 创建；`MainWindow` 把 `context.thumbnails` 交给 `LibraryCardDelegate`；网格绘制优先读缩略图，缩略图失败 / 不可用时回退原始 `cover_path`。首次需要时才生成（惰性），不阻塞扫描；当前未加后台预取。
- **测试**：缩略图 JPEG / 尺寸 / 复用 / 源变化失效；缺失 / 损坏源；只清缓存不删其他文件；bootstrap 创建 `thumbs_dir` 并接线。共 **173 passed**。
- **Step 4 仍待后续**：后台缩略图预取与 1k / 10k 大库基准（尚未做）、可选文件监听 / 新媒体队列、音轨 / 字幕 / 倍速 / A-B 循环。

### 版本概要、软件功能与使用指南（v1.8.0）

- **版本 / 测试**：**1.8.0**（minor）；schema 仍 v11、settings schema 2。测试 **174 passed**（新增设置页版本概要 / 指南窗口 / 引导按钮测试 1 项、指南翻译完整性），Ruff 通过。
- **设置页“版本概要与使用指南”卡片**：显示当前版本与许可证（`版本 v{version} · GPL-3.0-only`）、功能概要（含 schema 版本、功能摘要）、`打开软件功能与使用指南` 按钮及说明。设置页右侧内容改为 `QScrollArea`（`settingsScroll`），不再受窗口高度限制；截图 `docs/screenshots/settings.png` 已更新。
- **`ui/guide_dialog.py::GuideDialog`**：可滚动、可选中文字的 Steam 风格使用指南，9 个章节：快速开始、馆藏浏览 / 搜索 / 筛选、播放 / 查看 / 续播、DLsite 元数据与网络、标签与网站书签、待整理与安全移动、备份 / 导出 / 恢复、设置入口、常见问题。所有文本走翻译表（中 / 英），切换语言后重译；截图 `.local/verification/stage24_guide_preview.png` 已检查。
- **已有内容同步**：指南涵盖代理设置、缓存 30 天、60 秒冷却、重试失败、备份恢复需重启、媒体不被自动改写等实际行为。

### 目录监视、后台缩略图预取与大库基准（v1.9.0，Step 4 收尾）

- **版本 / 测试**：**1.9.0**（minor）；schema 仍 v11；设置 schema **3** 新增 `watch_folders`（默认 `False`）；测试 **178 passed**（新增 watcher、设置开关、后台缩略图预取测试），Ruff 通过。
- **可选目录监视**：新增 `tasks/watcher.py::LibraryWatcher`（`QFileSystemWatcher` + 单次 3 秒 QTimer 防抖）：监视所有在线媒体根目录（`RootRecord.resolved_root`），目录发生新增 / 删除时 3 秒后发一次 `changed`；`MainWindow` 接收后调用 `_start_scan()`（仍不自动联网获取元数据，需点击“获取新媒体”）。每次扫描完成后刷新监视路径；窗口关闭停止。**默认关闭**，在设置 → 界面与网络勾选 `监视媒体目录变更（默认关闭）` 即时保存并生效。`SettingsController.set_watch_folders`；`AppSettings.watch_folders`；保存失败会恢复复选框并弹警告。损坏 / 不存在的根目录自动跳过（`is_dir` 过滤）。
- **后台缩略图预取**：`TaskCenter.prefetch_thumbnails(cache, paths)`（最多 200 个去重路径，`QThreadPool` 后台 `_ThumbnailPrefetchWorker` 逐个 `ThumbnailCache.get_or_create`，异常只记日志）；`MainWindow._reload_items` 设置模型后按当前可见条目前 200 个封面去重签名触发一次，同一签名不重复排任务。`ThumbnailCache` 的临时文件 + 原子替换保证并发安全。
- **1k / 10k 合成基准**：新增 `scripts/benchmark_large_library.py` 与 [docs/BENCHMARK.md](BENCHMARK.md)。本机 10,000 条 `list_items("videos")` 全量按标题排序 0.166 秒、搜索 `episode 9999` 0.014 秒；1,000 条分别约 0.022 秒 / 0.007 秒。仅为服务层 / SQLite 结果，不含 Qt 绘制 / 磁盘 I/O；`list_items` 无分页。
- **指南**：`guide.settings.body` 增加目录监视说明（默认关闭，防抖 3 秒，不自动联网）。
- **说明**：Step 4 仍未全部完成——播放器音轨 / 字幕 / 倍速 / A-B 循环尚未做，自检优化也未做；本轮完成 Step 4 的目录监视 / 后台预取 / 大库基准三项。

### 播放器选项与自检增强（v1.10.0，Step 4 完成）

- **版本 / 测试**：**1.10.0**（minor）；schema 仍 v11、settings schema 3。测试 **179 passed**（新增播放器选项测试），Ruff 通过。
- **播放器选项（右侧栏）**：
  - **音轨 / 字幕**：读取 `MpvEngine.tracks`，在两个下拉框列出音频轨道与字幕轨道（字幕含“关闭”）；选择后通过 `MpvEngine.set_track(kind, id)` 设置 `aid` / `sid` 属性（python-mpv 属性赋值，不用不存在的 `set_property` 命令）。
  - **倍速**：`_cycle_speed()` 在 0.5 / 0.75 / 1.0 / 1.25 / 1.5 / 1.75 / 2.0 间循环，调用 `MpvEngine.set_speed()`（写 mpv `speed` 属性，限制 0.25–4.0），按钮显示当前倍率。
  - **A-B 循环**：设置 A / B / 清除三个按钮；`MpvEngine.set_ab_loop(a, b)` 写 `ab-loop-a/b` 属性，`clear_ab_loop()` 写 `no`；B 必须晚于 A 至少 0.5 秒；未设 A 先设 B 时提示；切换文件 / 停止时清除循环。状态行显示“已设 A… / 循环 A–B / 未设置”。
  - 新增 QSS：`QFrame#playbackOptions`、`QComboBox#playerCombo`、`QPushButton#playerOptionButton`、`QLabel#abLoopLabel`；新增 `player.options` 等翻译（中 / 英）。
  - `MpvEngine` 新增 `speed` 属性、`set_speed`、`set_track`、`set_ab_loop`、`clear_ab_loop`；用真实 libmpv 做了速度 / 循环属性 smoke test；测试中 FakeEngine 支持对应方法。
- **自检优化（report_version 2）**：`--self-check` 现在在原有版本 / schema / 翻译 / libmpv 基础上新增：
  - `database_integrity_ok`（PRAGMA integrity_check == ok）、`library_items`、`metadata_cache_entries`；
  - `translations_complete`（中英 key 完全一致且非空）+ `translation_key_count`；
  - `settings_schema`（3）、`settings_language`、`settings_theme`、`watch_folders`；
  - `data_writable`、`thumbs_dir_ready`、`pending_tasks_readable`、`pending_metadata_failures`；
  - `report_version`、`python_version`、`platform`；`ok` 需同时满足 schema≥11、DB 完整性、翻译完整、libmpv 找到并加载、数据可写、thumbs 就绪。
- **Step 4 完成**：播放续播、备份 / 导出 / 恢复、缩略图缓存、目录监视、后台预取与基准、播放器音轨 / 字幕 / 倍速 / A-B 循环均已完成；自检优化也完成。

### 工业机能风 UI 重构（v1.11.0）

设计参考：`hhikr/endfield-ui-skill`（终末地风味 UI 设计规则、token 与示例，未使用其游戏素材）与 `Yhmx6/YHMX`（开源个人终端的深色终端 / 黄黑工业风）；只借鉴结构与视觉语言，不复制站点代码、图片、模型、标志或游戏官方素材。字体 Saira（SIL OFL 1.1）来自该 skill 仓库的 Flutter 模板，许可证随包附带（见 `docs/THIRD_PARTY.md`）。

**变体卡**：类型 = 控制台 + 阅读混合的桌面馆藏工具；纸色 `#F4F4F2`（默认）/ `#191919`（黑暗）；强调色 `#FFFA00` 只用于当前项 / 主操作 / 提醒；切角 = 0（Qt 桌面用直角 + 细线语言；按钮为方形块）；底纹 = 侧栏命令栏 + 三色条（仅页顶）；密度 = 桌面紧凑；动效 = 保守，仅状态切换。

- **颜色系统**：`ui/endfield.py` 新增 token：`paper` / `panel` / `ink` / `ink2` / `rule` / `chip` / `signal` / `on_signal` / `trace` / `danger` / 命令栏常量；默认浅色以 `#F4F4F2` 纸面、`#161616` 墨字、白色面板、`#FFFA00` 单一荧光黄；黑暗主题为 `#191919` / `#222222` / `#EDEDED`，不是简单反色。红色仅保留给删除。
- **主窗口**：侧栏改为深色命令栏（两套主题都一样），当前导航项为整块黄底墨字；品牌标改为黄色方块 + 墨色播放三角；页顶新增 3px 三色条；页面标题左侧 8px 黄块；页眉副本改为 `// 媒体馆藏 | v…`（英文 `// MEDIA LIBRARY | v…`）。工具按钮、搜索框、下拉框、收藏、进度条、详情面板全部改为零圆角、细线、纸张 / 面板配色，主按钮黄底墨字、次按钮灰块墨字，悬停变黄。
- **卡片网格**：`LibraryCardDelegate` 重绘：直角封面、无渐变 / 圆形装饰、占位封面为灰块 + `// 分类`；选中卡片整块黄底墨字；元数据行改为真实序号 `No.001 / 分类`；离线 / 缺失角标为黄块或灰块 + 墨字（不用红色）。缩略图缓存与预取继续生效。
- **字体**：打包 Saira（`assets/fonts/Saira.ttf` + `Saira-OFL.txt`，43 万字节）到源码和 PyInstaller spec；`apply_app_style` 用 `QFontDatabase.addApplicationFont` 注册，界面字体链为 `Saira → Segoe UI → Microsoft YaHei UI`。`LanguageComboBox` 手绘箭头改用主题 ink 色。数字 / 编号自动使用 Saira 的几何数字外观。
- **设置 / 指南 / 对话框**：`style_for` 在所有 app / lab / player / metadata 样式之后追加 `endfield_override(theme, player=…)`；设置页侧栏为深色命令栏、设置卡片为白 / 深面板直角细线；主题选择块选中为黄；`aboutVersionLabel` 左侧黄条；指南章节标题细线分隔。元数据 / 标签 / 移动 / 书签 / 根目录对话框的主要背景、输入框、列表与按钮也由追加样式统一为纸墨配色。设置页文案去掉 Steam 字样，改为“浅色工业风 / 深色终端界面”。
- **播放器**：在原有 PotPlayer 式深色播放器样式后追加 `Endfield dark terminal` 覆盖（`#191919` / `#222222` / `#161616` 命令栏、黄底选中列表项、黄滑杆、黄 hover 选项按钮），保留播放器操作布局与快捷键。
- **截图**：默认浅色 / 黑暗主界面、设置页、使用指南均已离屏渲染并检查；`docs/screenshots/{default-light,dark,settings,guide}.png` 更新。无游戏官方素材进入仓库；Saira 字体及其 OFL 许可证保存于 `src/media_library/assets/fonts/`。
- **测试**：新增 `tests/test_endfield_theme.py`（色板 / 卡片调色板 / QSS 覆盖 / Saira 字体与 OFL 检查）；全套 **182 passed**，Ruff 通过。

### 自绘控件层：从 QSS 走向 QPainter（v1.12.0）

针对“更美观、更有设计感”的要求，主窗口与设置页的关键表面不再只靠 QSS 配色：新增 `ui/endfield_widgets.py`，使用 `QPainter` 直接绘制切角、编号、纹理与状态。QSS 继续保留作为输入框、下拉框、列表、复杂对话框与旧控件的兼容基础；可继续逐步替换。

- **`ChamferButton`**：`QPushButton` 子类，主窗口和设置 / 指南中的按钮全部改用它；按 `objectName` 自动选择样式：
  - 导航：深色命令栏内显示两位编号（`00` 等）+ 中文标签 + 选中时黄色切角块 + 右侧 chevron；`CFG` 设置入口与 `UI` 设置导航同样自绘。
  - 主按钮：默认墨底纸字；悬停 / 按下变为黄底墨字或反色；次按钮灰底墨字 → 悬停黄；主题选择块选中黄底；禁用降为灰 / 次级墨；都有右下切角与键盘焦点虚线框。无 QSS 背景 / 边框，因此消除样式表不能画切角的问题。
- **`CommandRail`**：侧栏 QFrame 子类；直接绘制深色命令栏背景、右侧细线、底部克制的 45° 斜线纹。
- **`TechBackdrop`**：主内容区背景；纸面 + 右上角开放等高线曲线（墨 9% 左右）+ 左下短斜线块；跟随当前主题切换。
- **`CornerPanel`**：详情面板与设置卡片改为自绘切角面板（白色 / 深色 panel、1px rule、右下切角；详情顶部 5px 墨色页签线），取代原 QSS 圆角 / 阴影卡片。
- **卡片 delegate**：选中 / 悬停卡片也改为右下切角 + 细边；选中黄底墨字，hover 亮边。
- 主题修复：`endfield_tokens()` 在省略 theme 时动态读取 `theme.active_theme()`，确保切角按钮 / 背景 / 面板在切换默认 / 黑暗主题后使用正确 token。
- **测试**：新增 `tests/test_endfield_theme.py` 第 4 项：`ChamferButton` 离屏渲染确认右下切角透明、主体不为空；全套 **183 passed**，Ruff 通过（117 文件）。截图：`docs/screenshots/{default-light,dark,settings,guide}.png` 更新。

### 全量自绘 + 多来源元数据（v1.13.0）

- **QSS 彻底移除**：删除 `theme.py` 中全部颜色 / 控件样式表、`endfield.py` 的 override 模板，以及所有 UI 文件和 `playback/lab.py` 的 `setStyleSheet` 调用；`style_for` 移除。`theme.py` 只负责激活主题、Saira 字体、palette 与卡片颜色；测试 `test_source_tree_has_no_qt_stylesheets` 检查 `setStyleSheet( / style_for( / QStyleSheetStyle` 不再出现在 `src/media_library`。
- **`EndfieldStyle(QProxyStyle)`**（`ui/endfield_style.py`）：以 Fusion 为兜底，用 QPainter 绘制按钮、复选框 / 单选、输入面板、列表项选中 / hover、进度条、滚动条、滑块、下拉框、ToolButton、焦点框；`sizeFromContents` 负责高度 / 宽度基线。`endfield_palette(theme)` 生成完整浅色 / 深色 QPalette；`endfieldTheme` 窗口属性让播放器强制使用深色 token / palette。
- **`endfield_polish.py`**：程序化设置标签尺寸 / 粗细 / 语义色（标题、次要、错误）、行编辑 / 文本编辑器 / 下拉 / 列表字体与 palette；`set_text_tone()` 取代旧的彩色 error label 内联样式；命令栏内标签用 command 色而不再用主纸墨色；详情滚动区使用 panel 底色，其余滚动区为纸色。主题切换时重跑 polish。
- **自绘扩展**：所有弹窗按钮统一使用 `ChamferButton`；`MainWindow` / `SettingsDialog` / `GuideDialog` 标题用 `AccentTitle`（黄块）；状态标签用 `BadgeLabel`（自绘黄 / 灰状态块，替代动态属性 QSS）；详情封面用 `CoverLabel`；侧栏提示卡用 `RailNote`；游戏历史 / 图片查看器等窗口不再套 QSS，使用同一 Endfield palette；播放器 `PlayerDialog` 强制深色 palette，使用 `ThemedFrame`（控制栏 / 列表 / 页脚 / 选项）、`VideoSurface`、`BadgeLabel`、`ChamferButton`、QPainter 滑块与滚动条。
- **实际预览**：默认浅色 / 黑暗主窗口、浅色 / 黑暗设置、使用指南、元数据、标签、书签、根目录、标签管理及播放器均已离屏渲染检查；发现并修复 `LanguageComboBox` 双箭头、菜单 / 对话框按钮文字被截断、命令栏标题在浅色主题不可见、播放器切主题 token 等问题。截图文件见 `docs/screenshots/`。
- **多来源元数据**：见 [docs/METADATA_SOURCES.md](METADATA_SOURCES.md)。实现 `metadata/online_sources.py`（`SteamProvider` / `BangumiProvider` / `VndbProvider` / `TmdbProvider`）与 `online_registry()`；`app.py` 使用它并按需读取当前代理设置。元数据对话框新增来源下拉与后台线程查询；`MetadataQuery` 新增 `language`；`MetadataMatcher.search` 新增 `provider_ids` / `strict` 参数。DLsite 本地识别仍为默认、不自动联网；所有在线结果必须手动确认绑定，手动字段优先。
- **边界**：Steam 仅按名称 / 关键词搜索馆藏匹配，不导入 / 扫描本地 Steam 库（按用户选择）；不登录、不使用 cookie；Bangumi 用公开搜索 + v0 subject 详情；VNDB 用 Kana API v2；TMDB 只有设置 `MEDIA_LIBRARY_TMDB_API_KEY` 或 `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 后才启用。没有新增自动批量抓取。
- **测试**：`tests/test_online_metadata.py` 覆盖四个 provider 的映射、缓存、错误、注册表、可选 TMDB 与后台搜索 / 确认绑定 UI；全套 **193 passed**，Ruff 通过（122 文件）。

### 依赖安全更新（v1.15.3）

- 依 Dependabot 安全告警，将运行时依赖 `Pillow` 从 `12.3.0` 升级到 `13.0.0`；GitHub 报告的 43 条 Pillow 告警（5 critical / 24 high / 14 medium）均标记在 13.0.0 修复。全量 **233 passed**（含 `pytest -W error`）在 Pillow 13.0.0 下通过。
- 版本 `1.15.2` 的公开 Release 仍保留作历史；其 Pillow 12.3.0 产物不建议继续使用，请使用 `v1.15.3` 的安装器 / 便携包。其余代码与文档变更同 v1.15.2。
- 产物 `dist\MediaLibrary-1.15.3-portable.zip` / `dist\installer\MediaLibrary-Setup-1.15.3.exe`，SHA-256 见 [docs/PACKAGING.md](PACKAGING.md) 的 v1.15.3 摘要。

### 全仓精简与健壮性复查（v1.15.2）

- **元数据对话框**：单条「全部在线来源」部分来源失败但有候选时不再清空候选：保留可绑定候选，并在状态区显示失败的来源与原因；全部失败时显示正确来源名（不再暴露内部 token）。新增中英文 `metadata.search.partial`。
- **图片查看器**：长相对路径改用 CJK-aware 的 `paint_kit.elide_middle()`（保留首尾与文件名，宽度不超过 440px）；tooltip 仍显示完整路径。
- **健壮性**：容忍 `view_state.tag_match` 的畸形 list / dict；备份显式目标自动创建父目录；缩略图与书签图标捕获 `DecompressionBombError`；DLsite 数字时间戳（JST）正确解析；封面下载 403 / 429 会停止队列、记录失败并进入冷却；批量元数据匹配运行中禁止绑定 / 重查；标签编辑器通过事务化 `TagService.save_tag()` 保存标签与别名，失败回滚不留半成品；取消书签对话框或更换图标会清理尚未保存的图标文件。
- **精简**：清理无引用符号与只写属性；合并 3 处原子 JSON 写入到 `json_store.write_json_atomic`；合并元数据匹配器、标签子树与设置页校验的重复实现；测试 sqlite 连接改为显式关闭（`-W error` 下无 `ResourceWarning`）。
- **验证 / 产物**：**233 passed**（`pytest -W error` 同样通过）；Ruff check / format、compileall 通过；便携包与安装器产物及 SHA-256 见 [docs/PACKAGING.md](PACKAGING.md) 的 v1.15.2 摘要。

### 下拉菜单与桌面快捷方式图标修复（v1.15.1）

- **下拉无法选择**：排序下拉、设置 → 界面语言，以及其它使用 `QComboBox` / `QMenu` 弹窗的选项行异常巨大。根因是 `EndfieldStyle.sizeFromContents` 对未处理的内容类型（QComboBox 弹出列表 / QMenu 使用的 `CT_MenuItem`）没有回退到 Fusion 基线，直接返回了调用方传入的 640×480 占位尺寸，导致每个选项变成 640×480、几乎无法点击。现在未处理类型委托 `baseStyle().sizeFromContents(...)`；新增菜单项高度与真实 `QComboBox` 弹出列表项高度的回归测试，并已验证弹出列表可用键盘选择。
- **桌面 / 开始菜单快捷方式图标**：安装器现在把 `catgirl_icon_rounded_dark.ico` 复制为 `{app}\MediaLibrary.ico`；`[Icons]` 的开始菜单与桌面快捷方式都显式设置 `IconFilename: "{app}\MediaLibrary.ico"; IconIndex: 0`，不再依赖默认 `,0`（目标 exe 图标缓存）。隔离安装器验证了新快捷方式的 `IconLocation` 指向该 ICO，提取的图标为猫娘。
- **验证 / 产物**：**227 passed**；v1.15.1 便携自检 exit 0（version 1.15.1 / schema 12 / settings 5 / ok=true），offscreen GUI smoke alive/responding，隔离身份安装→自检→升级→卸载 PASS；产物 `MediaLibrary-Setup-1.15.1.exe` / `MediaLibrary-1.15.1-portable.zip`，SHA-256 见 [docs/PACKAGING.md](PACKAGING.md) 的 v1.15.1 摘要。

### 在线元数据来源设置与公开准备（v1.15.0）

- **设置 → 在线元数据来源**：四个开关（Steam / Bangumi / VNDB / TMDB）可单独启用或停用；TMDB 可填写 API Key（v3）或 Read Access Token（v4），输入框默认以密码形式显示并可切换「显示密钥」。设置保存在 `data/config.json`（明文；不写入日志、不进入仓库），保存后立即影响单条「元数据…」、批量「批量匹配元数据…」与「全部在线来源」；被停用的来源不会出现在来源下拉，也不参与查询。环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 优先于界面保存的值；IGDB 仍为未实现的占位。
- **Provider 行为**：`OnlineMetadataProvider.source_enabled` 动态读取设置；`ProviderStatus.state` 新增 `disabled`；TMDB 的 v4 Read Access Token 使用 Bearer 请求头，v3 Key 才放入查询参数。传输错误消息不再回显请求 URL 或原始异常文本（避免 TMDB `api_key` 进入日志 / 错误提示）。
- **设置兼容性**：设置 schema 升到 **v5**（新增 `online_metadata_sources` 与 `tmdb_api_key`）；旧配置自动默认四个来源均启用、无 API Key。
- **公开准备**：补齐设置页 / 指南 / About 文案，移除“私有测试版”提示；更新贡献指南，新增安全策略与公开仓库审计报告；补齐打包数据 `assets/branding/*` 与 `[project.urls]`；清理文档中的个人绝对路径与内部发布说明。随后经用户批准完成 **Git 历史重写脱敏**：移除全部 `docs/HANDOFF*.md`，用 `git filter-repo` 替换历史中的本地路径、Windows 用户名与私有发布措辞，并强推重写后的 `main` 与所有 tags（详见 [docs/PUBLIC_RELEASE_AUDIT.md](PUBLIC_RELEASE_AUDIT.md)）。
- **测试**：新增来源开关、API Key 持久化 / 校验、provider 动态启用 / TMDB 凭据 / 日志脱敏、设置页与元数据对话框 / 注册表集成测试；完整测试结果与构建哈希见 [docs/PACKAGING.md](PACKAGING.md) 的 v1.15.0 摘要。

### 空状态换行修复（v1.14.1）

- **问题**：空分类 / 空书签等空状态的说明文字（以及“已配置的目录”长路径）在窄窗口中只显示到一半，如“不下载网页正…”被切掉。原因是说明/路径标签通过带 `AlignHCenter` 的布局项加入，Qt 对带对齐的项不按 `heightForWidth` 分配高度：`QLabel` 自动换行后高度未随文本更新，宽度也停留在较小的 `sizeHint`。
- **修复**：`MainWindow._fit_empty_state_text()` 按空状态卡片可用宽度给说明文字（上限 580）和目录文字（上限 600）设置明确宽度并 `adjustSize()`；在切换分类/刷新空状态和窗口 `resizeEvent` 时重新计算。说明文字与目录路径现在完整显示，窗口放大后按上限 580px 换行。
- **测试**：新增 `tests/test_empty_state_layout.py`，覆盖空书签、空图片目录、长说明与放大窗口后的宽高；**220 passed**；Ruff check / format 通过。
- **产物**：`dist\MediaLibrary-1.14.1-portable.zip`（113,717,247 B，SHA-256 `8223D931F89F67537A647262624B808FB1DFBB8AF0ACAF6B748A4BDF9EA33C49`）、`dist\installer\MediaLibrary-Setup-1.14.1.exe`（84,396,029 B，SHA-256 `9B82764C77C41E8ABFD8455FBBB19966781B734560F5E957C07DA60CE0AB0CF3`）；便携自检 exit 0（1.14.1）；隔离身份安装→自检→升级→卸载 PASS；旧 1.14.0 dist 已删。
- **说明**：除 DLsite 外的元数据来源入口不变：先选中媒体条目，在右侧详情点「元数据…」→「搜索来源」下拉可选 Steam / Bangumi / VNDB / 全部在线（TMDB 配置环境变量后出现）；批量入口是顶部元数据条的「批量匹配元数据…」。详见下方 v1.14.0 节。

### 猫娘 Logo、元数据工作流、搜索筛选与标签评分（v1.14.0）

- **猫娘 Logo**：`assets/branding/catgirl_icon_rounded_dark.ico` 用于 exe 内嵌 / 安装器 / 卸载项 / 任务栏与窗口图标；`catgirl_icon_transparent.png` 用于左上角 48×48 BrandMark（不裁切）。素材由项目所有者 **迅猛攀登**（GitHub: RapidClimb）提供，用 Google Gemini 生成；来源记录于 `assets/branding/README.md` 与 `docs/THIRD_PARTY.md`。PyInstaller spec 打包素材并设置 `icon=`；Inno Setup 设置 `SetupIconFile`；「创建桌面快捷方式」改为默认勾选。侧栏顺序调整：网站书签 (`06`) 与待整理 (`07`) 对调。
- **元数据工作流**：新增 `metadata_batch_dialog.py` 批量多源匹配（最多 30 条；后台逐条查询；候选对比；逐条手动绑定；失败/部分失败分别提示）；`online_cache.py` 将在线候选缓存持久化到 `online_metadata_cache`（7 天 TTL；设置页可查看/清除，独立于 DLsite 缓存）；元数据字段新增 `artists`（画师）与 `voice_actors`（声优），手动编辑 / 筛选 / 搜索 / 详情摘要 / 导出 / 健康度同步支持；候选可携带封面 URL，绑定后由 provider 下载并转换为最长边 640 的 JPEG 存入 `data/covers`（失败不影响绑定）；新增 `metadata_health.py` + 资料体检对话框（缺封面 / 作者 / 简介 / 标签 / 未绑定来源 / 发售日）。`MetadataMatcher.search_partial()` 汇总各来源错误，全部在线且全部失败时显示错误而不是空结果。仍坚持手动确认、不登录、不读 cookie、不自动批量抓取。
- **搜索与筛选**：SQLite FTS5 trigram 全文索引 `library_search` 覆盖标题 / 文件名 / 生效元数据 / 标签与别名 / 书签字段；3 个字符及以上走 FTS，短查询与 FTS 故障自动回退 LIKE；索引可自动重建。搜索范围与元数据手动优先语义保持一致。高级筛选（最低评分、发售年份范围、作者/社团、画师、声优、可用状态）与标签 any/all 可组合；新增评分排序（高→低、低→高）。`saved_filters` 保存命名筛选方案（智能收藏夹），界面「方案 ▾」菜单可保存 / 应用 / 删除；视图状态（分类、排序、收藏/标签/高级筛选）写入设置并在重启后恢复（不保存搜索词）。
- **标签升级**：`tags.parent_id` 单父标签树（同一 kind 内；防止自引用与环路；父标签筛选自动包含后代；any=任一所选标签子树，all=每个所选标签至少命中其子树中的一个；类型变更有子/父级约束）；`tag_aliases` 多个别名（全局唯一、不能与标签名冲突、可搜索）；合并转移关联/别名/子标签并防环；删除父标签仅解除子标签的父级。标签编辑、管理列表、选择/筛选对话框按树缩进显示并展示别名。
- **评分**：仅媒体条目支持 0–5 星整数（书签不参与）；详情面板自绘键盘可操作的 `StarRating`；支持筛选「评分 ≥ N」及排序；`LibraryService.set_rating`。
- **迁移 / 兼容**：数据库 schema **v12**（重建 `item_metadata_fields` CHECK 以接受新字段；新增 rating、标签父级/别名、saved_filters、online_metadata_cache、library_search）；设置 schema **v4**（view_state）；自检新增 `schema_at_least_12`，更新 settings schema 4。v3 设置 / v11 数据库自动升级。
- **修复**：CJK 回退字体度量导致的 QRadioButton / QCheckBox / QComboBox / ChamferButton 文本截断与叠印（共享 `paint_kit.text_width` 估算宽字符并用于自绘控件尺寸 / 省略）；响应式遥测数字字号；选择保存筛选方案时视图状态同步。
- **验证**：**219 passed**；Ruff check / format 通过；离屏预览主界面（浅/深、英文窄屏、125% 缩放）、标签筛选（分级树 + 高级筛选）、标签编辑、批量匹配、资料体检、设置页（在线缓存）、播放器等。新截图见 `docs/screenshots/`（含 `filter.png`、`metadata-batch.png`、`metadata-health.png`）。
- **构建**：`dist\MediaLibrary-1.14.0-portable.zip` 与 `dist\installer\MediaLibrary-Setup-1.14.0.exe`；便携自检 exit 0（version 1.14.0 / schema 12 / settings 4 / ok）；隔离身份安装→自检→升级→卸载 PASS（见 `docs/PACKAGING.md` v1.14.0 实测摘要）。

### 播放验证窗口（阶段 2）

```powershell
Set-Location C:\path\to\media-library
.\.venv\Scripts\python.exe -m media_library.playback.lab
```

- 启动后会自动用低音量播放合成视频 + SRT 字幕；右侧可切换 `视频 + SRT`、`视频 + ASS 样式字幕`、`音声 · MP3`、`音声 · FLAC`。
- 底部可播放/暂停、后退/前进 2 秒、重新播放；窗口会显示 libmpv 实际解码出的视频/音轨/外挂字幕轨道和日志。
- 所有音视频与字幕都由 `media_library.playback.sample_media` 在本机合成，保存在 `.local\validation-media\`；不会读取个人媒体。可运行 `.\.venv\Scripts\python.exe -m media_library.playback.sample_media --overwrite` 重新生成。
- libmpv 运行库位于 `.local\libmpv\libmpv-2.dll`，体积较大且属于第三方二进制，**不提交 Git**。在本机已经安装并验证；在另一台电脑重克隆后，需要按 [docs/THIRD_PARTY.md](THIRD_PARTY.md) 重新取得并校验运行库，或设置 `MEDIA_LIBRARY_LIBMPV_DIR` 指向包含该 DLL 的目录。
- 播放内核版本：libmpv `v0.42.0-dev-g97f1d5071`（LGPL 构建）+ python-mpv `1.0.8`。正式馆藏的播放器和计时已在阶段 4 接入；这个独立实验室窗口继续保留用于播放内核排查。

### 本机虚拟环境说明

Windows 10/11 x64 建议使用 Python 3.12+ 的独立虚拟环境，按 `pyproject.toml` 执行 `pip install -e ".[dev]"`。若在其它机器上遇到 PySide6 的 Qt DLL / ICU 加载问题，请确认虚拟环境与系统的架构、VC++ 运行库和 PySide6 版本匹配，不要用不兼容的 wheel 覆盖已可用的环境。播放相关测试需要 `.local/libmpv/libmpv-2.dll`，缺失时会自动跳过；安装方法见 [docs/THIRD_PARTY.md](THIRD_PARTY.md)。

## 测试与检查

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

窗口测试使用 Qt 的 `offscreen` 平台，不会在桌面上弹出测试窗口。

测试覆盖路径/翻译/设置/迁移、真实 libmpv 播放、馆藏卷标识与顶层扫描、目录增删、搜索、离线保留、缺失恢复，阶段 4 的媒体发现与播放 / 图片查看，阶段 5 的游戏主程序选择与真实 Job Object 进程树计时，阶段 6 的手动字段锁存、来源绑定、RJ 编号 / 置信度、有效标题与元数据对话框，以及阶段 7 的待整理顶层过滤 / 搜索、文件与文件夹分类建议、同盘重命名、文件 / 目录重名保留两者、模拟跨盘复制校验删除、校验失败清理与失败记录、目标竞态不覆盖、参数校验、待整理界面与详情、移动对话框建议 / 重名预览 / 执行 / 完成、主窗口移动后刷新与重扫、整理记录空态 / 多条历史 / 工具按钮等，以及阶段 8 的 DLsite 七类标签校验 / 名称唯一、手动与元数据来源分离、重新刮削保留手动标签、合并去重、删除只解除关联、any/all 标签 SQL 组合筛选、标签管理新建 / 编辑 / 合并 / 删除、单条目标签对话框与元数据只读、网格多选批量添加、活动筛选条 / 空态 / 双语 / 清理，批量移除仅删手动来源并保留元数据等，以及阶段 9 的书签网址 / 字段校验、书签 CRUD / 搜索 / 标签与收藏筛选 / 排序、本地图标规范化与清理、素材收藏与排序 / 重扫保留、书签视图详情 / 排序 / 标签筛选 / 新建编辑删除 / 打开网站调用、书签对话框图标与英文、`--self-check` 自检报告 / 可写目录探针、URL 协议边界与书签 / 标签同事务保存等；v1.1.0 新增拖动预览 / 释放提交进度条、音量与静音、10 秒键盘快退快进、停止结算与重播、播放列表开关与全屏恢复、libmpv 音量 / 静音 API 及安装器默认目录脚本断言；v1.2.0 新增 DLsite 商品 JSON 映射 / 站点重试 / 限流 / 错误响应、新条目判定与分类 + 单 RJ 过滤、元数据字段 / 元数据标签 / 封面缓存、手动数据保留、v9 标签迁移、主窗口自动刷新与空候选保留在线字段等；v1.2.1 新增手动重新获取 / 获取新媒体 / 全量获取按钮、获取进度条与半自动（取消自动请求）流程等；v1.3.0 新增设置页语言 / 主题切换与持久化、两套主题样式 / 调色板和版本号文案测试；测试数量随版本增长，最新摘要与通过数量见 [docs/PACKAGING.md](PACKAGING.md) 最新版一节。阶段 2 的 libmpv 构建包含 LuaJIT，会在 Windows 上产生被 LuaJIT 内部处理的首次机会异常，默认的 pytest `faulthandler` 会把它打印成很长的“Windows fatal exception”。因此项目的 pytest 配置使用 `-p no:faulthandler`；应用自身不启用 faulthandler，libmpv 日志仍正常写入 `data\logs\application.log`。

## 目录约定

```text
C:\path\to\media-library\       源码与 Git 仓库
├─ src\media_library\              Python 包
│  ├─ ui\                          Qt 界面
│  ├─ library\                     卷标识、目录配置、扫描与馆藏查询
│  ├─ playback\                    libmpv 播放内核与验证实验室
│  ├─ games.py                     游戏主程序目标、启动会话与 Windows 进程树跟踪
│  ├─ metadata\                    元数据字段、提供方接口、候选匹配与 DLsite 编号识别
│  ├─ inbox.py                     待整理顶层扫描与本地分类建议
│  ├─ moving.py                    安全规划、同盘 / 跨盘移动、校验与整理记录
│  ├─ tagging.py                   标签类型、颜色、来源与合并/关联服务
│  ├─ bookmarks.py                 网站书签、本地图标导入、收藏与查询服务
│  ├─ selfcheck.py                 `--self-check` 无窗口诊断 / 打包验收入口
│  └─ locales\                     中英文翻译表
├─ tests\                          pytest 测试
├─ docs\                           路线图与已确认决策
├─ packaging\                      PyInstaller spec / 入口 / Inno Setup / 构建与安装验收脚本
├─ .dev-home\                      本地开发数据（不提交）
├─ .local\libmpv\                  本机 libmpv 运行库（不提交）
├─ .local\validation-media\        合成测试素材（不提交）
└─ .venv\                          项目虚拟环境（不提交）
```

正式安装后的布局：

```text
<安装目录>\
├─ app\                            程序本体
├─ data\
│  ├─ library.db
│  ├─ config.json
│  ├─ covers\
│  ├─ bookmark_icons\               书签图标本地副本
│  └─ logs\
├─ 待整理\
├─ 游戏\
├─ 番剧\
├─ 视频\
├─ 图片\
└─ 音声\
```

开发时可以用环境变量 `MEDIA_LIBRARY_HOME` 指定另一套运行数据根目录；它应当指向一个“安装根目录”，程序会在其下使用 `data\`。

## 安全约定

- 不提交 API 密钥、Cookie、真实媒体、数据库、封面缓存或个人配置文件。v1.16.0 起 TMDB API Key / Read Access Token 保存在当前用户的 Windows 凭据管理器（`MediaLibrary/tmdb-api-key`），不再写入 `data/config.json`；请勿分享 `data` 文件夹、凭据导出或含密钥的日志截图。环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 会覆盖已保存的值。
- 在移动、删除或批量处理任何真实媒体之前，先用合成测试数据验证。
- 反馈问题时请先移除日志与截图中的个人路径、媒体标题与敏感信息。

详细需求与范围见 [docs/DECISIONS.md](DECISIONS.md)，阶段状态见 [docs/ROADMAP.md](ROADMAP.md)，第三方运行库来源与校验值见 [docs/THIRD_PARTY.md](THIRD_PARTY.md)，打包与自检见 [docs/PACKAGING.md](PACKAGING.md)。

## 许可证

本项目采用 **GNU General Public License v3.0 only（GPL-3.0-only）**，完整条款见根目录 [LICENSE](../LICENSE)。你可以使用、研究、修改和分发本项目；对外分发修改版或衍生作品时，须遵守 GPL-3.0 的源代码提供与许可证保留等义务。发布安排、分支策略与 Release 资产由仓库维护者决定。

分发时同时遵守随附第三方组件的许可证（见 [docs/THIRD_PARTY.md](THIRD_PARTY.md) 与打包后的 `THIRD_PARTY.md` / `libmpv/LICENSE.LGPL`）。

## 贡献

见 [CONTRIBUTING.md](../CONTRIBUTING.md)。请不要提交真实媒体文件、数据库、缓存、API 密钥或 Cookie。
