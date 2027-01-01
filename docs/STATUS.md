# 当前状态与发布快照

> 这是项目当前状态的快速入口。版本号以 `src/media_library/__init__.py` 为准，发布细节见对应 `releases/` 文档；本页只保留当前快照，逐项变更与历史验证记录见 [CHANGELOG.md](CHANGELOG.md)、[DECISIONS.md](architecture/DECISIONS.md) 与本地 `<local-evidence>/v1.17.3/` 证据。

## 当前正式发布：1.17.3（2027-01-01 已发布，未签名）

| 项目 | 值 |
|---|---|
| 源码版本 | **1.17.3**（2027-01-01 发布） |
| 状态 | **已发布**（2027-01-01，未签名）；R-10 随发布与回查关闭 |
| 发布页 | [v1.17.3 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3) |
| GitHub Latest | `v1.17.3` |
| Annotated tag | `v1.17.3` → `e3c4d929f181ac07edb19f4d7742903c73bae69d` |
| 平台 / 签名 | Windows 10 / 11 x64；每用户安装；无自动更新；**未签名**（`NotSigned`） |
| 数据库 / 设置 / 界面状态 schema | **v26 / v13 / v2** |
| 完整备份格式 | **v2**（兼容读取 v1）；不是数据库迁移版本 |
| 翻译 | `zh_CN` / `en` / `ja` 各 **2,401 keys** |
| 发布说明 | [releases/v1.17.3.md](releases/v1.17.3.md) |
| 构建与验证记录 | [PACKAGING.md](guides/PACKAGING.md) §6；产物目录 `<local-evidence>/v1.17.3/final-dist-release/` |

