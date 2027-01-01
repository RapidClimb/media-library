<!-- workflow-kit-adoption:start -->
<!-- workflow-kit-version: 1.0.0 -->
# 项目工作流采纳记录

> 通用标准：`ENGINEERING_WORKFLOW.md`；AI 协议：`AI_HANDOFF_PROTOCOL.md`
> 本文件是项目自己的采纳与例外记录。模板内容由工作流套件初始化生成；请不要删除顶部的采纳标记。
> 最近更新：`2027-01-02`　初始化记录人：`RapidClimb`

## 1. 基本信息

| 项 | 值 |
|---|---|
| 项目 / 仓库 | Media Library（`RapidClimb/media-library`） |
| Owner | RapidClimb |
| 版本控制 / 远端 | Git / GitHub（`origin` 为 `https://github.com/RapidClimb/media-library.git`） |
| PowerShell 工具链 | PowerShell 7（`pwsh`）only；Windows PowerShell 5.1 / `powershell.exe` 禁用 |
| 工作流套件版本 | 1.0.0 |
| 通用标准版本 | v1.0 |
| 目标等级 | Tier B |
| 当前类型配置 | minimal |
| 当前阶段 / 迁移状态 | Owner 已确认 WF-01–WF-03；PR #19 已合并（merge commit `ce6553c`）；`Workflow check` 已设为 `main` 必需检查；未发布 |
| 下次复查日期 | 2027-01-08 |

## 2. 文档与单一事实来源

| 事实类型 | 唯一来源 | 状态 / 备注 |
|---|---|---|
| 当前状态页 | `docs/STATUS.md` | 发布版本、开放风险、基线与稳定证据入口 |
| 版本唯一来源 | `src/media_library/__init__.py::__version__` | `pyproject.toml` 动态读取；项目版本 1.17.3 |
| 更新日志 | `docs/CHANGELOG.md` | 历史发布记录不改写 |
| 发布说明 | `docs/releases/vX.Y.Z.md` 与 GitHub Release | 正式发布事实与资产校验 |
| 交互与视觉规范 | `docs/INTERACTION_SPEC.md` → `docs/architecture/DESIGN_SYSTEM.md` | 入口为指针；唯一权威内容仍是现有设计系统 |
| 技术方案 / 研究记录 | `docs/plans/` | 只依据 `accepted` 且未过期方案实现 |
| 架构 / 决策 | `docs/architecture/`（ARCHITECTURE、DECISIONS、DEPENDENCIES、DESIGN_SYSTEM 等） | 沿用现有文档层级与事实锚点 |
| PR 模板 | `.github/PULL_REQUEST_TEMPLATE.md` | 保留项目原模板；未覆盖 |
| 工作流入口 | `docs/workflow/README.md` | 套件管理 |
| 工作流标准与 AI 协议 | `docs/workflow/*.md`、`docs/workflow/templates/` | 套件管理 |
| 本机路径白名单 | `.workflow-kit/config.json` | 仅开发环境路径；逐项登记前缀、准确文件清单和原因；不含历史证据前缀；配置随仓库提交，CI 与本地共用同一白名单 |

> 当前文档中的历史本机证据路径已改写为 `<local-evidence>/...` 占位符（不是仓库路径，不保证外部可访问）；具体旧路径见 Git 历史。当前事实以 CI、Release 与仓库内稳定文档为准。

## 3. 分支、评审与合并

| 设置 | 值 / 位置 | 备注 |
|---|---|---|
| 受保护分支 | `main` | 沿用现有 GitHub 保护：变更须经分支 + PR |
| 必需检查 | 项目既有：`Test (Windows, Python 3.14)`、`Package and frozen self-check (Windows, Python 3.14)`；新增：`Workflow check` | 2027-01-02 按 Owner 授权将 `Workflow check`（GitHub Actions app id 15368）加入 `main` 必需检查；原有两项及其他保护字段保持不变 |
| 合并前必须与主分支同步 | 按现有仓库保护 | 本轮未改变 |
| 管理员同样受保护 | 按现有仓库保护 | 本项目现有规则要求管理员同样受约束 |
| 必需人工批准数 | 0（单人维护；见 WF-01） | Owner 已确认（2027-01-02） |
| 合并队列 | 按 GitHub 仓库当前实际设置 | 本轮未核实 / 未改变 |
| 合并策略 | 由 Owner 在 GitHub 设置中决定 | 本轮未改变 |
| 禁止强推 / 删除分支 | 按现有 `main` 保护 | 本轮未改变 |
| `v*` tag 保护 | 由 Owner 在 GitHub 核实并维护 | 本轮未改变 |
| 自动删除已合并分支 | 按 GitHub 仓库当前实际设置 | 本轮未改变 |
| CODEOWNERS / 路径评审 | 暂无 | 单人项目 |

