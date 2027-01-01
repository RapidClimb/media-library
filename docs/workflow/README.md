# 项目工作流入口

> 本项目已安装工程工作流套件。当前套件版本以 `.workflow-kit/VERSION` 为准，项目采纳情况见 [ADOPTION.md](ADOPTION.md)。
> 第一次接触先看 **[工作流人类使用指南](HUMAN_GUIDE.md)**。
> 通用标准：[ENGINEERING_WORKFLOW.md](ENGINEERING_WORKFLOW.md)　AI 协议：[AI_HANDOFF_PROTOCOL.md](AI_HANDOFF_PROTOCOL.md)　运行手册：[RUNBOOK.md](RUNBOOK.md)

## 接手必读顺序

1. 根目录 `AGENTS.md`（如存在）
2. 运行只读接手快照（如已安装）：`pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .`；快照只作索引
3. 本页
4. [HUMAN_GUIDE.md](HUMAN_GUIDE.md)（第一次接触时先看）
5. [FLOWCHART.md](FLOWCHART.md)（流程图与分步说明）
6. [ADOPTION.md](ADOPTION.md)
7. [../STATUS.md](../STATUS.md)
8. 根目录 `CONTRIBUTING.md`（如存在）
9. 当前交接文件（路径以 `.workflow-kit/MANIFEST.json` 的 `handoffPath` 为准，见采纳记录）
10. 按任务读取 `docs/plans/` 中有效方案、`docs/INTERACTION_SPEC.md`（UI 任务）与共享工具说明

当前事实以 Git、CI、Release 与 `STATUS` 为准；交接文件只作当前会话的辅助。发现过期的交接或文档时先核对实际状态，不要继续复制旧结论。

GitHub 不是开始使用的前提。没有远端时，按人类指南的“本地模式”运行：本地分支、本地检查、自审并记录；PR、分支保护、必需检查、合并队列和受保护发布环境在接入 GitHub 后再配置。不要把还没有启用的平台门禁说成已经生效。

**长期迭代要点（详见标准）：** 新项目 / 大改动先做技术调研、写简短可读方案并等 Owner 接受；先查共享 components / tokens / services / tools 再实现，不重复造样式或逻辑，不散落固定数值；文档集中在 `docs/`，项目差异只写进 `ADOPTION.md`；并行任务用独立分支 / `git worktree`；局部测试先行，声明完成前跑完成级重型回归；高频错误沉淀为检查 / 规则 / 工具；只用 PowerShell 7（`pwsh`）；AI 不确定时用带推荐的选项询问 Owner。

## 工作流文件

| 文件 | 用途 |
|---|---|
| `HUMAN_GUIDE.md` | 不需要 Git / GitHub 基础的人类版流程说明，先看这个 |
| `FLOWCHART.md` / `assets/workflow-overview.png` | 具体流程图：日常改动与 AI 接手、发布与版本命名、各停止点 |
| `ENGINEERING_WORKFLOW.md` | 通用规则：角色、PR、CI、发布、证据、风险与分档 |
| `AI_HANDOFF_PROTOCOL.md` | 接手 AI 的开工顺序、授权边界、验证与交接要求 |
| `ADOPTION.md` | 本项目选用的等级、必需检查、评审方式、例外与交接路径 |
| `RUNBOOK.md` | 从初始化、日常开发、发布到套件升级的具体运行流程 |
| `templates/` | 交接、发布检查单、AGENTS 入口、启动提示词、技术方案模板、采纳记录模板；PR 模板是 `.github/PULL_REQUEST_TEMPLATE.md` 的指针 |
| `../INTERACTION_SPEC.md` | 本项目唯一的交互与视觉规范（无界面则注明不适用） |
| `../../scripts/workflow/context.ps1` | 只读接手快照：Git、文档检查、方案与交接索引 |
| `../../scripts/workflow/check-workflow.ps1` / `check-docs.ps1` | 工作流与文档检查；后者由前者调用 |

技术方案放在 `docs/plans/`，首次方案使用 `docs/workflow/templates/TECH_PLAN_TEMPLATE.md`；只依据 `accepted` 且未过期的方案实现。

## 接手快照与本地检查

接手时先运行只读快照（不修改文件，不访问网络）：

```powershell
pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .
```

提交 / 合并前运行工作流检查，它同时调用文档检查：

```powershell
pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .
```

需要专项排查文档时可单独运行：

```powershell
pwsh -NoProfile -File .\scripts\workflow\check-docs.ps1 -ProjectRoot .
```

`Workflow check` GitHub Actions job 会运行同一个检查。它可以被选为必需检查，但**必须先在仓库的分支保护中实际启用**才会阻止合并。

## 日常流程

1. 从最新的主分支建短分支，只处理本次范围。
2. 改代码、补测试、更新文档；不做无关的顺手修复。
3. 本地运行工作流检查与项目自己的测试 / 构建。
4. 提交 PR，按 `.github/PULL_REQUEST_TEMPLATE.md` 填写验证、风险和回滚。
5. 必需检查全绿；按采纳记录执行人工评审或已登记的单人自审例外；合并队列再验证合并结果。
6. 合并后在主分支确认 CI 绿色；AI 会话结束前更新当前交接。

## 约束

- 不直接向受保护主分支提交，不绕过必需检查，不用自动重跑或放宽断言制造绿灯。
- 未获 Owner 明确授权，不 push、合并 PR、打 tag 或发布。
- **不要擅自命名版本**：版本号、版本名、代号、tag 名和 Release 名只由 Owner 明确指定；AI / 贡献者可以建议，但不得自行命名、补全或提升版本。
- **只使用 PowerShell 7（`pwsh`）**：禁止 `powershell.exe`、`shell: powershell`、Windows PowerShell 5.1 和 5.1 回退分支；`.ps1` 首部写 `#requires -Version 7.0`。
- 先查共享实现与规范；不另写一套样式 / 组件、不复制重复逻辑、不散落固定数值；交互规范先改 [../INTERACTION_SPEC.md](../INTERACTION_SPEC.md) 再改页面。
- 新项目 / 大改动先写有效方案并获 Owner 接受；只依据 `accepted` 且未过期的方案实现。删除被替换的旧代码 / 旧开关 / 过期引用。
- 并行任务使用独立分支 / 工作树；开发中跑局部测试，声明完成前跑完成级重型回归。
- 文档只放在 `docs/` 规定位置，不创建散落的平行说明；高频错误写成测试 / 规则 / 工具，不留在聊天里。
- 不删除或覆盖套件管理的文件来“临时绕过”检查；项目差异写在 `ADOPTION.md`，不要复制修改 `ENGINEERING_WORKFLOW.md` 等套件文件。
- 套件升级使用 `bootstrap.ps1 -Update` 在独立分支上完成，并通过 PR 审查。
- 完整操作与角色分工见 [RUNBOOK.md](RUNBOOK.md)。