1.17.3 正式发布的本地门禁（构建源码 `6d5f021`，2027-01-01）：4 分片 **2272 executed / 2268 passed / 4 skipped / 0 failed**（`-W error`，247.7 秒；最终代码 HEAD `33d45f5` 复跑 270.5 秒），含分支覆盖率 **86.7819%**，13 个关键服务覆盖率趋势通过；Ruff check / format（585 files）、mypy（304 个源码文件）、架构守卫、发布元数据、仓库指标（304 / 169 / 211）与仓库卫生通过。冻结构建、冻结 `--self-check` / worker IPC、隔离安装 / 升级 / 卸载验证（`INSTALL VERIFY: PASS`）与构建来源预检通过。发布提交 `e3c4d92` 的 GitHub Actions CI run [`53119026288`](https://github.com/RapidClimb/media-library/actions/runs/53119026288) 两个必需 job 均成功；发布后 GitHub API 回查 `releases/latest = v1.17.3`，三个资产的名称 / 大小 / SHA-256 digest 与本地一致，详见 [PACKAGING.md](guides/PACKAGING.md) §6 与 [releases/v1.17.3.md](releases/v1.17.3.md)。

已上传至 v1.17.3 Release 的冻结产物（2027-01-01 重建）：

| 文件 | 大小（字节） | SHA-256 |
|---|---:|---|
| `MediaLibrary-Setup-1.17.3.exe` | 96,267,941 | `c99223637be8de44fae7fcccd28e4bc2ae40477cbc14823f1f2d30fbf9cfd77b` |
| `MediaLibrary-1.17.3-portable.zip` | 136,431,464 | `9ee7070f4e081b9f3a8ddce72f41207d2d17223f44338f0d726d5b4a899f0211` |
| `SHA256SUMS.txt` | 195 | `31422af8ff17b04870f1840432cb3add44ae54c5d32cec4b09fb025160f61fc7` |

## 上一正式发布（v1.17.2，2026-12-26，未签名）

| 项目 | 值 |
|---|---|
| 版本 | **1.17.2**（2026-12-26 发布；已被 v1.17.3 取代，历史记录不改写） |
| 发布页 | https://github.com/RapidClimb/media-library/releases/tag/v1.17.2 |
| Annotated tag | `v1.17.2` → `a4ff250e1e875cd93a7368a739421453cd76943e` |
| 签名状态 | **未签名**（`NotSigned`） |
| 平台 | Windows 10 / 11 x64；每用户安装；无自动更新 |
| 发布说明 | [releases/v1.17.2.md](releases/v1.17.2.md) |
| 发布与构建记录 | [PACKAGING.md](guides/PACKAGING.md) §6 |

发布资产（未签名）：

| 文件 | 大小（字节） | SHA-256 |
|---|---:|---|
| `MediaLibrary-Setup-1.17.2.exe` | 95,058,672 | `fa6b99ef1588fa93b3ecab2d78d7ad41a15e89cd8664e7ecf57b603fce82de99` |
| `MediaLibrary-1.17.2-portable.zip` | 135,090,069 | `36367e78495f35c3d02cfaee45d5b3e728f920c2d4ac3e53ffe48284c28efc7a` |
| `SHA256SUMS.txt` | 195 | `af9ed4fb671e86322f3f76f4eae40bb3672256b7a170bd1b861abd67485ddbf6` |

## 当前基线

- 当前开发基线：数据库 schema **v26**（忽略隐藏 `is_ignored` 与操作日志迁移）、设置 schema **v13**、界面状态 schema **v2**；完整备份包格式为 v2（备份包格式版本，不是数据库迁移版本）。
- 工作流：已接入 workflow-kit 1.0.0（Tier B；PowerShell 维护脚本只使用 `pwsh`），采纳记录与例外见 [工作流采纳记录](workflow/ADOPTION.md)。
- 以下文件 / 测试计数由 `scripts/repo_metrics.py --write` 生成，请勿手工修改：
<!-- repo-metrics:start -->
- 源码 Python 文件：**304**（其中 `ui/`：**169**）
- `tests/test_*.py` 测试文件：**211**
<!-- repo-metrics:end -->
- 运行时依赖：**Python 3.14+**（`requires-python = ">=3.14"`；当前 CI 只验证 3.14）；冻结构建使用官方 Python 3.14.11、PySide6 6.12.1、libmpv 1.0.8（固定 `libmpv-2.dll` 哈希 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`）。
- Ruff check / format、mypy、架构守卫、仓库指标、发布元数据与仓库卫生通过；V1 口径的全量 4 分片、覆盖率趋势与关键 UI 门禁在 1.17.3 正式发布继续使用相同门禁与固定 4 个环境跳过。
- 1.17.2 正式发布本地干净环境全量 pytest：**1706 passed / 4 skipped**（`-W error`，661.42s）；总体分支覆盖率 **86.61%**，13 个关键服务回退均在 1.0 个百分点阈值内。
- 1.17.2 的 GitHub Actions：发布提交 `a4ff250` 的 tag 触发 CI run `51930491116`；发布后文档提交 `ee08e04` 的 CI run `51934953468` 均通过。
- 1.17.2 的 `SHA256SUMS.txt`、GitHub Release 资产 digest、冻结自检与隔离安装 / 升级 / 卸载验证均已回查一致。

## 1.17.3 更新重点

- 数据安全与恢复：Operation Journal、完整恢复 / 单库恢复持久回滚快照、启动自动 rollback、相对路径恢复标记与 `applied` / `rolled-back` 终态、Journal `apply-complete` / `rollback` 幂等证据；备份 / 恢复 / 迁移前备份 / 启动恢复共用跨进程锁；GUI 单实例锁与应用级维护模式；恢复成功后自动关闭重启。
- 凭据与隐私：代理凭据与 TMDB Key 存入 Windows 凭据管理器；普通设置保存不再误删凭据；网络页保留同账号已存密码，凭据库不可读时拒绝空密码覆盖；完整备份边界剥离历史明文 TMDB Key 与代理 userinfo。
- 本地状态与任务生命周期：播放音量 / 活动记录 / 界面布局 JSON 损坏或不可读时先保留 `.corrupt-*` 备份；设置页存储任务运行期间阻止关闭；主窗口关闭等待 `TaskCenter.shutdown()` 成功；扫描逐根 / 逐条协作取消；PDF 排队旧任务跳过。
- 架构与解析边界：不可变分类注册表、页面 / 表面契约、组合根与窄 Protocol、统一错误与缓存合同、UserDataSpec、Test World；用户媒体解析进入 worker 进程并受协议预算约束；PDF / 文档 / 图片批量处理保留资源上限。
- 测试与架构门禁：新增回归测试，私有控件引用基线不增加；4 分片全量测试、覆盖率趋势、架构守卫、仓库卫生与发布事实校验持续运行。
- 2027-01-01 审阅修复：完整恢复 / 回滚拒绝目录链接目标；恢复成功后强制关闭且不记录旧游戏会话；维护模式暂停游戏计时器，回滚失败后关闭设置对话框即退出；数据库回滚使用原始 SQLite 连接；`--self-check` 共享 GUI 单实例锁；`gui.py` 延迟加载 Qt / UI；WorkerLane 写入超时与响应发布竞态修复；安装验证固定 `MEDIA_LIBRARY_HOME`、校验报告 home 与路径引号；构建 marker 记录来源提交，发布预检校验冻结输入，`release.ps1` 支持 `-Python`。
- 2027-01-01 第二轮复审修复：跨版本回滚按快照原始 schema 恢复并校验后再由启动迁移；构建清单绑定安装器与便携包实际字节，未跟踪文件计入 dirty；worker 取消控制帧有界写入、超时请求标记与 generation 安全 detach；自检持锁写报告并容忍 `app` 导入失败；恢复后关闭增加 1.5 秒可见窗口兜底退出。
- 维护脚本安全边界：维护脚本的递归删除统一经 `SafeRemoval.ps1` 守卫（Python 经 `safe_removal.py` 桥接）；构建、安装验证、环境引导、worker 验证、UI 审计与基准脚本不再直接递归清理调用方目录，并新增守卫回归测试。

## 仍需关注（不阻塞 1.17.3 使用）

- **Pillow Dependabot #44（中危）**：`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`，Pillow 13.0.0 的 `ImageMath` 可触发硬件异常；当前代码不使用 `ImageMath`，PyPI 暂无修复版。安全审计 workflow 保留显式忽略，上游修复后升级 Pillow 并移除忽略。
- DNS 重绑定不是完全防御范围；实际使用代理时目标解析由代理完成。
- 第二台干净 Windows 机器验证按既有决定暂缓。
- 不要使用含固定哈希正文的 `release.ps1 -Publish` 发布；使用冻结发布脚本并检查 `docs/releases/` 与 `SHA256SUMS.txt` 一致。
- **已无未关闭的 `open` 风险**：**R-10**（V4 远端 CI / tag / Release 与全链路验证）已随 1.17.3 发布、Latest 与资产 digest 回查关闭；**R-38** 已随 2027-01-01 候选重建与 V3 复验关闭；**R-27** 已随 V2/V3 关闭，**R-37** 已随 2026-12-31 安全守卫收尾后的重建验证关闭；`accepted` 延期风险仅剩 **R-02**（真实 ACL / 磁盘满原生故障注入环境限制）与 **R-11**（真实 OneDrive / WOF / DEDUP 样本限制），须在发布说明中披露。