**评审政策说明：**

- 独立评审者 / 可用情况：暂无第二位人类评审者；Owner 自审并承担风险。
- 单人维护例外（required approvals = 0）：WF-01。
- AI 辅助评审边界：AI 只作预审 / 建议，不计作独立人工批准。

## 4. 测试与 CI

- 项目自己的必需检查与命令：`Test (Windows, Python 3.14)`、`Package and frozen self-check (Windows, Python 3.14)`，均由 `.github/workflows/ci.yml` 执行；命令与分片说明见 `CONTRIBUTING.md`。
- 接手快照：`pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .`（只读，不替代核对）。
- 工作流与文档本地检查：`pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .`（自动调用 `check-docs.ps1`）。
- 局部 / 快速检查与测试命令：Ruff / format、mypy、与改动相关的 pytest（`-W error`、离屏）、`scripts/repo_metrics.py --check`、`scripts/check_architecture.py --check`、`scripts/check_release.py`、`scripts/check_repo_hygiene.py`；完整命令与解释器环境见 `CONTRIBUTING.md`。
- 完成级重型回归命令（合并前必跑）：全量 4 分片 pytest（`python scripts/run_test_shards.py --workers 4 --coverage-json coverage.json`，`-W error`）、Ruff、mypy、架构 / 发布元数据 / 仓库卫生、quick UI 预算、UI 布局冒烟、冻结构建与 `--self-check`、冻结 worker IPC、隔离安装 / 升级 / 卸载验证；具体见 `CONTRIBUTING.md`、`docs/guides/PACKAGING.md`。
- 发布级验证命令（适用时）：按发布检查单和 `docs/guides/PACKAGING.md` 执行；本任务不发布，不重跑发布上传。
- 常用工具入口：`scripts/workflow/context.ps1`、`scripts/workflow/check-workflow.ps1`、`scripts/workflow/check-docs.ps1`、`scripts/bootstrap_release_env.ps1`、`packaging/build.ps1`、`packaging/verify_install.ps1`、`scripts/publish_frozen_release.ps1`、`scripts/SafeRemoval.ps1`。
- PowerShell 7 验证：`pwsh --version`；所有项目 `.ps1` 首部包含 `#requires -Version 7.0`；CI 只调用 `pwsh`。
- 工具版本 / 环境固定方式：Python 3.14.11 独立环境（由 `scripts/bootstrap_release_env.ps1` 创建）；PySide6 6.12.1、PyInstaller 6.22.3、Inno Setup 7.1.1、libmpv 1.0.8（固定 SHA-256）；dev 依赖固定 `pytest` / `ruff` / `mypy` / `coverage` 版本。
- 离线 / 隔离测试：测试通过 fixture / fake transport / fake HTTP 注入，不访问真实凭据或在线服务；播放与自检使用隔离的 `MEDIA_LIBRARY_HOME`；不触碰真实媒体、真实安装目录或真实用户凭据。
- 已知不稳定测试与修复跟踪：当前无登记的未关闭不稳定测试；如发现，按项目约定记录并修复，不靠重跑掩盖。
- 允许的临时跳过 / 例外编号：见第 7 节；项目固定 4 个环境跳过与已接受风险 R-02 / R-11 仍按 `docs/STATUS.md` 记录。
- 失败日志 / 产物保留位置与期限：CI 产物按 `.github/workflows/ci.yml` 的设置保留（14 天）；正式发布证据保留在 GitHub Release / 仓库发布说明；本地证据仍留在忽略目录作辅助。

## 5. 发布

| 项 | 值 |
|---|---|
| 版本规则 | SemVer；版本只在准备发布时提升，且由 Owner 明确指定 |
| 版本命名 / 发布授权 | Owner 专属；AI / 贡献者不得自行命名、补全或提升版本 |
| 发布准备 PR 约定 | 按 `CONTRIBUTING.md` 的项目发布流程与 `docs/workflow/templates/RELEASE_CHECKLIST_TEMPLATE.md`；发布范围冻结 |
| tag 形式与命名 | annotated tag `vX.Y.Z`，由 Owner 指定并授权；已发布 tag 不移动、不删除 |
| 发布工作流 / 触发方式 | 现有 CI 在推送 / tag 上运行测试与冻结冒烟；正式产物由固定环境的本地冻结构建 + `scripts/publish_frozen_release.ps1` 预检并在 Owner 授权后发布（见 WF-02） |
| 受保护环境（名称、审批人） | 当前通过本地冻结预检 + Owner 逐次授权；无 GitHub 受保护发布环境审批（见 WF-02） |
| 正式资产来源 | 固定 Python / PySide6 / PyInstaller / Inno Setup 环境的冻结构建；构建清单与来源预检绑定安装器与便携包，发布前回查 GitHub Release 与资产 digest |
| 代码签名状态 | 未签名（`NotSigned`）；已在发布说明中披露，历史接受风险见 `docs/STATUS.md` |
| 发布说明 / 证据位置 | `docs/releases/vX.Y.Z.md`、GitHub Release、CI 运行链接、`docs/guides/PACKAGING.md` §6 |
| 回滚预案 / 备份与恢复 | 项目发布说明与备份 / 恢复机制包含数据备份、恢复回滚与验证；发布前必须有回滚路径（见发布检查单） |
| 旧版本 hotfix 政策 | 从对应发布点建立修复分支或按项目政策处理；不移动已发布 tag / Release；新版本由 Owner 明确命名 |

