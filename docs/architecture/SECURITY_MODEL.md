# 安全模型与信任边界

> 本文记录 1.17.3 已发布版本与更早发布版本共同适用的安全模型、信任边界、已实施控制与残余风险。它不构成零风险承诺；具体报告流程与当前状态以 [../../SECURITY.md](../../SECURITY.md) 和 [../STATUS.md](../STATUS.md) 为准。

## 1. 范围与资产

Media Library 是本地优先、无遥测的 Windows 桌面媒体馆藏工具。需要保护的主要资产：

- 本机媒体文件、封面、书签图标、数据库（`library.db`）与用户设置（`config.json`）。
- Windows 凭据管理器中的 TMDB API Key / Read Access Token（目标 `MediaLibrary/tmdb-api-key`）与自定义代理凭据（目标 `MediaLibrary/proxy-credentials`）。
- 完整备份 `.mlfull.zip`、元数据 JSON 导出 / 导入与便携元数据包。
- 诊断包与日志中的本机路径、标题、文件名及脱敏后的设置摘要。
- 发布构建输入与发布产物：Python 安装包、PySide6 / Pillow / PyInstaller / python-mpv、libmpv 运行库与 GitHub Actions 工作流。

## 2. 信任边界与参与者

| 边界 | 可信程度 | 说明 |
|---|---|---|
| 已登录 Windows 用户与本地文件系统 ACL | 信任 | 能修改本地数据库、配置或替换安装目录的同用户代码不在防御目标内；应用不提升权限、不写系统目录。 |
| Windows 凭据管理器 | 信任 | 只对当前 Windows 用户可用；应用通过系统凭据接口存取，不把凭据写入项目仓库或公开日志。 |
| 用户选择的媒体目录 / 归档 / 元数据文件 | **不可信输入** | 文件名、路径、图片、文档 XML、字幕、CBZ / ZIP / EPUB、导入 JSON 都按可能畸形、超大或带路径穿越 / 链接重解析点的数据处理。 |
| 在线来源与更新服务 | **不可信远程响应** | 仅按用户配置手动访问固定 HTTPS 白名单主机；对响应体、重定向、封面 URL 与字段长度做校验。 |
| 代理与 DNS 环境 | 部分不可信 / 已文档化残余风险 | 代理配置归用户；直连与代理绕过时做本地公网 DNS 校验，但不固定连接级 IP；HTTPS 代理由其代理解析目标主机。 |
| 后台任务与 worker | 非沙箱边界 | W1 独立 `media_worker.py` 承接全部用户不可信媒体解析入口（书籍加载与漫画页探测、文本 / 字幕抽取、本地元数据归档 / NFO / ComicInfo / LRC、图片解码 / 预览 / 封面 / 书签图标 / 相似图片、重复页扫描、PDF 离屏 QtPdf 探测 / 渲染、LRC 读取）；客户端为 2 槽懒启动进程池（PDF 操作按路径 + 大小 + mtime_ns 哈希固定亲和同一槽，其他操作按负载分配，超时 / 取消仅终止并重启对应槽）；只接受白名单操作与绝对普通文件路径（客户端 `abspath` 不解析链接，worker 以 `regular_file_stat` 拒绝 symlink / junction / 未知 reparse）、不联网、不读配置 / 凭据、环境变量白名单、长度先验的二进制尾帧协议与按操作业务预算、超时 / 输出上限、崩溃或超时 kill 重启、取消通知与限时关闭回收全部子进程；漫画页在 worker 内经 Pillow 有界完整解码为无损 PNG，封面与相似图只消费派生缩略图。PDF 文档句柄仅在 worker 槽内短期常驻（每槽 LRU 最多 2 份，键含绝对路径 + size + mtime_ns，文件变化或退出即关闭释放；主进程不持有 PDF 句柄），页数上限 10,000、单页渲染 12 MP / 4096 边上限，失败返回结构化状态与安全错误码、不折叠为静默空值。其余后台任务仍为同进程线程 / Qt 异步任务，共享用户权限与网络；整个边界不是 OS 权限沙箱。 |
| 发布供应链 | 外部输入 | 固定版本与哈希、失败关闭校验、最小 CI 权限、Dependabot 与 `pip-audit`；GitHub Actions 全部固定到完整 commit SHA（附 `# v7` 版本注释供 Dependabot 周更）。 |

