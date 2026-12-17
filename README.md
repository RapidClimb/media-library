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

> **English:** Media Library is a local-first desktop catalog for Windows. It brings games, anime, videos, images, audio works and website bookmarks together in one clean, searchable library, with built-in playback, tags, metadata lookup and carefully verified file moves. No account or telemetry; your files and data stay on your PC. The first public release is **v1.15.3** — see [Releases](https://github.com/RapidClimb/media-library/releases/latest) to download.

## 主要功能

- **统一馆藏**：扫描现有的顶层文件夹，自动识别可用 / 离线 / 缺失状态；支持收藏、评分、排序与多条件筛选。
- **内置播放与查看**：libmpv 视频 / 音声播放，支持外挂字幕、音轨切换、倍速、A-B 循环、全屏和播放列表；图片可直接在应用内查看；支持播放进度记忆与续播。
- **游戏启动与计时**：为游戏文件夹指定主程序，从媒体库直接启动，并记录游玩时长。
- **搜索与标签**：SQLite FTS5 全文搜索，分层标签树与别名、合并，any / all 标签筛选，以及可保存的筛选方案。
- **元数据**：按 RJ 编号识别 DLsite 作品；按名称从 Steam、Bangumi、VNDB 与可选的 TMDB 查询。只在你主动触发时联网，候选必须手动确认后才会绑定，手填字段优先。
- **待整理与安全移动**：为散落条目提供本地分类建议；同盘 / 跨盘移动前校验目标、重名与文件完整性，并保留整理历史。
- **备份与诊断**：数据库备份 / 恢复、元数据 JSON 导出、`--self-check` 自检、设置页一键导出脱敏诊断包（仅含版本 / 计数 / 脱敏设置摘要与脱敏日志末尾，导出前预览文件清单）；中英双语界面与浅色 / 深色主题。

## 下载与安装

前往 [Releases](https://github.com/RapidClimb/media-library/releases/latest) 下载最新版本：

- **安装版**：`MediaLibrary-Setup-*.exe`，按向导安装；每用户安装，无需管理员权限。升级只替换程序，保留 `data/` 与媒体目录。
- **便携版**：`MediaLibrary-*-portable.zip`，解压后运行 `app\MediaLibrary.exe`。

系统要求：**Windows 10 / 11 x64**。当前构建没有代码签名，Windows SmartScreen 可能提示“未知发布者”；每个 Release 同时提供 `SHA256SUMS.txt`，请用它核对下载文件的 SHA-256。

## 快速开始

1. 启动程序。首次运行会在安装根目录创建 `data/`、五个媒体分类目录和 `待整理/`。
2. 在「管理目录」中添加已有的游戏、番剧、视频或图片等目录；主界面点击「扫描媒体库」。
3. 选中条目即可在右侧查看详情；双击或点击操作按钮播放 / 打开、编辑元数据、添加标签或评分。

扫描与日常浏览只读取媒体文件，不会自动重命名或移动。只有你在「待整理」中确认执行移动时，文件才会被改动。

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
- 首个公开版本聚焦个人馆藏、播放、元数据与整理；插件系统、通用自定义字段和批量媒体维护工具尚未实现。
- 在线元数据依赖第三方公开接口，来源方变更时相应查询可能暂时不可用。

## 许可证

[GPL-3.0-only](LICENSE)。第三方组件的许可见 [THIRD_PARTY.md](docs/THIRD_PARTY.md) 及随发行包附带的 `THIRD_PARTY.md`、`LICENSE.LGPL` 与 `Saira-OFL.txt`。
