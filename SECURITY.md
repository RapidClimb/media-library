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
- 自 v1.17.3 起，自定义 HTTP(S) 代理的 `proxy_url` 在 `data/config.json` 中不再保存用户名与密码；凭据改存当前用户的 **Windows 凭据管理器**（目标名 `MediaLibrary/proxy-credentials`），运行时才组装到请求代理 URL。升级后首次加载含 userinfo 的旧 `proxy_url` 会自动迁移并写回无 userinfo 的地址；若凭据管理器写入失败，会保留旧配置值并记录不含密码的警告，供下次启动重试。完整备份只包含脱敏后的配置，诊断包与日志同样脱敏，不包含代理密码。
- 移除代理凭据：在「设置 → 元数据与网络」中清空用户名/密码并保存，或切换到「系统代理 / 不使用代理」并应用；也可在 Windows 凭据管理器中手动删除 `MediaLibrary/proxy-credentials`。环境变量 `MEDIA_LIBRARY_METADATA_PROXY` 可能含 userinfo，它只影响当前进程且不会写入配置或备份，请自行保管。
- 应用不会读取或保存 DLsite 账号 Cookie，也不会登录在线来源。
- 「导出脱敏诊断包」只收集白名单字段（版本、schema、计数、脱敏设置摘要）并对日志末尾做路径 / 凭据脱敏，不包含数据库、媒体文件、标题、文件名或绝对路径；导出前会显示文件清单。仍建议在分享前自行检查内容。

## 依赖与供应链

- 依赖审计（2026-12-28，独立 Python 3.14.11 `release-env`，`pip-audit 2.10.1`）：除下述 Pillow 项外无已知漏洞。**Pillow 13.0.0** 命中 `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`（`ImageMath` 整数除 / 模的 `INT32_MIN / -1` 崩溃）；PyPI 当前无修复版，应用源码不使用 `ImageMath`，因此安全审计 workflow 仅保留这一条带复查日期与移除条件的显式忽略。上游发布修复版后必须升级 Pillow 并移除忽略。
- 发布构建输入：官方 Python 3.14.11 安装包按固定 SHA-256 校验后才安装（`scripts/bootstrap_release_env.ps1`）；正式发布 libmpv 使用本地已审核固定 DLL SHA-256，由 `packaging/build.ps1` 默认强制校验；CI 冒烟辅助脚本 `scripts/fetch_ci_libmpv.py` 经统一 URL 策略限制 GitHub API / 资产 / CDN 主机，校验资产 digest 或显式 `--sha256`，并限制归档与解压成员大小。运行时与构建依赖均精确固定版本；CI 工作流权限保持 `contents: read`，Dependabot 每周检查 pip 与 GitHub Actions。GitHub Actions 当前按 major tag 引用并依赖 Dependabot 跟踪，未固定 commit SHA（残余风险登记于本地 `RISKS_FUTURE.md` R-16）。

## 不在范围内

- 依赖项本身（PySide6、Python、Pillow、libmpv 等）的漏洞请同时反馈给对应上游；本项目会在可复现的范围内更新依赖与说明。
- 需要物理接触已解锁 Windows 账户、或依赖用户恶意修改本地数据库/JSON 配置的攻击。
- 第三方站点（DLsite、Steam、Bangumi、VNDB、TMDB）的服务条款、账号问题与内容版权问题。

本文件不构成法律意见；第三方运行库来源与许可证记录见 [docs/reference/THIRD_PARTY.md](docs/reference/THIRD_PARTY.md)。