## 3. 威胁与控制矩阵

| 威胁 | 已实施控制 | 回归测试 | 残余风险 |
|---|---|---|---|
| 恶意远程 URL / SSRF / 明文降级 | `metadata/url_safety.py` 仅允许 HTTPS；主机精确或 `.suffix` 白名单；拒绝 userinfo、非 443、IP 字面量、IDN / 非 ASCII、尾点、反斜杠、控制字符、fragment；直连或代理绕过时本地 DNS 全部 `is_global`；重定向逐跳复核且最多 10 跳；读取 `max_bytes + 1`。更新检查 API 仅 `api.github.com`，资产初始仅 `github.com`，重定向仅 `github.com` 与显式 GitHub CDN 主机。 | `test_cover_url_safety.py`、`test_network_policy.py`、`test_credentials.py` | DNS 重绑定窗口；HTTPS 代理目标解析由代理侧完成。 |
| 凭据泄露到配置 / 备份 / 诊断 / UI | TMDB 与代理凭据存 Windows 凭据管理器；配置仅存脱敏代理地址；临时字段 `repr=False`；运行时组装编码 URL；设置页密码框不回显；完整备份、诊断包与日志脱敏；旧内联 userinfo 首次加载迁移并在备份二次剥离，历史明文 `tmdb_api_key` 也在备份快照边界移除。 | `test_proxy_credentials.py`、`test_credentials.py`、`test_diagnostics.py`、`test_window.py`、`test_diagnostics.py::test_redact_text_masks_paths_url_credentials_and_secrets` | 凭据管理器迁移持续失败时仅本次会话内存保留凭据，磁盘明文立即剥离（仅磁盘重写也失败时残留到下次成功写入，重启后凭据库仍不可用需重输）；同用户可读本地凭据管理器，本地已登录用户视为可信。 |
| 压缩炸弹 / 畸形归档 / 资源耗尽 | 图片与漫画解码 48 MP 上限，漫画页在 worker 内经 Pillow 完整解码并以无损 PNG 回传；协议控制头 1 MiB 上限，二进制尾按操作预算先校验声明长度再读取（文本结果 128 MiB、图像 128 MiB、漫画单页 64 MiB），截断 / 超限立即协议错误；完整备份 50,000 条目 / 2 GiB 解压上限 / manifest 16 MiB；元数据导入 32 MiB、表 / 行 / 字段 / 嵌套 / 字符串值上限；XML 节点 / 深度 / 文本预算；字幕 / LRC 线性有界解析；EPUB 目录 4,000 锚点 / 16 文档 / 4 MiB；CBZ 归档条目 / 图片页 / 加密条目 / 解压总量 / 单页 / 探测头部与累计预算。 | `test_hardening_regressions.py`、`test_metadata_import_bounds.py`、`test_xml_parsing_limits.py`、`test_subtitle_parser_linear.py`、`test_comic_input_budget.py`、`test_reader.py`、`test_image_limits.py`、`test_worker_payload_channels.py` | 预算降低资源耗尽面，但不构成对所有算法复杂度 / 解码器漏洞的保证；超大合法文件可能被拒绝。 |
| 路径穿越 / Windows 链接与保留名 | 备份 manifest 仅接受白名单路径，拒绝 `..`、反斜杠、盘符、空段、Windows 保留设备名（`CON` / `PRN` / `AUX` / `NUL` / `COM1-9` / `LPT1-9` / `CONIN$` / `CONOUT$`）、尾点 / 尾空格与非法字符；备份创建与恢复不跟随符号链接 / junction / 未知重解析点；恢复 / 回滚替换 `covers/`、`bookmark_icons/` 前要求数据目录与目标为真实目录，数据库回滚覆盖使用不自动迁移的原始连接；媒体发现与本地 reads 使用 `walk_without_links` / 不跟随链接的 stat；手动封面仅接受纯文件名；worker 客户端以 `abspath` 规范化入参且不解析链接，由 worker 末端 `regular_file_stat` 拒绝 reparse 文件，目录侧车枚举做过滤。 | `test_security_regression.py`、`test_full_backup_and_metadata_import.py`、`test_full_backup_v2.py`、`test_restore_hardening.py`、`test_link_boundaries.py`、`test_hardening_regressions.py`、`test_worker_payload_channels.py` | 透明云占位 / WOF / DEDUP 重解析点按设计允许；不处理同一用户恶意替换本地文件或父目录 TOCTOU。 |
| 恶意更新响应 / 更新供应链 | 更新检查仅用户手动触发；响应大小 / 长度 / 版本格式 / release 与资产 URL 均校验；SHA256SUMS 解析按 basename 精准匹配且不接受非 GitHub 资产 URL；CI libmpv 抓取校验主机、资产 digest 或显式 SHA-256 与归档 / 成员预算；Python 安装包固定 SHA-256；构建产物记录来源提交 / 脏状态 / 工具链，冻结发布预检校验来源为 HEAD 祖先且冻结输入未变化，并通过 `build-manifest.json` 绑定安装器与便携包实际大小 / SHA-256（未跟踪文件计入 dirty）。 | `test_phase7_update.py`、`test_network_policy.py`、`test_supply_chain.py`、`test_release_hardening.py` | CI smoke 使用滚动 libmpv，仅用于冒烟不进入正式发布资产；上游 Action 新版本供应链更新依赖 Dependabot 周更人工审阅。 |
| 依赖漏洞 | 运行时依赖、测试工具与 PyInstaller 精确固定，构建后端 `setuptools` 固定为 84.2.1，Inno Setup 要求 7.x（本轮以 7.1.1 验收）；每周 `pip-audit` + Dependabot；当前唯一已知 Pillow `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9` 无修复版，应用不使用 `ImageMath`，以带复查日期与移除条件的单一 ignore 跟踪。 | `test_supply_chain.py`、`test_ci_alignment.py`、`test_release_hardening.py` | 上游漏洞出现到修复 / 升级之间的时间窗；第三方组件漏洞需同时反馈上游。 |
| 错误消息 / 日志 / 活动记录泄露 | 网络传输异常只展示异常类型，不回显 URL、query 或原始异常文本；诊断与活动错误脱敏；封面非法 URL 只记来源与 ID；凭据相关日志不含密码。 | `test_security_regression.py`、`test_diagnostics.py`、`test_online_metadata.py`、`test_activity.py` | 用户自行分享日志 / 截图仍可能包含路径或标题，分享前需检查。 |
| 备份恢复破坏 / 数据不一致 | 完整备份先写一致快照、记录 SHA-256、写后校验、恢复前安全备份与失败回滚；完整恢复与单库恢复均接入 Journal 并持久化回滚快照（`backups/restore-rollback`）与外部原子标记（`active-restore.json`），支持进程内失败回滚（含数据库全表内容摘要校验；旧 schema 快照按原始 schema 校验后由启动初始化迁移）和启动自动回滚中断现场（已提交完成恢复凭标记 `applied` / Journal `done`、已回滚恢复凭 `rolled-back` 幂等收尾；GUI 单实例锁与备份 / 恢复 / 启动恢复共用跨进程互斥锁，恢复前进入应用级维护模式停止 TaskCenter 作业并暂停游戏计时写入；恢复成功后强制退出且不记录旧游戏会话，回滚失败后关闭设置对话框即退出；备份也取同一锁，防并发交叉操作与备份内容错配），无法自动回滚时拒绝启动并提示用安全备份人工恢复；导出 / 便携导出原子替换并在 Journal 对账中校验目标完整性；恢复拒绝非白名单条目、目录链接目标、损坏校验和与超限包。 | `test_backup.py`、`test_full_backup_and_metadata_import.py`、`test_full_backup_v2.py`、`test_restore_atomicity.py`、`test_restore_hardening.py`、`test_operation_journal.py`、`test_task_boundary.py` | 备份包不含媒体文件、不加密；磁盘损坏或用户误删仍依赖系统备份策略；真实 ACL / 只读 / 磁盘满故障注入边界见 R-02。 |
| 后台任务 / worker 越权 | W1 `media_worker` 独立子进程仅按版本化二进制尾帧协议接受操作白名单与受限路径 / 参数，先校验控制头与 `binary_length` 再读二进制体，不读凭据 / 配置、不直接联网、不写文件，环境变量白名单剔除代理与密钥；客户端 stdin 写入与取消控制帧受超时 / grace 约束、阻塞写入可被 watchdog 终止，超时请求按 generation 丢弃迟到响应，响应与失败在 pending 锁内发布，超时 / 退出 / 崩溃 kill 并在下一请求重启，客户端关闭清理子进程且不等待阻塞写锁。生产用户不可信媒体解析入口均经 worker，漫画页在 worker 内解码为无损 PNG；主进程仅保留网络提供方响应解析、自检合成资源、可信内置品牌 / 书签图标、派生缓存读取与应用自有备份 / 导出 ZIP（理由与上限见 `SECURITY.md`），封面与相似图缩略图失败不回退原图直读。其余后台任务仍同进程且不提升权限、不绕过服务层校验。 | `test_media_worker.py`（帧 / 版本 / 未知 op / 路径 / 超时 kill / 重启 / 并发 / 解析一致 / 缩略图 / 图片与本地文档操作）、`test_worker_payload_channels.py`（二进制尾帧 / 业务预算 / 漫画安全解码 / 协议异常）、`test_worker_lanes.py`（多槽并发 / 超时与取消隔离 / 限时关闭 / 无残留进程）、`test_worker_write_hardening.py`（阻塞写入、取消通知有界等待、关闭与 generation 保护）、`test_media_worker_pdf.py`（PDF 缓存 / 预算 / 结构化错误 / 虚拟化与重试）、`test_cover_loader_security.py`、`test_similar_images_dialog_async.py`、`test_reader_dialog.py`（异步加载 / 关闭丢弃迟到结果 / PDF worker 渲染）、`test_activity.py`、`test_tasks.py`、`test_task_boundary.py`、`test_ui_*` 任务取消 / 关闭用例 | 进程隔离用于崩溃 / 资源回收，不是权限沙箱；有意保留的可信 / 网络响应 / 派生缓存 / 应用自有格式路径已列于 `SECURITY.md`；W1 残余风险 R-17 已在批次 C4 最终安全复查后关闭。 |

