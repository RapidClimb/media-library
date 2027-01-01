# 安全策略 / Security Policy

## 支持的版本

- 公开正式发布为 **v1.17.3**（2027-01-01，未签名，Windows 10 / 11 x64）；安全修复以最新正式发布与开发线为准，更旧版本不再单独维护。
- **v1.17.3** 已发布：[v1.17.3 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3)，annotated tag `v1.17.3` → `e3c4d92`；全量测试、覆盖率趋势、冻结构建、自检 / worker IPC 与隔离安装验证已完成，资产名称 / 大小 / SHA-256 digest 已回查一致。
- `v1.17.2`（2026-12-26）的 tag、Release、资产与发布说明属于历史事实，保持不改写。

## 报告漏洞

请不要在公开 Issue、Discussion 或 PR 中披露未修复的漏洞、API Key、Cookie 或真实媒体路径。

优先使用 GitHub 仓库 **Security** 页面的私密漏洞报告（Private vulnerability reporting）；若该功能不可用，请通过维护者在 GitHub 个人资料中提供的私密联系方式联系，并先只说明漏洞类型和影响范围。

报告中请包含：受影响的版本/提交、复现步骤、影响（例如是否泄露凭据或可写任意文件）、涉及的组件。请**不要**附带真实 API Key、Cookie、个人路径或真实媒体文件；如需示例，请使用占位值。

## 凭据与本地数据

- v1.16.0 起，TMDB API Key / Read Access Token 保存在当前用户的 **Windows 凭据管理器**（目标名 `MediaLibrary/tmdb-api-key`），不再写入 `data/config.json`；升级后首次启动会把旧配置里的明文 `tmdb_api_key` 自动迁入并从配置文件移除。凭据只对当前 Windows 用户可用，不随 `data/` 文件夹复制到其它机器。环境变量 `MEDIA_LIBRARY_TMDB_API_KEY` / `MEDIA_LIBRARY_TMDB_ACCESS_TOKEN` 会覆盖已保存的值。请勿提交或分享凭据导出、整个 `data/` 目录或含密钥的日志截图。
- 如果怀疑密钥已泄露，请立即在 TMDB 账户中吊销并重新生成，然后更新本机设置或环境变量。
- 自 v1.17.3 开发线起，自定义 HTTP(S) 代理的 `proxy_url` 在 `data/config.json` 中不再保存用户名与密码；凭据改存当前用户的 **Windows 凭据管理器**（目标名 `MediaLibrary/proxy-credentials`），运行时才组装到请求代理 URL。升级后首次加载含 userinfo 的旧 `proxy_url` 会自动迁移并写回无 userinfo 的地址；若凭据管理器写入失败，本次会话保留内存凭据并立即从配置文件剥离明文，仅当磁盘重写也失败时旧明文才会保留到下次成功写入，日志中不记录密码；网络页重新填写已存账号但密码留空时复用已存密码，凭据库仍不可读时拒绝用空密码覆盖。完整备份只包含脱敏后的配置，诊断包与日志同样脱敏，不包含代理密码。
- 移除代理凭据：在「设置 → 元数据与网络」中清空用户名/密码并保存，或切换到「系统代理 / 不使用代理」并应用；也可在 Windows 凭据管理器中手动删除 `MediaLibrary/proxy-credentials`。环境变量 `MEDIA_LIBRARY_METADATA_PROXY` 可能含 userinfo，它只影响当前进程且不会写入配置或备份，请自行保管。
- 应用不会读取或保存 DLsite 账号 Cookie，也不会登录在线来源。
- 「导出脱敏诊断包」只收集白名单字段（版本、schema、计数、脱敏设置摘要）并对日志末尾做路径 / 凭据脱敏，不包含数据库、媒体文件、标题、文件名或绝对路径；导出前会显示文件清单。仍建议在分享前自行检查内容。
- 本地 `data/`、数据库与完整备份依赖当前 Windows 用户的文件系统 ACL 保护；应用不额外加密数据库或备份包，请妥善保管账户与备份目录。GUI 按数据目录持有单实例锁，防止两个进程同时恢复或读写同一数据库。

## 依赖与供应链

