<p align="center">
  <img src="src/media_library/assets/branding/catgirl_icon_transparent.png" width="112" alt="Media Library logo">
</p>

<h1 align="center">Media Library / 媒体库</h1>

<p align="center"><strong>把游戏、番剧、视频、图片、音声和网站书签，收进一个本地优先的 Windows 媒体库。</strong></p>

<p align="center">
  <a href="https://github.com/RapidClimb/media-library/releases/latest"><img src="https://img.shields.io/github/v/release/RapidClimb/media-library?style=flat-square" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/license-GPL--3.0--only-blue?style=flat-square" alt="License: GPL-3.0-only">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?style=flat-square" alt="Windows 10/11 x64">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square" alt="Python 3.12+">
</p>

![Media Library 主界面](docs/screenshots/default-light.png)

Media Library 是一个本地优先的 Windows 桌面媒体库，用来管理散落在硬盘里的个人收藏：游戏、番剧、视频、图片、音声作品和网站书签。你不需要重新整理目录或注册账号；它为现有的顶层文件夹建立一个统一、可搜索、可播放的馆藏界面。

> **English:** Media Library is a local-first desktop catalog for Windows. It brings games, anime, videos, images, audio works and website bookmarks together in one clean, searchable library, with built-in playback, tags, metadata lookup and carefully verified file moves. No account or telemetry; your files and data stay on your PC. The first public release was **v1.15.3**; see [Releases](https://github.com/RapidClimb/media-library/releases/latest) for the latest published version and downloads.

## v1.16.8 更新

- **图片管理**：图片分类新增单图、真实文件夹与内置合集相册卡，支持逐层相册、封面、查看器循环翻页与只读详情。
- **混合合集**：新增独立「混合合集」一级目录，可把文件夹或散落媒体组织成合集，也可收纳已有馆藏而不移动文件；原「待整理」入口以「未分类」恢复。
- **存储维护**：设置中内嵌只读磁盘使用情况；工具菜单提供只读重复文件查找，按大小、头尾哈希与完整 SHA-256 确认重复。
- **体验与质量**：统一 Endfield 风格卡片、选中态与折叠详情；优化大库扫描与列表性能，精简重复代码并重写软件内提示文案。

完整变更见 [v1.16.8 发布说明](docs/releases/v1.16.8.md) 或 [Releases](https://github.com/RapidClimb/media-library/releases/latest)。

## 主要功能

- **统一馆藏**：扫描现有的顶层文件夹，自动识别可用 / 离线 / 缺失状态；支持收藏、评分、排序与多条件筛选。
- **馆藏体检与导入预览**：区分卷未连接与根路径缺失，可重新定位根目录；扫描后默认在后台自动建立 / 更新文件 / 目录指纹（可在设置关闭，按大小 / 修改时间判定过期），为缺失条目查找同分类的指纹候选，确认后归位并可撤销。导入预览会先只读分析来源目录的根建议、引擎标记、候选条目与建议主程序，确认后才写入。
- **虚拟合集**：把条目组织成多对多的虚拟合集（描述、评分、封面、成员管理），并汇总观看 / 游戏时长与已看完数量；不移动任何文件。
- **内置播放与查看**：libmpv 视频 / 音声播放，支持外挂字幕、音轨切换、倍速、A-B 循环、全屏和播放列表；音频支持顺序 / 随机 / 单曲循环与同名 `.lrc` 同步歌词；图片查看支持缩放、平移、全屏与预加载；支持播放进度记忆、「继续观看…」、95% / 播完的完播状态与完成度筛选。
- **图片相册与混合合集**：图片分类直接显示图片、图片文件夹与内置合集相册，支持逐层相册、面包屑和当前相册内循环翻页；新增独立的「混合合集」一级目录，可扫描 `安装目录\混合合集`，也可把已有馆藏加入其中而不移动文件；混合成员从原分类隐藏，仍显示在「全部馆藏」和搜索中。原「待整理」入口以「未分类」名称恢复为一级分类。
- **只读存储维护**：「设置 → 存储与备份」中直接显示各分区的容量、媒体库占用与离线上次快照（只读，打开设置时自动刷新，无需点击弹窗）；工具菜单提供「重复文件…」，按大小→头尾哈希→完整 SHA-256 查找字节完全相同的重复文件，不提供删除或移动。
- **阅读器**：支持 TXT、无 DRM 的 EPUB 与 CBZ / ZIP 漫画，可调整字号、翻页并记住阅读位置。
- **游戏启动与计时**：为每个游戏配置多个启动动作（可执行文件、启动参数、工作目录、默认动作），主按钮启动默认动作；支持原始进程 + 子进程、仅原始进程、按目录、按进程名 4 种计时跟踪方式。
- **搜索与标签**：SQLite FTS5 全文搜索，分层标签树与别名、合并，any / all 标签筛选，以及可保存的筛选方案。
- **元数据**：按 RJ 编号识别 DLsite 作品；按名称从 Steam、Bangumi、VNDB 与可选的 TMDB 查询。DLsite 在线取数可在「在线来源」中开关（默认开启，关闭不影响本地编号识别）。只在你主动触发时联网，候选必须手动确认后才会绑定，手填字段优先。
- **内置合集与历史兼容**：保留原有虚拟合集（多对多、封面、统计等）；旧待整理数据库/历史数据与 `待整理` 文件夹保留，界面以「未分类」一级分类继续提供原待整理能力。
- **备份与诊断**：数据库迁移前自动创建并校验快照备份，手动数据库备份 / 恢复、元数据 JSON 导出、`--self-check` 自检、设置页可导出脱敏诊断包（仅含版本 / 计数 / 脱敏设置摘要与脱敏日志末尾，导出前预览文件清单）；中英双语界面与浅色 / 深色主题。

## 下载与安装

前往 [Releases](https://github.com/RapidClimb/media-library/releases/latest) 下载最新版本：

- **安装版**：`MediaLibrary-Setup-*.exe`，按向导安装；每用户安装，无需管理员权限。升级只替换程序，保留 `data/` 与媒体目录。
- **便携版**：`MediaLibrary-*-portable.zip`，解压后运行 `app\MediaLibrary.exe`。

系统要求：**Windows 10 / 11 x64**。当前构建没有代码签名，Windows SmartScreen 可能提示“未知发布者”；每个 Release 同时提供 `SHA256SUMS.txt`，请用它核对下载文件的 SHA-256。

## 快速开始

1. 启动程序。首次运行会在安装根目录创建 `data/`、五个媒体分类目录、`混合合集/` 与保留的 `待整理/`。
2. 在「管理目录」中添加已有的游戏、番剧、视频或图片等目录；主界面点击「扫描媒体库」。
3. 选中条目即可在右侧查看详情；双击或点击操作按钮播放 / 打开、编辑元数据、添加标签或评分。

扫描、相册浏览、磁盘统计和重复查找只读取媒体文件，不会自动重命名或移动。应用内重命名混合合集会重命名其在 `混合合集` 下的对应文件夹；删除混合合集只删除软件记录，不删除或移动文件。

## 本地优先

- 所有馆藏数据都在本机：SQLite 数据库、配置、封面缓存与日志位于安装根的 `data\`；便携版同理。
- 无需账号，无遥测；除了你主动发起的在线元数据查询，应用不需要联网。
- TMDB 的 API Key / Read Access Token 保存在当前用户的 Windows 凭据管理器（v1.16.0 起；不再写入 `data/config.json`），也可通过环境变量提供。请不要分享凭据导出、含密钥的日志截图或 `data/` 目录。详见 [SECURITY.md](SECURITY.md)。

<details>
<summary><strong>更多截图</strong></summary>

| 深色主题 | 内嵌播放器 |
|---|---|
| ![深色主题](docs/screenshots/dark.png) | ![内嵌播放器](docs/screenshots/player.png) |

| 元数据编辑 | 设置 |
|---|---|
| ![元数据编辑](docs/screenshots/metadata.png) | ![设置](docs/screenshots/settings.png) |

</details>

## 文档与开发

- [更新日志与历史记录](docs/CHANGELOG.md) — 完整版本沿革、早期开发记录与技术细节。
- [打包、安装与自检](docs/PACKAGING.md) — 构建步骤、产物哈希和验收结果。
- [代码签名评估](docs/CODE_SIGNING.md) — 未签名现状、证书方案对比与未来接入清单。
- [元数据来源](docs/METADATA_SOURCES.md) — 各来源字段、缓存、代理与使用边界。
- [第三方组件与许可](docs/THIRD_PARTY.md) — libmpv、PySide6、Pillow、字体与 Logo 的来源和许可说明。
- [贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [公开仓库审计](docs/PUBLIC_RELEASE_AUDIT.md)

从源码运行需要 Windows 10/11 x64、Python 3.12+，以及按 [THIRD_PARTY.md](docs/THIRD_PARTY.md) 准备的 libmpv 运行库。安装与测试命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 已知限制

- 仅支持 Windows 10/11 x64；暂无 macOS / Linux 版本。
- 尚无代码签名与自动更新；新版本需要从 Releases 手动下载。
- 阅读器目前支持 TXT、无 DRM 的 EPUB 与 CBZ / ZIP 漫画；不支持 CBR / RAR、DRM 加密 EPUB 或 MOBI / AZW3，也尚未提供「最近阅读」列表界面。
- 馆藏体检目前提供根重定位、指纹索引与缺失条目的精确指纹归位（含撤销）；指纹索引在扫描后自动于后台建立 / 更新（默认开启，可在设置关闭），也可在「馆藏体检」中手动运行；未变化条目不重复计算，不可读条目失败后保持「待建」并在下次重试，尚无持久化的「无指纹」标记或超大目录上限。重复文件查找只验证字节完全相同的文件（不做相似图片或名称重复判断），不提供批量重命名 / 移动。导入预览中的主程序选择不会写入启动配置。
- 插件系统、通用自定义字段以及商店 / 模拟器配置尚未实现。
- 数据库迁移前会自动在 `data/backups/` 创建并校验 `library-pre-migration-*.db` 快照；若备份无法写入或校验失败，应用会中止启动而不迁移。升级前仍建议在「设置 → 存储与备份」手动再备份一份。
- 在线元数据依赖第三方公开接口，来源方变更时相应查询可能暂时不可用。

## 许可证

[GPL-3.0-only](LICENSE)。第三方组件的许可见 [THIRD_PARTY.md](docs/THIRD_PARTY.md) 及随发行包附带的 `THIRD_PARTY.md`、`LICENSE.LGPL` 与 `Saira-OFL.txt`。
