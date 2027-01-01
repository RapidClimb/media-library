# 新项目与 AI 启动提示词模板

> 版本：v1.0（2027-01-01）
> 核心原则：**“用我的工作流程”不是一个 GitHub 原生命令**。AI 要能执行，必须知道套件的本地路径（或已发布的 GitHub 远端）和固定版本。新项目初始化后，项目自己的 `AGENTS.md` 与 `docs/workflow/` 会保存入口，后续会话不必再提套件路径。
> 工具约束：所有 PowerShell 命令、脚本和 CI 只使用 PowerShell 7（`pwsh`）；禁止 `powershell.exe` / Windows PowerShell 5.1。

## 0. 推荐固定说法（本地源）

日常可以固定说：

> 用本地工作流套件 `D:\Projects\workflow-kit@<KIT_VERSION>` 初始化/接入这个项目。

如果以后把套件推送到 GitHub，并且你正在一台没有本地套件的机器上，可以改为：

> 用我的工作流套件 `<OWNER>/workflow-kit@<KIT_VERSION>` 初始化/接入这个项目。

只有当远端仓库确实存在且该 tag 已推送时才可用上面的 GitHub 写法；在推送之前请使用上面的本地路径写法。
`<KIT_VERSION>` 必须填写 **Owner 明确指定的套件版本号**；Owner 没有指定时，先询问并等待指示，AI 不得自行补一个版本号或创建 tag。

## A. 新建项目，本地初始化（推荐）

```text
请用本地工作流套件 D:\Projects\workflow-kit@<KIT_VERSION> 初始化一个新项目。

- 项目目录：D:\Projects\<PROJECT_NAME>
- 项目名：<PROJECT_NAME>
- Owner：<OWNER>
- 初始等级：Tier A（或 B / C）
- 类型配置：minimal
- 交接文件：.local/handoff/CURRENT.md

要求：
1. 先读取套件的 README、template/docs/workflow/README.md、HUMAN_GUIDE.md、FLOWCHART.md、ENGINEERING_WORKFLOW.md、AI_HANDOFF_PROTOCOL.md、RUNBOOK.md、templates/TECH_PLAN_TEMPLATE.md、template/docs/INTERACTION_SPEC.md 和 bootstrap.ps1 帮助。若您不能访问该本地路径，请先停下来告诉我，不要猜测套件内容。
2. 先运行带 -WhatIf 的 bootstrap，列出准备创建/修改的文件和命令，再开始初始化；确认后执行 bootstrap，再运行项目里的 pwsh -NoProfile -File scripts/workflow/context.ps1（只读接手快照）和 pwsh -NoProfile -File scripts/workflow/check-workflow.ps1（它同时检查文档）。若检查失败，先修源文档，不要跳过。
3. 初始化只是搭好框架。写产品实现代码前，按 TECH_PLAN_TEMPLATE.md 在 docs/plans/ 写一份 1–2 页、非开发同事也能看懂的技术调研与方案：2–3 个选项及取舍、推荐、可复用资产、模块边界、局部/重型测试、并行拆分、发布/回滚/安全。等我接受方案后再开始实现；未决问题用带推荐的选项问我。
4. 版本号 / 版本名由我明确指定；不要自行命名、补全或提升版本，也不要自行打 tag。
5. 所有 PowerShell 命令、脚本和 CI 只用 PowerShell 7（pwsh）；禁止 powershell.exe / Windows PowerShell 5.1。脚本首部带 #requires -Version 7.0。
6. 先查共享组件 / tokens / 服务 / 工具 / 测试夹具并复用；不要重复实现、另写样式或散落固定数值。交互规范先更新 docs/INTERACTION_SPEC.md，再用于页面。
7. 没有我的进一步明确授权，不要创建 GitHub 仓库、push、打 tag 或发布。
8. 完成后给出：创建的文件、检查结果、待办（Git 初始化、GitHub 仓库、分支保护、首个 PR）和仍需要我授权的事项。
```

## B. 已有项目本地接入

```text
请用本地工作流套件 D:\Projects\workflow-kit@<KIT_VERSION> 接入当前项目。

- 等级：<TIER>
- 类型配置：minimal
- 交接文件：<由你指定的路径，默认 .local/handoff/CURRENT.md>

先只读检查项目结构、git status、当前分支 / HEAD 和现有 AI 规则，给出：
1. 已有和缺少哪些工作流文件；
2. 哪些项目自有文件不会被覆盖；
3. bootstrap 的 -WhatIf 结果和预计 diff；
4. 需要我决定或授权的动作。

先不要 push、打 tag、发布或修改 GitHub 设置。版本号 / 版本名由我明确指定，不要自行命名、补全或提升。所有 PowerShell 操作只用 pwsh 7。若 bootstrap 报告套件管理文件冲突，不要强行覆盖，先向我说明。遇到不确定的取舍先给我带推荐的选项。我确认 diff 后，再按项目流程开分支、应用改动并走 PR。
```

## C. 项目初始化后的后续会话

项目入库后，直接使用：

```text
请按本项目已经采纳的工作流接手：若项目有 scripts/workflow/context.ps1，先运行它得到只读快照（只作索引，不替代阅读与核对）；再读 AGENTS.md、docs/workflow/README.md、docs/workflow/ADOPTION.md、docs/STATUS.md、CONTRIBUTING.md 和当前交接文件；按任务读取有效的 docs/plans/ 方案、docs/INTERACTION_SPEC.md 和共享工具。检查 git status、分支 / HEAD 及任务相关 CI / PR / Release。先告诉我范围、依赖的有效方案、会复用哪些共享组件 / tokens / 服务和工具、风险、需要授权的动作；不确定的地方用带推荐的选项问我。未经授权不要 push、合并 PR、打 tag 或发布。所有 PowerShell 操作只用 pwsh 7；开发中跑局部测试，完成前跑完成级重型回归。
```

此后无需重复套件路径；项目自己的 `AGENTS.md` 与 `docs/workflow/` 已提供入口。若项目经过升级，以仓库中 `.workflow-kit/VERSION` 和更新记录为准。

## D. 使用 GitHub 远端或在其他机器上

- `workflow-kit` 的本地仓库是唯一编辑源；GitHub 只作远端备份、分享和 CI。不要让两个地方各自维护一套标准。
- 其他机器或其他 AI 若不能读取 `D:\Projects\workflow-kit`，必须先通过你的明确授权把套件推送 / 克隆到可访问的位置，然后在提示词里给出远端地址和固定版本。不要自行创建或推送仓库。
- GitHub Actions 的 workflow 文件不会自动跨仓库继承。新项目由 bootstrap 复制 `.github/workflows/workflow-check.yml`；若以后使用可复用 Actions，可在新项目中用 `uses: <owner>/<repo>/.github/workflows/<file>@<version>`，但它不能代替文档、AI 规则和项目初始化。

## E. 如果希望“一句话就调用”

- 在本 AI 平台支持自定义指令 / skill 的前提下，可以建立一个别名：把“用我的工作流”映射到 `D:\Projects\workflow-kit` 和固定版本。这个别名只对配置过它的 AI / 平台有效，跨 AI 工具不通用。
- 跨 AI 工具最可靠的两种方式：把项目的 `AGENTS.md`、`docs/workflow/` 随项目一起提交；或者在新会话开头给出套件路径 / 远端地址和版本。