- 依赖审计（2026-12-28，独立 Python 3.14.11 `release-env`，`pip-audit 2.10.1`）：除下述 Pillow 项外无已知漏洞。**Pillow 13.0.0** 命中 `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9`（`ImageMath` 整数除 / 模的 `INT32_MIN / -1` 崩溃）；PyPI 当前无修复版，应用源码不使用 `ImageMath`，因此安全审计 workflow 仅保留这一条带复查日期与移除条件的显式忽略。上游发布修复版后必须升级 Pillow 并移除忽略。
- 发布构建输入：官方 Python 3.14.11 安装包按固定 SHA-256 校验后才安装（`scripts/bootstrap_release_env.ps1`）；正式发布 libmpv 使用本地已审核固定 DLL SHA-256，由 `packaging/build.ps1` 默认强制校验；CI 冒烟辅助脚本 `scripts/fetch_ci_libmpv.py` 经统一 URL 策略限制 GitHub API / 资产 / CDN 主机，校验资产 digest 或显式 `--sha256`，并限制归档与解压成员大小。运行时依赖、测试工具与 PyInstaller 精确固定，构建后端 `setuptools` 固定为 84.2.1；Inno Setup 由构建脚本要求为 7.x（本轮以 7.1.1 验收）；CI 工作流权限保持 `contents: read`，GitHub Actions 按完整 commit SHA 固定（保留 `# v7` 版本注释供 Dependabot 每周跟踪更新）。
- 发布来源：`packaging/build.ps1` 在冻结目录的 `.media-library-install` 记录 `version`、`source_commit`、`source_dirty`、`built_at`、`python` 与 `pyside6`，并额外写出 `build-manifest.json` 绑定本次实际构建的安装器与便携包大小 / SHA-256；未跟踪（非忽略）文件也会使 `source_dirty=true`。`scripts/publish_frozen_release.ps1` 只接受干净构建，要求源提交为发布 HEAD 的祖先、冻结构建输入在后续文档回填中未变化、便携包标记同源，并复核构建清单与两个资产的实际大小 / 哈希。旧产物缺少来源字段或构建清单时预检直接拒绝。

## 数据与完整备份范围

- **完整备份**（`.mlfull.zip`，manifest v1 / v2）包含：`library.db`、脱敏后的 `config.json`（不含 TMDB Key、代理凭据或旧内联 userinfo）、`playback_volumes.json`、`covers/`、v2 起的 `bookmark_icons/`。**不包含**媒体文件、日志、活动 / 引导 / 待办 / 自检状态与 Windows 凭据管理器内容。设置快照在备份边界再次移除历史明文 `tmdb_api_key` 并剥离 / 丢弃畸形代理 URL 中的 userinfo，即使旧配置迁移尚未完成也不会进入备份包。
- 完整备份创建只用不跟随符号链接 / junction / 未知重解析点的快照；恢复前校验 manifest 白名单路径、Windows 保留设备名与非法字符、条目 / 大小 / SHA-256 上限，并先创建安全备份、失败回滚。恢复与回滚替换 `covers/`、`bookmark_icons/` 前要求数据目录与目标为真实目录，拒绝符号链接 / junction / 未知重解析点；数据库回滚覆盖使用不自动迁移的原始连接。备份包不加密，请存放在受保护的用户目录，不要公开分享。
- 元数据 JSON 导出 / 导入仅含元数据、标签、书签、合集与播放 / 阅读状态，不含媒体文件或凭据；导入受 32 MiB 文件、表 / 行 / 字段 / 字符串长度与嵌套深度上限约束，导入过程保持数据库与全文索引事务一致。
- 便携元数据包只导出选中条目的元数据与可选 XMP 侧车，不改写源媒体文件。`config.json` 与数据库本身也未加密；同账户本地用户可直接读取，这是本机应用的信任边界。

## 安全测试与发布门禁

安全回归可重复执行，所有命令均在离屏模式（`QT_QPA_PLATFORM=offscreen`）、`-W error`、`-q`、`-p no:cacheprovider` 下运行。核心集合：

```powershell
& $py -m pytest -q -W error -p no:cacheprovider `
  tests/test_cover_url_safety.py tests/test_network_policy.py `
  tests/test_credentials.py tests/test_proxy_credentials.py `
  tests/test_diagnostics.py tests/test_hardening_regressions.py `
  tests/test_xml_parsing_limits.py tests/test_comic_input_budget.py `
  tests/test_subtitle_parser_linear.py tests/test_metadata_import_bounds.py `
  tests/test_link_boundaries.py tests/test_full_backup_v2.py `
  tests/test_full_backup_and_metadata_import.py tests/test_supply_chain.py `
  tests/test_security_regression.py
& $py -m ruff check .
& $py -m ruff format --check .
& $py -m mypy --ignore-missing-imports src
& $py scripts/repo_metrics.py --check
& $py scripts/check_release.py
& $py -m pytest -q -W error -p no:cacheprovider tests/test_version.py
& $py scripts/check_repo_hygiene.py   # 在 git add 后
```

- 小模块 / 阶段 2 收口按上述核心集合与功能矩阵对应行验证；发布前（阶段 5 V1）必须执行全量 pytest、Ruff、mypy、发布元数据校验、quick UI 与原生三档冒烟，不能以小集合代替发布门禁。
- 安全模型、信任边界、威胁矩阵与已接受残余风险见 [docs/architecture/SECURITY_MODEL.md](docs/architecture/SECURITY_MODEL.md)。

## 已知限制

