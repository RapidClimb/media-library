# Media Library / 媒体库

一个本地优先的 Windows 10/11 桌面多媒体库管理程序。目标是统一管理游戏、番剧、视频、图片、DLsite 音声/ASMR 和仅作书签的网站，并提供类似 Steam 的馆藏界面。

> 当前进度：**阶段 3 — 扫描与馆藏界面**。现在主窗口已从占位骨架升级为可用的馆藏界面：按分类配置本地文件夹、启动或手动扫描顶层条目、用卡片网格查看和搜索馆藏、查看条目详情；移动硬盘离线时保留条目并显示离线。阶段 2 的“播放验证”窗口仍然可用。正式封面与元数据、播放计时、游戏启动计时、标签、文件移动和安装程序将在后续阶段逐项实现。

## 技术栈

- Python 3.12+（本机开发环境为 Python 3.14.6）
- PySide6（Qt Widgets）
- SQLite（v2：馆藏目录配置、顶层条目索引）
- Git；GitHub 仓库计划先设为私有
- 播放内核：libmpv + python-mpv（阶段 2 已验证内嵌视频、音声、暂停、跳转与外挂 SRT/ASS 字幕）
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

- 首次运行会在运行根目录下创建并登记五个默认分类文件夹：`游戏`、`番剧`、`视频`、`图片`、`音声`。分类文件夹只创建一次；以后在界面里移除默认目录，不会在下次启动时自动加回。
- 启动时自动扫描一次；点击右上角“扫描媒体库”可手动重扫。扫描只读取各分类文件夹的**顶层**文件/文件夹，每个顶层条目计为一项，不会把游戏内部资源拆成馆藏；扫描不移动、重命名或修改任何媒体文件。
- 顶部搜索框按标题或文件名搜索当前分类（“全部馆藏”下跨分类搜索）。点击“管理目录”可为每个分类添加额外的本地文件夹（例如移动硬盘上的文件夹）或移除目录；移除目录只清理索引，不删除本地文件。
- 馆藏网格当前使用按分类着色的原创封面占位图；真实封面、元数据匹配与封面缓存属于后续阶段。
- 移动硬盘/目录无法访问时，条目仍保留在网格和搜索中，并显示“离线”。重新连接后再次扫描即恢复可用。目录内被删除的条目会保留为“文件缺失”，重新出现后再次扫描可恢复。
- 目录身份以 Windows 卷序列号 + 相对路径记录，不依赖固定盘符；同一卷换到另一个盘符后，只要卷序列号能匹配，扫描时会解析到新的挂载位置。索引数据库仍保存在本机安装目录的 `data\`，不随移动硬盘移动。
- 分类“网站书签”目前显示后续阶段占位说明，尚不支持新增书签。

### 播放验证窗口（阶段 2）

```powershell
Set-Location C:\path\to\media-library
.\.venv\Scripts\python.exe -m media_library.playback.lab
```

- 启动后会自动用低音量播放合成视频 + SRT 字幕；右侧可切换 `视频 + SRT`、`视频 + ASS 样式字幕`、`音声 · MP3`、`音声 · FLAC`。
- 底部可播放/暂停、后退/前进 2 秒、重新播放；窗口会显示 libmpv 实际解码出的视频/音轨/外挂字幕轨道和日志。
- 所有音视频与字幕都由 `media_library.playback.sample_media` 在本机合成，保存在 `.local\validation-media\`；不会读取个人媒体。可运行 `.\.venv\Scripts\python.exe -m media_library.playback.sample_media --overwrite` 重新生成。
- libmpv 运行库位于 `.local\libmpv\libmpv-2.dll`，体积较大且属于第三方二进制，**不提交 Git**。在本机已经安装并验证；在另一台电脑重克隆后，需要按 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) 重新取得并校验运行库，或设置 `MEDIA_LIBRARY_LIBMPV_DIR` 指向包含该 DLL 的目录。
- 播放内核版本：libmpv `v0.42.0-dev-g97f1d5071`（LGPL 构建）+ python-mpv `1.0.8`。这是阶段 2 的技术验证窗口，尚未接入正式馆藏播放页面和播放时长记录。

### 本机虚拟环境说明

当前电脑的 `.venv` 使用 `--system-site-packages` 创建，复用 Anaconda base 中已经验证可用的 PySide6 6.11.0。原因是 PyPI 版 PySide6 6.11.0 在全新的 venv 中于本机加载 `QtCore` 时出现 DLL/ICU 不兼容。其它 Python 包也继承自 base；`pytest` 与项目本地安装的 `ruff` 可直接使用。不要把刚下载的 PySide6 wheel 覆盖进当前可用的环境。

## 测试与检查

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

窗口测试使用 Qt 的 `offscreen` 平台，不会在桌面上弹出测试窗口。

测试覆盖路径/翻译/设置/迁移、真实 libmpv 播放，以及馆藏卷标识、顶层扫描、目录增删、搜索、离线保留、缺失恢复和界面交互；当前共 **40 项**。阶段 2 的 libmpv 构建包含 LuaJIT，会在 Windows 上产生被 LuaJIT 内部处理的首次机会异常，默认的 pytest `faulthandler` 会把它打印成很长的“Windows fatal exception”。因此项目的 pytest 配置使用 `-p no:faulthandler`；应用自身不启用 faulthandler，libmpv 日志仍正常写入 `data\logs\application.log`。

## 目录约定

```text
C:\path\to\media-library\         源码与 Git 仓库
├─ src\media_library\              Python 包
│  ├─ ui\                          Qt 界面
│  ├─ library\                     卷标识、目录配置、扫描与馆藏查询
│  ├─ playback\                    libmpv 播放内核与验证实验室
│  └─ locales\                     中英文翻译表
├─ tests\                          pytest 测试
├─ docs\                           路线图与已确认决策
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

- 不提交 API 密钥、Cookie、真实媒体、数据库、封面缓存或个人配置文件。
- 示例下载目录只用于观察文件结构，不作为测试数据，也不会被本程序自动改动。
- 在移动、删除或批量处理任何真实媒体之前，先用合成测试数据验证。

详细需求与范围见 [docs/DECISIONS.md](docs/DECISIONS.md)，阶段状态见 [docs/ROADMAP.md](docs/ROADMAP.md)，第三方运行库来源与校验值见 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)。