## 4. 数据与备份范围

- **完整备份**：`library.db`、脱敏后的 `config.json`（不含 TMDB Key、代理凭据或旧内联 userinfo）、`playback_volumes.json`、`covers/`、`bookmark_icons/`。不包含媒体文件、日志、活动 / 引导 / 待办任务 / 自检状态，也不包含 Windows 凭据管理器内容。
- **完整恢复与单库恢复**：完整恢复校验 manifest 格式 / 版本 / 白名单路径 / Windows 文件名安全 / 大小与 SHA-256；两者恢复前均创建安全备份、写入 Journal 并持久化回滚快照，支持失败自动回滚与进程中断后的启动自动回滚。
- **元数据 JSON 导出 / 导入**：仅元数据、标签、书签、合集与播放 / 阅读状态；不含媒体文件与凭据；导入有 32 MiB 文件、表 / 行 / 字段 / 嵌套 / 字符串长度上限，FTS 与数据库事务保持原子。
- **诊断包**：只含白名单摘要与脱敏日志尾部，不含数据库、媒体、标题、文件名或绝对路径。
- **便携元数据包**：仅导出所选条目的元数据与可选 XMP 侧车，不改写源媒体文件。

## 5. 发布安全状态与回顾

- **当前正式发布**：v1.17.3（2027-01-01，未签名，Windows 10 / 11 x64）；annotated tag `v1.17.3` → `e3c4d92`，[v1.17.3 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3) 与 GitHub Latest 均为 `v1.17.3`；最终冻结构建、构建来源校验、隔离验证与 CI run `53119026288` 通过，R-10 已关闭。
- **上一正式发布**：v1.17.2（2026-12-26，未签名）的 tag、Release、资产与 `docs/releases/v1.17.2.md` 保持历史事实，不因新版本发布而改写。
- **验证口径**：日常安全回归命令与证据见 [../../SECURITY.md](../../SECURITY.md) 的「安全测试与发布门禁」；阶段 5 V1 发布前必须执行全量门禁。本页与 `SECURITY.md` 不包含任何针对未修复漏洞的利用步骤；Pillow 条目仅记录受影响模块与规避事实。
- **公开承诺边界**：不提供零风险保证。安全取决于持续依赖更新、用户保护本地账户与备份文件、以及发布校验流程。