- **DNS 重绑定**：直连或代理绕过时会在连接前本地解析并校验所有地址为公网，但校验与实际连接之间存在 DNS 重绑定窗口；应用未实现连接级 IP 固定。实际经 **HTTPS 代理** 的请求由代理解析目标主机，这是有意的代理兼容边界。
- **worker 边界与残余直接入口（W1）**：`media_worker.py` 独立子进程承接全部用户不可信媒体解析入口：阅读器 EPUB / DOCX / CBZ / TXT 异步加载与漫画页探测、全文索引文本 / 字幕抽取、缩略图、本地元数据 NFO / ComicInfo / LRC / 归档 / EPUB / 音频候选解析、图片解码与预览、封面归一化、书签图标、相似图片 dHash、重复页 CBZ / PDF 扫描、PDF 离屏 QtPdf 探测 / 页面渲染与 LRC 读取。worker 协议 v2 使用长度前缀 JSON 控制头加原始二进制尾帧：控制头硬顶 1 MiB，二进制尾按操作业务预算（文本结果 128 MiB、图像 128 MiB、漫画单页 64 MiB 等）与绝对硬顶先校验声明长度再读取，截断 / 超限 / 错位响应立即报协议错误并重启 worker；大 TXT 结果与全尺寸图片（无损 PNG、保留 alpha）以及漫画页均走二进制尾帧。漫画页在 worker 内经受控 Pillow 完整解码（48 MP 上限、解压炸弹拦截、EXIF 方向规范化）后以无损 PNG 回传，主进程不再把压缩包内原始页字节交给 Qt 解码。封面与相似图片候选只使用 worker 生成的派生缩略图，缩略图缺失 / 失败时显示占位而不回退到原图直读。协议白名单不接受网络 / 凭据 / 任意写路径，客户端以 `abspath` 规范化且不提前解析链接，worker 入参路径经 `regular_file_stat` 拒绝 symlink / junction / 未知 reparse 文件，环境变量白名单剔除代理与密钥，超时 / 崩溃只终止并重启对应槽；客户端为默认 2 槽懒启动进程池（PDF 操作按文件路径 + 大小 + mtime_ns 哈希固定亲和同一槽，其余操作按负载分配），提供协作取消（超过宽限时间硬取消并重启该槽）与总时长有上界的幂等 `close()`，退出时清理全部 worker 子进程。PDF 文档句柄仅在 worker 槽内短期常驻（每槽 LRU 最多 2 份，键含路径 + 大小 + mtime_ns，文件变更或槽退出即关闭释放，主进程不持有 PDF 句柄）；`pdf_probe` 页数上限 10,000、单页渲染上限 12 MP / 4096 边，失败返回结构化状态与安全错误码而非静默空值，页渲染失败在阅读器内显示三语占位与重试入口且普通滚动不自动重发。它用于崩溃 / 卡死 / 内存隔离，属**非沙箱边界**，**不是 Windows 权限沙箱**，仍与主程序同用户权限。有意保留在主进程的路径：网络提供方返回字节的封面解析（`save_cover_jpeg` / `dlsite_sync`，受 4 MiB / 48 MP 上限约束）、`selfcheck.py` 合成内置图与 QtPdf 可用性 import 检查（非用户文件）、业务数据中的内置品牌资源与小容量书签图标（仅可信白名单路径且受 4 MiB 上限约束）、应用生成的封面与缩略图派生缓存读取（`covers/`、缩略图缓存）以及 `backup.py` / `portable_metadata.py` / `diagnostics.py` 的应用自有 ZIP 格式；`reader_*`、`duplicate_pages._scan_cbz/_scan_pdf`、`similar_images.difference_hash_local` 与 NFO / LRC 纯解析函数是 worker 内部原语或测试用纯函数，生产不可信入口均经 `media_parse.py` 门面提交 worker。
- **Pillow 告警**：Pillow 13.0.0 尚无修复版；应用不导入 / 调用 `ImageMath`，所以当前无法通过应用路径触发该向量，但依赖库本身仍带该公告，详见「依赖与供应链」。
- **未签名构建**：v1.17.3 与 v1.17.2 公开发布的安装器与便携包均未进行 Windows 代码签名；下载后应使用 `SHA256SUMS.txt` 校验哈希并自行评估 SmartScreen 提示。
- **代理迁移失败**：Windows 凭据管理器写入失败时，本次会话仅在内存保留凭据使代理可用，并立即原子重写 `config.json` 剥离明文 userinfo（`tmdb_api_key` 同理剥离）；下次启动若凭据管理器仍不可用则需重输密码。仅当磁盘重写同时失败时旧明文才会保留到下次成功写入（日志与异常均不输出凭据）；完整备份、诊断与日志已脱敏。
- **Actions 固定策略**：GitHub Actions 全部按 40 位 commit SHA 固定并附 `# v7` 版本注释，由 Dependabot 每周跟踪 SHA 与版本更新，防止上游 major tag 移动或被篡改。
- **风险并非为零**：输入预算、URL 白名单与脱敏降低风险，但无法对第三方解码器 / 运行库漏洞或同账户恶意程序提供零风险保证；本地已解锁用户被视为可信边界内。

## 不在范围内

- 依赖项本身（PySide6、Python、Pillow、libmpv 等）的漏洞请同时反馈给对应上游；本项目会在可复现的范围内更新依赖与说明。
- 需要物理接触已解锁 Windows 账户、或依赖用户恶意修改本地数据库/JSON 配置的攻击。
- 第三方站点（DLsite、Steam、Bangumi、VNDB、TMDB）的服务条款、账号问题与内容版权问题。

本文件不构成法律意见；第三方运行库来源与许可证记录见 [docs/reference/THIRD_PARTY.md](docs/reference/THIRD_PARTY.md)。
