<!-- workflow-kit-adoption:start -->
<!-- workflow-kit-version: {{KIT_VERSION}} -->
# 项目工作流采纳记录

> 通用标准：`ENGINEERING_WORKFLOW.md`；AI 协议：`AI_HANDOFF_PROTOCOL.md`
> 本文件是项目自己的采纳与例外记录。模板内容由工作流套件初始化生成；请不要删除顶部的采纳标记。
> 最近更新：`{{INSTALL_DATE}}`　初始化记录人：`{{OWNER}}`

## 1. 基本信息

| 项 | 值 |
|---|---|
| 项目 / 仓库 | {{PROJECT_NAME}} |
| Owner | {{OWNER}} |
| 版本控制 / 远端 | 本地 Git；GitHub 远端待接入 |
| PowerShell 工具链 | PowerShell 7（`pwsh`）only；Windows PowerShell 5.1 禁用 |
| 工作流套件版本 | {{KIT_VERSION}} |
| 通用标准版本 | v1.0 |
| 目标等级 | Tier {{TIER}} |
| 当前类型配置 | {{PROFILE}} |
| 当前阶段 / 迁移状态 | 初始化；待补充 |
| 下次复查日期 | 待填写 |

## 2. 文档与单一事实来源

| 事实类型 | 唯一来源 | 状态 / 备注 |
|---|---|---|
| 当前状态页 | `docs/STATUS.md` | 初始化生成，待补充当前事实 |
| 版本唯一来源 | 待填写 | |
| 更新日志 | 待填写 | |
| 发布说明 | 待填写 | |
| 交互与视觉规范 | `docs/INTERACTION_SPEC.md` | 唯一权威来源；无界面则注明不适用 |
| 技术方案 / 研究记录 | `docs/plans/` | 只依据 `accepted` 且未过期方案实现 |
| 架构 / 决策 | 待填写 | |
| PR 模板 | `.github/PULL_REQUEST_TEMPLATE.md` | 已由套件初始化，可项目化 |
| 工作流入口 | `docs/workflow/README.md` | 套件管理 |
| 工作流标准与 AI 协议 | `docs/workflow/*.md`、`templates/` | 套件管理 |
| 本机路径白名单 | `.workflow-kit/config.json` | 仅开发环境 / 系统路径；未使用写“无”；须列出路径前缀、准确文件清单和原因 |

## 3. 分支、评审与合并

| 设置 | 值 / 位置 | 备注 |
|---|---|---|
| 受保护分支 | `main` | 请在 GitHub 仓库设置中配置 |
| 必需检查 | `Workflow check`（准确名称以实际 job 为准） | 待把项目自己的必需检查加入 |
| 合并前必须与主分支同步 | 待配置 | |
| 管理员同样受保护 | 待配置 | |
| 必需人工批准数 | 待填写 | 若为 0 且无第二评审者，请在第 7 节登记例外 |
| 合并队列 | 待配置 | 平台不支持时可登记例外 |
| 合并策略 | 待选择 | |
| 禁止强推 / 删除分支 | 待配置 | |
| `v*` tag 保护 | 待配置 | |
| 自动删除已合并分支 | 待配置 | |
| CODEOWNERS / 路径评审 | 不适用 / 待填写 | |

**评审政策说明：**

- 独立评审者 / 可用情况：待填写
- 单人维护例外（如适用，必须写明 required approvals = 0）：待填写
- AI 辅助评审边界：按 AI 协议执行；AI 预审不计作独立人工批准。

## 4. 测试与 CI

- 项目自己的必需检查与命令：待填写
- 接手快照：`pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .`（只读，不替代核对）
- 工作流与文档本地检查：`pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .`（自动调用 `check-docs.ps1`）
- 局部 / 快速检查与测试命令：待填写
- 完成级重型回归命令（合并前必跑）：待填写
- 发布级验证命令（适用时）：待填写
- 常用工具入口（反复调试路径的脚本 / CLI）：待填写
- PowerShell 7 验证（`pwsh --version` / 脚本 `#requires`）：待填写
- 工具版本 / 环境固定方式：待填写
- 离线 / 隔离测试：待填写
- 已知不稳定测试与修复跟踪：待填写
- 允许的临时跳过 / 例外编号：见第 7 节
- 失败日志 / 产物保留位置与期限：待填写

## 5. 发布

| 项 | 值 |
|---|---|
| 版本规则 | 待填写（建议 SemVer） |
| 版本命名 / 发布授权 | Owner 专属；AI / 贡献者不得自行命名或提升版本 |
| 发布准备 PR 约定 | 待填写 |
| tag 形式与命名 | 待填写（建议 annotated `vX.Y.Z`） |
| 发布工作流 / 触发方式 | 当前 profile 未包含正式发布工作流；待迁移 |
| 受保护环境（名称、审批人） | 待配置 |
| 正式资产来源 | 待确定；目标为 tag 触发的 CI 构建 |
| 代码签名状态 | 待填写 |
| 发布说明 / 证据位置 | 待填写 |
| 回滚预案 / 备份与恢复 | 待填写（必须能在发布说明或附件中找到） |
| 旧版本 hotfix 政策 | 待填写 |

## 6. 交接与 AI 接手

| 项 | 值 |
|---|---|
| 稳定交接文件 | `{{HANDOFF_PATH}}`（工具以 `.workflow-kit/MANIFEST.json` 的 `handoffPath` 为准；此处保持一致登记，建议加入忽略规则，不作为公开事实来源） |
| AI 必读入口顺序 | 先运行 `scripts/workflow/context.ps1` 只读快照；再读 `AGENTS.md` → `docs/workflow/README.md` → 本记录 → `docs/STATUS.md` → `CONTRIBUTING.md` → 按任务读取 `docs/plans/` 有效方案 / `docs/INTERACTION_SPEC.md` → 交接 |
| 交接格式与长度 | 使用 `docs/workflow/templates/HANDOFF_TEMPLATE.md`；只保留当前有效内容，建议不超过约 80 行 |
| 本项目的安全清理入口 / 受管根 | 待填写（由项目安全规则决定） |

## 7. 已接受的例外与风险

| 编号 | 例外 / 风险 | 原因 | 缓解与检测 | 接受人 / 日期 | 复查日期或升级条件 |
|---|---|---|---|---|---|
| R-001 | 必需人工批准数为 0（如适用） | 待填写 | 保留全部必需 CI；自审记录；引入评审者后改为至少 1 | 待填写 | 待填写 |
| R-002 | 待填写 | | | | |

> 没有复查日期的长期例外不算正式接受。所有工具审计忽略项、测试跳过、未签名分发和单人审批例外都应登记在这里。

## 8. 套件升级记录

| 日期 | 旧版本 → 新版本 | 变更摘要 | 相关 PR | 复查人 |
|---|---|---|---|---|
| {{INSTALL_DATE}} | — → {{KIT_VERSION}} | 初始化安装 | | |

## 9. Owner 确认

- 结论 / 备注：待填写
- 签名（姓名即可）：{{OWNER}}
- 日期：{{INSTALL_DATE}}

<!-- workflow-kit-adoption:end -->
