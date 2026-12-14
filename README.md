# Media Library / 媒体库

一个本地优先的 Windows 10/11 桌面多媒体库管理程序。目标是统一管理游戏、番剧、视频、图片、DLsite 音声/ASMR 和仅作书签的网站，并提供类似 Steam 的馆藏界面。

> 当前进度：**阶段 2 — libmpv 播放内核验证**。阶段 1 的双语骨架、配置、日志和 SQLite 已保留；阶段 2 新增独立的“播放验证”窗口，用合成素材验证内嵌视频、暂停、±2 秒跳转、MP3/FLAC 音声以及外挂 SRT/ASS 字幕。扫描、正式馆藏界面、播放记录、标签、移动和安装程序将在后续阶段逐项实现。

## 技术栈

- Python 3.12+（本机开发环境为 Python 3.14.6）
- PySide6（Qt Widgets）
- SQLite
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

### 播放验证窗口（阶段 2）

```powershell
Set-Location C:\path\to\media-library
.\.venv\Scripts\python.exe -m media_library.playback.lab
```

- 启动后会自动用低音量播放合成视频 + SRT 字幕；右侧可切换 `视频 + SRT`、`视频 + ASS 样式字幕`、`音声 · MP3`、`音声 · FLAC`。
- 底部可播放/暂停、后退/前进 2 秒、重新播放；窗口会显示 libmpv 实际解码出的视频/音轨/外挂字幕轨道和日志。
- 所有音视频与字幕都由 `media_library.playback.sample_media` 在本机合成，保存在 `.local\validation-media\`；不会读取个人媒体。可运行 `.\.venv\Scripts\python.exe -m media_library.playback.sample_media --overwrite` 重新生成。
- libmpv 运行库位于 `.local\libmpv\libmpv-2.dll`，体积较大且属于第三方二进制，**不提交 Git**。在本机已经安装并验证；在另一台电脑重克隆后，需要按 [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) 重新取得并校验运行库，或设置 `MEDIA_LIBRARY_LIBMPV_DIR` 指向包含该 DLL 的目录。
- 播放内核版本：libmpv `v0.42.0-dev-g97f1d5071`（LGPL 构建）+ python-mpv `1.0.8`。本轮仅验证播放内核与最小实验室界面，尚未接入正式馆藏播放页面和播放时长记录。

### 本机虚拟环境说明

当前电脑的 `.venv` 使用 `--system-site-packages` 创建，复用 Anaconda base 中已经验证可用的 PySide6 6.11.0。原因是 PyPI 版 PySide6 6.11.0 在全新的 venv 中于本机加载 `QtCore` 时出现 DLL/ICU 不兼容。其它 Python 包也继承自 base；`pytest` 与项目本地安装的 `ruff` 可直接使用。不要把刚下载的 PySide6 wheel 覆盖进当前可用的环境。

## 测试与检查

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

窗口测试使用 Qt 的 `offscreen` 平台，不会在桌面上弹出测试窗口。

阶段 2 的测试包括真实 libmpv 的播放测试（使用合成素材）；当前共 29 项。该 libmpv 构建包含 LuaJIT，会在 Windows 上产生被 LuaJIT 内部处理的首次机会异常，默认的 pytest `faulthandler` 会把它打印成很长的“Windows fatal exception”。因此项目的 pytest 配置使用 `-p no:faulthandler`；应用自身不启用 faulthandler，libmpv 日志仍正常写入 `data\logs\application.log`。

## 目录约定

```text
C:\path\to\media-library\         源码与 Git 仓库
├─ src\media_library\              Python 包
│  ├─ ui\                          Qt 界面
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