## 6. 交接与 AI 接手

| 项 | 值 |
|---|---|
| 稳定交接文件 | `.local/v1.17.3/execution/HANDOFF.md`（工具以 `.workflow-kit/MANIFEST.json` 的 `handoffPath` 为准） |
| AI 必读入口顺序 | 先运行 `scripts/workflow/context.ps1` 只读快照；再读 `AGENTS.md` → `docs/workflow/README.md` → 本记录 → `docs/STATUS.md` → `CONTRIBUTING.md` → 按任务读取 `docs/plans/` 有效方案 / `docs/INTERACTION_SPEC.md` → 当前交接 |
| 交接格式与长度 | 使用 `docs/workflow/templates/HANDOFF_TEMPLATE.md`；只保留当前有效内容，建议不超过约 80 行 |
| 本项目的安全清理入口 / 受管根 | `scripts/SafeRemoval.ps1` 的 `Remove-SafeTree`；受管根为项目 `.local`、`build` 及显式指定的构建临时根；详见 `AGENTS.md` |

## 7. 已接受的例外与风险

| 编号 | 例外 / 风险 | 原因 | 缓解与检测 | 接受人 / 日期 | 复查日期或升级条件 |
|---|---|---|---|---|---|
| WF-01 | 必需人工批准数为 0（单人维护） | 项目只有 Owner 一名维护者，没有第二位合适的人类评审者 | 保留必需 CI；Owner 自审并承担风险；AI 预审仅作辅助；引入评审者后改为至少 1 个批准 | Owner（RapidClimb）/ 2027-01-02 | 2027-01-08 / 引入第二评审者时 |
| WF-02 | 正式产物由本地受控冻结构建，而非 tag 触发的受保护 CI 最终构建 | 沿用项目已发布流程；本任务不改发布链、不发布 | CI 在提交 / tag 上运行测试与冻结冒烟；本地固定环境构建、来源与资产绑定预检；发布前回查 GitHub Release；改动发布链另立方案 | Owner（RapidClimb）/ 2027-01-02 | 下一次正式发布前 / 2027-01-08 |
| WF-03 | 新增 `Workflow check` 尚未设为 GitHub 必需检查；合并队列 / tag 保护等远端设置待核实 | 本轮只做本地接入与验证，远端设置变更需 Owner 单独授权 | 本地完整运行 `check-workflow.ps1`；合并前由 Owner 配置为必需检查并核对实际保护设置；配置前不宣称已受平台门禁保护 | Owner（RapidClimb）/ 2027-01-02 | 2027-01-08 / 下一次合并前 |

> 没有复查日期的长期例外不算正式接受。项目既有风险 R-02、R-11 与未签名发布等披露仍以 `docs/STATUS.md`、发布说明和项目风险记录为准；本次接入不改变它们的接受状态。

> 2027-01-02 执行更新：按 Owner 授权，已将 `Workflow check` 加入 `main` 必需检查，原有两项必需检查与其他分支保护字段保持不变。WF-03 中“尚未设为必需检查”部分已解决；tag 保护经只读核对当前未配置、无仓库规则集，合并队列尚未核实，由 Owner 在下一次合并前继续核对；复查日期不变。

## 8. 套件升级记录

| 日期 | 旧版本 → 新版本 | 变更摘要 | 相关 PR | 复查人 |
|---|---|---|---|---|
| 2027-01-01 | — → 1.0.0 | 首次接入：PowerShell 7 迁移、文档路径治理、工作流检查与接手工具、Tier B | #19 | Owner（RapidClimb） |

## 9. Owner 确认

- 结论 / 备注：Owner 已确认本采纳记录与 WF-01–WF-03；本地接入与验证已完成，PR #19 已合并（merge commit `ce6553c`）；`Workflow check` 已配置为 `main` 必需检查；未发布。
- 签名（姓名即可）：RapidClimb
- 日期：2027-01-02

<!-- workflow-kit-adoption:end -->
