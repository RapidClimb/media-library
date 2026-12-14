# Media Library / 媒体库

一个本地优先的 Windows 10/11 桌面多媒体库管理程序。目标是统一管理游戏、番剧、视频、图片、DLsite 音声/ASMR 和仅作书签的网站，并提供类似 Steam 的馆藏界面。

> 当前进度：**阶段 1 — 基础框架**。只有可运行的双语窗口骨架、配置、日志和 SQLite 初始化；扫描、播放、计时、标签、移动和安装程序将在后续阶段逐项实现。

## 技术栈

- Python 3.12+（本机开发环境为 Python 3.14.6）
- PySide6（Qt Widgets）
- SQLite
- Git；GitHub 仓库计划先设为私有
- 后续播放内核：libmpv + python-mpv（阶段 2 验证）；FFmpeg/ffprobe（媒体探测）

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

### 本机虚拟环境说明

当前电脑的 `.venv` 使用 `--system-site-packages` 创建，复用 Anaconda base 中已经验证可用的 PySide6 6.11.0。原因是 PyPI 版 PySide6 6.11.0 在全新的 venv 中于本机加载 `QtCore` 时出现 DLL/ICU 不兼容。其它 Python 包也继承自 base；`pytest` 与项目本地安装的 `ruff` 可直接使用。不要把刚下载的 PySide6 wheel 覆盖进当前可用的环境。

## 测试与检查

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

窗口测试使用 Qt 的 `offscreen` 平台，不会在桌面上弹出测试窗口。

## 目录约定

```text
C:\path\to\media-library\         源码与 Git 仓库
├─ src\media_library\              Python 包
│  ├─ ui\                          Qt 界面
│  └─ locales\                     中英文翻译表
├─ tests\                          pytest 测试
├─ docs\                           路线图与已确认决策
├─ .dev-home\                      本地开发数据（不提交）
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

详细需求与范围见 [docs/DECISIONS.md](docs/DECISIONS.md)，阶段状态见 [docs/ROADMAP.md](docs/ROADMAP.md)。
