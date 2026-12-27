# 安全策略 / Security Policy

## 支持的版本

安全修复以最新的 `main` 分支与最近发布的版本为准。旧版本不再单独维护。

## 报告漏洞

请不要在公开 Issue、Discussion 或 PR 中披露未修复的漏洞、API Key、Cookie 或真实媒体路径。

优先使用 GitHub 仓库 **Security** 页面的私密漏洞报告（Private vulnerability reporting）；若该功能不可用，请通过维护者在 GitHub 个人资料中提供的私密联系方式联系，并先只说明漏洞类型和影响范围。

报告中请包含：受影响的版本/提交、复现步骤、影响（例如是否泄露凭据或可写任意文件）、涉及的组件。请**不要**附带真实 API Key、Cookie、个人路径或真实媒体文件；如需示例，请使用占位值。

## 凭据与本地数据

- v1.16.0 起，TMDB API Key / Read Access Token 保存在当前用户的 **Windows 凭据管理器**（目标名 `MediaLibrary/tmdb-api-key`），不再写入 `data/config.json`；升级后首次启动会把旧配置里的明文 `tmdb_api_key` 自动迁入并从配置文件移除。凭据只对当前 Windows 用户可用，不随 `data/` 文件夹复制到其它机器。环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 会覆盖已保存的值。请勿提交或分享凭据导出、整个 `data/` 目录或含密钥的日志截图。
- 如果怀疑密钥已泄露，请立即在 TMDB 账户中吊销并重新生成，然后更新本机设置或环境变量。
- 应用不会读取或保存 DLsite 账号 Cookie，也不会登录在线来源。
- 「导出脱敏诊断包」只收集白名单字段（版本、schema、计数、脱敏设置摘要）并对日志末尾做路径 / 凭据脱敏，不包含数据库、媒体文件、标题、文件名或绝对路径；导出前会显示文件清单。仍建议在分享前自行检查内容。

## 不在范围内

- 依赖项本身（PySide6、Python、Pillow、libmpv 等）的漏洞请同时反馈给对应上游；本项目会在可复现的范围内更新依赖与说明。
- 需要物理接触已解锁 Windows 账户、或依赖用户恶意修改本地数据库/JSON 配置的攻击。
- 第三方站点（DLsite、Steam、Bangumi、VNDB、TMDB）的服务条款、账号问题与内容版权问题。

本文件不构成法律意见；第三方运行库来源与许可证记录见 [docs/reference/THIRD_PARTY.md](docs/reference/THIRD_PARTY.md)。
