<p align="center">
  <img src="src/media_library/assets/branding/catgirl_icon_transparent.png" width="112" alt="Media Library 标志">
</p>

<h1 align="center">Media Library / 媒体库</h1>

<p align="center"><strong>现有目录，就是你的媒体库。</strong></p>

<p align="center">把游戏、番剧、视频、图片、音声与网站书签，收进一个本地优先的 Windows 桌面媒体库。</p>

<p align="center">
  <a href="https://github.com/RapidClimb/media-library/releases/latest"><img src="https://img.shields.io/github/v/release/RapidClimb/media-library?style=flat-square" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/license-GPL--3.0--only-blue?style=flat-square" alt="License: GPL-3.0-only">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?style=flat-square" alt="Windows 10/11 x64">
  <img src="https://img.shields.io/badge/Python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.14+">
</p>

![Media Library 主界面](docs/screenshots/default-light.png)

[English README](README.en.md) · [功能](#功能) · [下载](#下载与安装) · [快速开始](#快速开始) · [项目文档](#项目文档) · [参与与反馈](#参与与反馈) · [已知限制](#已知限制)

> **版本说明**：**1.17.3 发布候选**已完成最终构建与验证（2027-01-01 第二轮复审问题修复后重建，未签名），等待 GitHub 发布授权；公开最新正式版仍为 **1.17.2**（2026-12-26 发布）。1.17.3 安装包与便携包已在本地完成冻结验证（`INSTALL VERIFY: PASS`）与构建来源校验，尚未在 GitHub Release 发布；公开下载请使用 [GitHub Releases](https://github.com/RapidClimb/media-library/releases/latest) 中的 v1.17.2 并用 `SHA256SUMS.txt` 核对。

Media Library 不会要求你改名、搬移或导入文件。它直接为已有目录建立索引，把散落在不同硬盘里的收藏汇入同一个界面：能找、能看、能听、能读，也能在确认之后安全整理。无需账号、无遥测；除你主动发起的在线元数据查询和手动检查更新外，可完全离线使用。

## 为什么是 Media Library

- **现有目录优先**：以根目录下的顶层文件夹为单位建立索引，不改变你的组织方式，也不把游戏拆散。
- **本地优先**：馆藏数据库、设置、封面缓存与日志都在安装根的 `data\`；媒体文件留在原处。
- **整理可逆**：扫描、体检、去重与相似图片查找只读；整理移动可撤销，数据库迁移前自动创建并校验快照。
- **把边界说清楚**：在线元数据不会随扫描或启动写入，只在你主动获取或确认后绑定来源字段，手填内容始终优先。不自动搬移文件，不绕过 DRM，不后台检查更新。

## 功能

- **统一馆藏与搜索**：游戏、番剧、视频、图片、音声、网站书签六个大类；收藏、评分、多条件筛选与关键词搜索；虚拟合集和混合合集可跨条目归类，不移动文件。
- **播放、阅读与看图**：内置播放器支持字幕、音轨、倍速、A-B 循环、播放列表、LRC 歌词、章节，以及续播与完播记录；阅读 TXT、无 DRM EPUB、DOCX、只读 PDF 与 CBZ / ZIP 漫画，文本阅读支持字号预设与 A− / A+ 微调、目录、书签、进度与「继续阅读」，漫画支持标准 / 沉浸模式与悬浮控制层，PDF 支持连续滚动、页码与缩放预设；图片支持文件夹相册、合集相册、异步解码、缩放平移、全屏与 AVIF / HEIC / HEIF。
- **全文搜索与直达**：检索 TXT / EPUB 正文、字幕、LRC 与 NFO；TXT / EPUB 命中可直接跳到阅读器中的位置并高亮。
- **元数据**：读取 NFO / ComicInfo / EPUB / 音频标签与同目录封面，并提供可编辑的文件名正则派生规则；在线来源支持 Steam、Bangumi、VNDB、可选 TMDB，以及通过公开只读 API 手动获取的 DLsite。
- **整理与维护**：导入前预览；按目录设置忽略规则；馆藏体检、目录重定位与按内容指纹归位；可撤销的整理移动；只读的磁盘统计、重复文件查找与相似图片分组。
- **备份与自检**：数据库备份 / 恢复、可读的元数据 JSON 导出、`--self-check` 与脱敏诊断包；TMDB 凭据保存在 Windows 凭据管理器。
- **1.17.3 更新重点**：数据可靠性、安全与生命周期加固——恢复 / 备份互斥与回滚终态、代理凭据迁入凭据管理器、历史明文凭据剥离、不可信解析 worker 隔离、资源预算、恢复成功自动重启、损坏状态文件备份、关闭时等待后台任务、扫描取消与崩溃 / 并发回归、维护脚本递归删除安全守卫。2027-01-01 两轮审阅修复进一步阻断恢复 / 回滚的目录链接目标，确保恢复成功后强制退出且旧会话不写库，暂停恢复期间的作业与游戏计时写入，让自检共享单实例锁、持锁写报告并在 app 导入失败时仍生成报告，约束 worker 写入与取消控制帧，修复旧 schema 回滚校验与超时 generation 竞态，并通过构建清单把来源提交绑定到安装器和便携包字节。
- **1.17.2 新增**：漫画阅读模式与按条目 / 系列记忆、有序阅读 / 观看队列、智能合集、标签包含 / 排除与拖拽打标、搜索预览、多图对比、便携元数据导出、游戏完成状态与大屏模式、首次启动向导、暂不可用缓冲区与重复页检测。

## 下载与安装

正式下载与校验文件见 [GitHub Releases](https://github.com/RapidClimb/media-library/releases/latest)。

- **安装版** `MediaLibrary-Setup-*.exe`：每用户安装，无需管理员权限；升级只替换 `app\`，保留 `data\` 与媒体目录。
- **便携版** `MediaLibrary-*-portable.zip`：解压后运行 `app\MediaLibrary.exe`。
- 系统要求：**Windows 10 / 11 x64**。当前构建未签名，SmartScreen 可能提示“未知发布者”；请用 Release 中的 `SHA256SUMS.txt` 核对下载。

```powershell
Get-FileHash .\MediaLibrary-Setup-*.exe -Algorithm SHA256
```

## 快速开始

1. 启动程序。首次运行会在安装根目录创建 `data\`、`游戏\`、`番剧\`、`视频\`、`图片\`、`音声\`、`混合合集\` 与保留的 `待整理\`。
2. 在「管理目录」中添加已有文件夹，然后点击「扫描媒体库」。
3. 选中条目，在右侧查看详情；双击或使用操作按钮播放 / 打开，继续编辑元数据、添加标签或评分。

## 数据与隐私

- 数据位于安装根的 `data\`：`library.db`、`config.json`、`covers\`、`thumbs\`、`logs\`、`backups\` 等；便携版同理。
- 无需账号，无遥测。除主动触发的在线元数据查询、封面获取与检查更新外，不需要联网。
- 检查更新只在「设置 → 关于」点击「检查更新…」后运行：读取 GitHub Releases 的版本、说明与 SHA-256，不后台联网、不下载、不自动安装。
- TMDB 凭据只保存在当前用户的 Windows 凭据管理器或环境变量中，不写入 `config.json`、日志或仓库。详见 [SECURITY.md](SECURITY.md)。

<details>
<summary><strong>更多截图</strong></summary>

| 深色主题 | 内嵌播放器 |
|---|---|
| ![深色主题](docs/screenshots/dark.png) | ![内嵌播放器](docs/screenshots/player.png) |

| 元数据编辑 | 设置 |
|---|---|
| ![元数据编辑](docs/screenshots/metadata.png) | ![设置](docs/screenshots/settings.png) |

</details>

## 项目文档

- [当前状态与发布快照](docs/STATUS.md) · [文档总索引](docs/README.md)
- [项目架构](docs/architecture/ARCHITECTURE.md) · [模块依赖与分层解耦](docs/architecture/DEPENDENCIES.md) · [设计系统](docs/architecture/DESIGN_SYSTEM.md) · [源码扩展指南](docs/architecture/EXTENDING.md) · [产品与技术决策](docs/architecture/DECISIONS.md) · [安全模型与信任边界](docs/architecture/SECURITY_MODEL.md)
- [项目文件地图](docs/reference/PROJECT_MAP.md) · [性能基准](docs/reference/BENCHMARK.md) · [第三方组件与许可](docs/reference/THIRD_PARTY.md)
- [元数据指南](docs/guides/METADATA.md) · [打包与自检](docs/guides/PACKAGING.md) · [代码签名评估](docs/guides/CODE_SIGNING.md)
- [开发与贡献指南](CONTRIBUTING.md) · [更新日志](docs/CHANGELOG.md) · [路线图](docs/ROADMAP.md) · [日语 UI 术语](docs/architecture/JAPANESE_UI_TERMINOLOGY.md)
- [v1.17.3 发布说明](docs/releases/v1.17.3.md) · [v1.17.2](docs/releases/v1.17.2.md) · [v1.17.1](docs/releases/v1.17.1.md) · [v1.17.0](docs/releases/v1.17.0.md)
- [历史归档目录](docs/history/)（历史文档与已脱敏压缩前归档）

## 参与与反馈

- 发现问题或有功能建议：请查看 [问题模板](https://github.com/RapidClimb/media-library/issues/new/choose) 与 [SECURITY.md](SECURITY.md)，再通过 GitHub Issues 提交；安全漏洞请不要公开。
- 想提交代码：请先读 [CONTRIBUTING.md](CONTRIBUTING.md)。`main` 需要分支、Pull Request 并通过全部必需检查。
- 本项目是本地优先、无遥测的 Windows 桌面工具；提交设计或数据相关改动前，请先看 [DECISIONS.md](docs/architecture/DECISIONS.md) 与 [DESIGN_SYSTEM.md](docs/architecture/DESIGN_SYSTEM.md)。

## 已知限制

- 仅支持 Windows 10 / 11 x64；暂无 macOS / Linux 版本。
- 构建未签名、无自动更新；安装器与便携包尚未在第二台干净机器上验收。
- 阅读器不支持 CBR / RAR、DRM EPUB、MOBI / AZW3、旧版 `.doc` 或 `.odt`。DOCX 第一版以重排文本读取，不保留原始字体 / 颜色 / 图片 / 批注 / 修订 / 宏；PDF 为只读查看，不支持编辑、批注、表单、JavaScript 或全文搜索；DOCX / PDF 暂未纳入全文索引与站内搜索。
- 全文搜索只读取有上限的本地文本；少于 3 个字符的关键词回退 `LIKE`，大库上可能较慢。字幕 / LRC / NFO 命中只展示只读片段，不定位到播放时间轴。
- 图片解码统一上限为 **48 MP（48,000,000 像素）**；超过上限的缩略图、封面、书签图标、漫画页、相似图片、图片查看与自检输入会在解码前被拒绝（错误信息包含像素上限），不会因压缩炸弹占满内存。
- 大型基准来自合成数据与服务层，不代表真实馆藏、真实磁盘 I/O 或桌面绘制性能。
- 插件系统、通用自定义字段、商店 / 模拟器配置尚未实现。

## 许可证

源代码采用 [GPL-3.0-only](LICENSE)。第三方运行库、字体与 Logo 的来源和许可说明见 [docs/reference/THIRD_PARTY.md](docs/reference/THIRD_PARTY.md)。Logo 图片素材由项目所有者提供，不自动适用源代码许可证。
