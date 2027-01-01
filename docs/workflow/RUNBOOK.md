# 工程工作流运行手册

> 版本：配合 `workflow-kit` 套件；具体以项目的 `.workflow-kit/VERSION` 与 Owner 指定为准。适用：已使用 `workflow-kit` 初始化的项目
> 本文回答“具体每一步谁做什么、系统自动做什么、产物在哪里”。通用规则见 `ENGINEERING_WORKFLOW.md`，AI 行为见 `AI_HANDOFF_PROTOCOL.md`。
> 第一次接触建议先看 [HUMAN_GUIDE.md](HUMAN_GUIDE.md) 与 [FLOWCHART.md](FLOWCHART.md)。**GitHub 不是开始使用的前提**；只做本地 Git 时先看第 0 节，GitHub 相关设置等接入远端后再做。
> 工具要求：所有命令、脚本和 CI **只使用 PowerShell 7（`pwsh`）**；禁止 `powershell.exe`、`shell: powershell` 和 Windows PowerShell 5.1。

## 0. 先不用 GitHub 也可以开始

GitHub 是后加的远端协作、备份和 CI 层。在接入之前，可以只用本地 Git 和本套件：

1. 在本地初始化 Git 仓库；每次改动建本地分支，完成后合并回本地 `main`。
2. 合并前运行本地工作流检查与项目测试：

   ```powershell
   pwsh -NoProfile -File .\scripts\workflow\check-workflow.ps1 -ProjectRoot .
   ```

3. 没有 PR 流程时，由你检查 `git diff`、测试结果、风险与回滚，并把这记录在提交说明或交接里；不要把这种本地自审写成“已通过 GitHub CI / 分支保护”。
4. 在 `docs/workflow/ADOPTION.md` 的“版本控制 / 远端”一栏写“本地 Git；GitHub 远端待接入”，并保留单人自审例外。
5. 以后接入 GitHub 时，再按第 2 节配置远端、按第 3 节配置 PR 模板、必需检查、分支保护与合并队列。已有的本地分支和检查流程不变。

**本地阶段的边界：** `check-workflow.ps1` 会做文件与文档校验，但不会阻止手工修改；分支保护、必需检查、合并队列、tag 保护、受保护环境和远端 CI 构建都不是强制生效的，直到你在 GitHub 仓库里配置并推送。`Workflow check` GitHub Actions job 也只在接入 GitHub 后才会运行。

## 1. 顶层模型：本地是源，GitHub 是远端

```text
D:\Projects\workflow-kit\            本地套件仓库（唯一编辑源）
        │  bootstrap / check
        ├───────────────► D:\Projects\<project>\   本地项目仓库（唯一编辑源）
        │                         │ git push / PR
        ▼                         ▼
GitHub 远端（备份、分享、CI、标签保护、受保护发布环境）
```

规则：

- 通用标准与模板只在本地 `workflow-kit` 里修改。项目里不直接改套件管理的文件；项目差异写进 `docs/workflow/ADOPTION.md`。
- 各项目也是本地编辑、提交、推送；GitHub 负责远端备份、PR 协作、CI 和发布。不要在 GitHub 页面直接改文件，除非是明确的紧急操作，事后拉回本地对齐。
- 本地和远端以 Git 提交 / tag 对齐；更新前先 `git pull --ff-only`，不要各自维护一份。已推送的 tag 不移动。
- 一次性的仓库设置（分支保护、合并队列、tag 保护、发布环境）不在文件里，GitHub 不会从模板继承，必须每个仓库配置一次。

## 2. 一次性准备：本地套件与 GitHub 远端

本地套件仓库在 `D:\Projects\workflow-kit`；已有标签仅供查看，具体版本与是否创建 / 使用标签由 Owner 明确指定（可用 `git describe --tags` 查看当前状态）。

接入 GitHub 远端时：

1. 由 Owner 明确授权创建 / 推送远端仓库（例如 `<OWNER>/workflow-kit`），并确定 private / public。
2. 在本地添加远端并推送主分支与 tag：

   ```powershell
   git -C D:\Projects\workflow-kit remote add origin <REMOTE_URL>
   git -C D:\Projects\workflow-kit push -u origin main
   git -C D:\Projects\workflow-kit push origin <OWNER-ASSIGNED-VERSION>
   ```

3. 在远端仓库保护 `main` 与 `v*` tag；把套件自己的 CI job（`Kit smoke test`）设为必需检查。
4. 以后每次修改套件：在本地分支改 → 跑 `.github/workflows/ci.yml` 等价的本机自测 → PR → 合并；需要发布新套件版本时，先等 Owner 明确指定版本号 / 版本名，再打对应 tag 并推送。**不直接改 GitHub 远端。**

本地的 `bootstrap.ps1`、`check-workflow.ps1` 不需要联网；远端不可用时仍可初始化新项目。

## 3. 新项目初始化

**先调研与方案（写实现代码前）：** 新项目或重大改动先按 `docs/workflow/templates/TECH_PLAN_TEMPLATE.md` 在 `docs/plans/` 写一份 1–2 页可读方案：2–3 个选项与取舍、推荐、可复用资产、模块边界、局部 / 重型测试、并行拆分、发布 / 回滚 / 安全。方案必须经 Owner 接受后才开始实现；运行 `bootstrap.ps1` 或做原型都不等于方案批准。未决问题按选项问 Owner，见标准 8.1。

### 3.1 由 AI / 维护者执行

在本地指定项目目录（尚不存在也可以）：

```powershell
pwsh -NoProfile -File D:\Projects\workflow-kit\scripts\bootstrap.ps1 `
  -TargetRoot D:\Projects\my-app `
  -ProjectName my-app `
  -Owner "<OWNER>" `
  -Tier A `
  -Profile minimal `
  -WhatIf
```

`-WhatIf` 只显示操作计划，不创建目录、不写文件。确认后去掉 `-WhatIf` 再执行。更细的可选参数用 `Get-Help D:\Projects\workflow-kit\scripts\bootstrap.ps1 -Detailed` 查看。

脚本会做：

- 复制套件管理的文件：`docs/workflow/` 下的标准、AI 协议、运行手册、入口、模板，`.github/workflows/workflow-check.yml`，以及 `scripts/workflow/check-workflow.ps1`、`check-docs.ps1`、`context.ps1`；
- 只在缺失时创建项目起点文件：`README.md`、`CONTRIBUTING.md`、`docs/STATUS.md`、`docs/INTERACTION_SPEC.md`、`.gitignore`、`.gitattributes`、`.editorconfig`、`.github/PULL_REQUEST_TEMPLATE.md`；
- 在 `AGENTS.md` 中插入 / 更新 `workflow-kit` 标记段（已有内容保留；首次执行若文件不存在则创建）；
- 从模板生成本项目的 `docs/workflow/ADOPTION.md`（已有则不覆盖，`-Update` 也不覆盖）；
- 首次生成本地交接起点 `.local/handoff/CURRENT.md`（如不存在；实际路径写入 `.workflow-kit/MANIFEST.json` 的 `handoffPath`，初始化时可用 `-HandoffPath` 指定，后续以 manifest 为准）；
- 写入 `.workflow-kit/VERSION` 与 `.workflow-kit/MANIFEST.json`，锁定套件版本与套件管理文件的哈希。

脚本不会删除文件，**不会覆盖项目自己的 `README.md`、`CONTRIBUTING.md`、`docs/STATUS.md`、`docs/INTERACTION_SPEC.md`、`.github/PULL_REQUEST_TEMPLATE.md`、`docs/workflow/ADOPTION.md` 或 `AGENTS.md` 中标记段之外的内容**。

### 3.2 初始化后的手动步骤

1. 填写 `README.md`、`CONTRIBUTING.md`、`docs/STATUS.md` 与 `docs/workflow/ADOPTION.md` 中需要项目决定的内容（如必需检查、审批方式、例外、发布方式）。
2. 如果是新建项目，初始化成 Git 仓库并创建首个提交；首个提交可以建立 `main` 分支：

   ```powershell
   git -C D:\Projects\my-app init -b main
   git -C D:\Projects\my-app add .
   git -C D:\Projects\my-app commit -m "chore: initialize project workflow"
   ```

3. 运行本地工作流检查：

   ```powershell
   pwsh -NoProfile -File D:\Projects\my-app\scripts\workflow\check-workflow.ps1 `
     -ProjectRoot D:\Projects\my-app
   ```

4. 推送到 GitHub（需 Owner 授权）后：
   - 先打开一个测试 PR 或打开 PR 触发一次 `Workflow check`，让检查出现在可选列表；
   - 在 `Settings → Branches` 配置 `main`：要求 PR、严格同步、必需检查至少包含 `Workflow check` 和项目自己的必需检查、管理员也受约束、禁止强推 / 删除分支；
   - 启用 merge queue（平台与仓库类型支持时）；
   - 保护 `v*` tag；
   - 若项目后续有正式发布，配置受保护的 `release` 环境（需要发布 profile，见第 6 节）。
5. 合并首个 PR 前按采纳记录完成评审；没有第二评审者时登记“required approvals = 0”的单人例外，不能伪造批准。

## 4. 已有项目接入

1. 切到最新 `main` 并建立独立分支；确认工作树干净。
2. 用本地套件检查增量改动：

   ```powershell
   pwsh -NoProfile -File D:\Projects\workflow-kit\scripts\bootstrap.ps1 `
     -TargetRoot D:\Projects\some-project `
     -Tier A -Profile minimal -WhatIf
   ```

   `bootstrap` 会跳过已经存在的项目自有文件与已存在的采纳记录。若套件管理的文件已存在但内容不同，首次初始化会报告冲突并拒绝覆盖；需要人工处理或先纳入版本管理后再合并。

3. 去掉 `-WhatIf` 执行，检查 `git diff`；填写缺失的采纳字段。
4. 按标准 3.3 整理旧文档：当前有效的规则、方案、交互规范和状态归入 `docs/` 的约定位置；过期或被取代的内容标明状态并归档，不在多个位置保留互相冲突的副本。
5. 开发过程中运行局部检查 / 局部测试；声明完成前运行完成级重型回归。检查 `check-workflow.ps1` 的结果，提交 PR，等 CI 通过后合并。
6. 推送到 GitHub 后，按上一节一次性配置保护规则。若已有 CI，只把 `Workflow check` 与原有必需检查一起设为必需，既不替换也不减少原本的测试。

## 5. 日常开发 / AI 接手的具体流程

### 5.1 一次会话

1. 接手时先运行只读快照 `pwsh -NoProfile -File .\scripts\workflow\context.ps1 -ProjectRoot .`，再读根 `AGENTS.md`、`docs/workflow/README.md`、`docs/workflow/ADOPTION.md`、`docs/STATUS.md`、`CONTRIBUTING.md`、当前交接文件；按任务读取 `docs/plans/` 中有效方案、`docs/INTERACTION_SPEC.md` 和共享工具说明。快照只作索引，不替代实际核对。
2. 检查 `git status`、分支 / HEAD 和相关 CI / PR / Release 状态；并行任务使用独立分支 / 工作树。
3. 先说明范围、验收标准、复用方案、风险和所需授权；有不清楚的取舍用带推荐的选项询问 Owner。Owner 只对明确点名的动作授权。
4. 新项目或大改动先有 Owner 接受的有效方案；实现前先查共享组件 / tokens / 服务 / 工具，不重复造已有实现。
5. 从最新主分支建短分支，只修改本次范围；新实现替换旧实现时清理旧代码 / 旧开关和过期引用。
6. 开发中运行局部检查 / 测试；声明完成前运行完成级重型回归，把实际命令与结果写进 PR / 交接。
7. 请求 Owner 授权后 push、开 PR；AI 不自行合并、打 tag 或发布。
8. Owner / 评审者评审；必需检查全绿；merge queue 验证合并组后合入 `main`。
9. 确认合并后的主分支 CI 绿色并重跑集成后的重型回归；更新方案状态和当前交接。

### 5.2 文件职责

| 类型 | 谁维护 | 例子 |
|---|---|---|
| 套件管理文件 | 只由 `workflow-kit` 升级或初始化写入 | `docs/workflow/ENGINEERING_WORKFLOW.md`、`templates/*`、`.github/workflows/workflow-check.yml`、`scripts/workflow/check-workflow.ps1`、`check-docs.ps1`、`context.ps1` |
| 项目自有文档 | 项目内 PR | `README.md`、`CONTRIBUTING.md`、`docs/STATUS.md`、`docs/INTERACTION_SPEC.md`、`docs/plans/*`、`AGENTS.md` 中标记段外的规则、`.github/PULL_REQUEST_TEMPLATE.md` |
| 本地交接 / 临时 | 当前会话 / 本地忽略 | `.local/handoff/CURRENT.md` |
| 自动生成 / 锁定 | `bootstrap.ps1` 生成，不手改 | `.workflow-kit/VERSION`、`.workflow-kit/MANIFEST.json` |
| 项目自身 CI / 发布 | 项目按自己的技术栈维护 | 其他 workflow、测试、构建脚本、发布配置 |

`.workflow-kit/MANIFEST.json` 记录套件管理文件及 SHA-256；`check-workflow.ps1` 会校验文件哈希和版本。若有人直接修改套件文件，检查应失败；项目差异通过采纳记录或新增文件表达。

### 5.3 GitHub Actions 中的自动检查

模板安装了 `.github/workflows/workflow-check.yml`：

- 触发：`pull_request`、`push` 到 `main`、`merge_group`、手动；
- job 名称：`Workflow check`；
- 执行：`pwsh ./scripts/workflow/check-workflow.ps1 -ProjectRoot ${{ github.workspace }}`；
- 检查内容：必需文档 / 模板、AGENTS 标记、采纳标记、套件版本与清单哈希；GitHub 工作流中误用 `powershell.exe` 或 `shell: powershell` 会报错；并自动调用 `check-docs.ps1` 检查方案元数据、过期引用、失效链接、本机路径、根目录非入口类 Markdown、重复 PR 模板和经符号链接 / 联接越界的文件。本地交接文件和遗留占位内容作为警告。

它只能检查仓库文件，**不能代替项目自己的测试、lint、构建，也不能代替 GitHub 的分支保护设置**。要让它真正阻止合并，必须在仓库设置中把它（和项目自身的必需检查）设为必需。

### 5.4 并行开发：独立分支与工作树

1. 在方案 / 任务清单里拆出独立的模块、接口或文件边界，写清每个任务的负责人、依赖和“共享契约先合入或冻结”的顺序。不要让两个会话同时修改同一个工作树、分支或文件。
2. 先更新主分支，再为每个任务创建独立分支和工作树。工作树放在仓库目录之外（例如 `D:\Projects\my-app-task-a`）：

   ```powershell
   git -C D:\Projects\my-app worktree add D:\Projects\my-app-task-a -b task/a-short-name main
   git -C D:\Projects\my-app worktree list
   ```

3. 每个工作树使用自己的临时目录、测试数据、端口 / 缓存；一个工作树只由一个负责人 / 一个 AI 会话修改。不同任务不要共享可变状态，也不要复制整个仓库来模拟分支。
4. 共享接口、数据模型、tokens、交互规范或工作流套件需要先改：先做小变更合入或冻结版本，再让依赖它的并行任务开始。不要在未合并的假设上同时堆多个功能分支。
5. 按集成顺序合并；合并前同步最新主分支并解决冲突。每个任务合并后都重新运行必需检查与集成后的重型回归，不能让主分支长时间变红。
6. 工作树只在改动已经合并且工作区干净后移除，不加 `--force`，不删除未提交改动或别人的工作树：

   ```powershell
   git -C D:\Projects\my-app worktree remove D:\Projects\my-app-task-a
   git -C D:\Projects\my-app branch -d task/a-short-name
   ```

### 5.5 测试分层：局部测试 → 完成级重型回归 → 发布级验证

- 项目在 `CONTRIBUTING` / `docs/workflow/ADOPTION.md` 记录三类命令：局部 / 快速检查，完成级重型回归，发布级验证。工具统一用 PowerShell 7 脚本或 CLI，文档示例使用 `pwsh -NoProfile -File ...`。
- **开发中**：改动后先跑与改动相关的 lint / 类型 / 格式检查和目标模块 / 目标文件的局部测试；反馈快，便于小步迭代。不要每次小编辑都跑完整重型套件。
- **声明完成 / 请求合并前**：运行完成级重型回归，通常包含完整测试套件、集成 / 契约、迁移与恢复、架构守卫、适用的 UI 布局审计、打包 / 冻结自检和安全边界检查。把命令、退出码与结果写进 PR / 交接；失败或未运行不能算完成。
- **发布前**：按项目发布配置运行发布级验证，如隔离安装 / 升级 / 卸载、兼容性、回滚演练和完整安全审计；具体清单见 `RELEASE_CHECKLIST_TEMPLATE.md`。
- 检查命令必须实际传递退出码（`pwsh -NoProfile -File ...`）；不使用仅显示“通过”的截断日志。CI 必需检查必须包含完成级重型回归或不可绕过的聚合门禁，不能为了反馈速度绕过。
- 并行任务合并后重新跑集成后的重型回归；局部测试通过不等于主分支检查通过。

### 5.6 代码一致性、文档与持续纠偏

- 实现前先查共享 components / tokens / services / tools / 测试夹具；同一逻辑第二次出现或预期会在多处使用时提取共享实现。页面不得另写一套样式或复制组件，固定数值（颜色、间距、字号、圆角、超时、限制等）只能来自集中 tokens / 常量 / 配置。
- UI 变更先更新 `docs/INTERACTION_SPEC.md`、tokens / 共享组件，再改页面；同一个 PR 同步规范、实现与测试。无 UI 项目也应注明不适用。
- 新项目 / 大改动的方案放 `docs/plans/`，用 `TECH_PLAN_TEMPLATE.md`；标记状态、复核日期、取代关系。只依据 `accepted` 且未过期的方案实现；过期或被取代时先问 Owner。不要从 draft 方案直接编码。
- 项目文档集中在 `docs/` 的约定位置（`docs/workflow`、`docs/plans`、`docs/INTERACTION_SPEC.md`、`docs/STATUS.md` 等）；不要在根目录、`.local`、聊天或临时文件里新建平行规则。`.local` 只作本地交接 / scratch。
- 替换旧实现时同时删除旧代码、旧样式、旧开关和过期引用；功能开关登记负责人和到期日。不要用“怕以后要用”为理由保留死代码。
- 反复出现的错误必须沉淀：可自动检测的写成测试 / lint；需要遵守的写成 `AGENTS.md`（套件标记段外）或单一项目规则的一行；操作步骤做成工具。每隔一个迭代 / 发布周期复盘一次这些规则是否仍有效、是否应自动化或删除。
- 一个手动排查步骤做过多次或反复依赖记忆时，做成 `scripts/` 下的 PowerShell 7 工具（帮助、示例、退出码、安全默认值、测试）；先扩展已有工具，不再造一个功能相近的脚本。
- 文档改动后运行 `check-docs.ps1`（或包含它的 `check-workflow.ps1`）：活动方案复核过期、当前说明文档仍把 superseded / expired 方案当作依据（链接引用）、坏链接、本机绝对路径或具体 `.local` 证据、根目录非入口类 Markdown 都必须修复；方案之间的取代关系、历史 / 发布说明 / changelog 中的旧方案链接与本机路径、套件标准中的通用示例不作为错误。当前说明文档确需引用开发环境路径时，可在 `.workflow-kit/config.json` 的 `checkDocs.localPathAllowlist` 中声明路径前缀、准确文件清单和原因；通配符与整份文档豁免会被拒绝。接手时先运行只读 `context.ps1`，但不要用快照代替规则阅读和真实验证。

## 6. 正式发布流程（适用于带发布 profile 的项目）

当前套件提供的 `minimal` 类型配置只负责工作流文件与合规检查，不包含安装包 / 发布流水线。项目需要正式发布产物时，应在套件里增加对应的发布 profile（例如带 Python / Windows 打包的 profile），通过评审后由 Owner 指定版本再发布。

发布 profile 建立后，流程固定为：

**版本命名门禁：** 只有 Owner 明确给出准确的版本号 / 版本名，才能进入发布准备并写入版本文件或版本标题；Owner 只说“发版 / 升版本”时先询问。AI 不得自行命名、补全或提升版本。开发中的变更先写在 `Unreleased`。

1. 发布准备 PR：更新版本（必须使用 Owner 已明确指定的版本号 / 版本名）、`CHANGELOG`、最终发布说明、`STATUS`、必要的包清单；合并前通过项目的完成级重型回归和 `Workflow check`。
2. 在通过必需检查的最终提交上创建 annotated tag（如 `vX.Y.Z`）；tag 名称必须与 Owner 指定的版本一致，推送 tag 需 Owner 授权。
3. tag 触发受保护的发布工作流：
   - 构建 job 在干净 runner 上从 tag 构建产物、校验和、构建清单 / attestation；
   - 发布 job 使用受保护环境等待 Owner 批准；
   - 批准后只下载并上传同一份构建产物，不重新构建，并回查 tag、Release 状态和资产 digest。
4. 发布后检查当前状态页与 Release 一致；不修改已经公开的 tag、Release 或资产。
5. 不在本机仓库构建最终安装包并手工上传作为常规发布方式；紧急手工路径必须登记为例外并记录完整证据。

**回滚与安全（发布前必须完成）：**

- 每个发布准备 PR / 发布说明写好回滚预案：上一个已知良好版本、回滚触发条件与决定人、包 / 程序恢复步骤、数据备份或快照及恢复、兼容性限制、回滚后验证方法。缺少回滚路径时不得发布。
- 数据迁移前先备份或做快照，并在副本 / 隔离环境验证恢复。不可逆迁移必须标明数据影响并由 Owner 接受，不能默认“出问题再想”。
- 按标准 6.7 检查信息安全基线：凭据不落盘、权限最小、依赖与 Action 固定 / 审计、网络与文件边界、备份和证据保留。安全测试属于完成级重型回归。
- 已公开的 tag / Release 不移动、不复用；需要回滚时恢复上一已知良好版本或发布新的修正版本，并重新验证。

## 7. 套件升级流程

1. 在本地 `workflow-kit` 仓库修改标准 / 模板 / profile，并先运行套件自测（`tests/workflow-kit-smoke.ps1`；CI 也会运行）。**不要自行修改 `VERSION`、写定版本标题或打 tag**；改动先登记在 `CHANGELOG` 的 `Unreleased`。
2. 需要发布新套件版本时，先由 Owner 明确指定版本号 / 版本名；得到具体值后，才更新 `VERSION`、`CHANGELOG` 的版本标题、提交并打对应 tag。推送远端仍需 Owner 明确授权。
3. 在目标项目的独立分支上，用**新版套件**预检：

   ```powershell
   pwsh -NoProfile -File D:\Projects\workflow-kit\scripts\bootstrap.ps1 `
     -TargetRoot D:\Projects\some-project `
     -Tier A -Profile minimal -Update -WhatIf
   ```

4. 去掉 `-WhatIf` 执行；脚本只更新套件管理文件、`AGENTS.md` 标记段、`.workflow-kit/` 版本与清单，不覆盖项目自有文件与采纳记录。
5. 更新 `docs/workflow/ADOPTION.md` 的套件升级记录与必要字段；运行检查与项目测试；提交 PR。
6. 合并后项目锁定在新版本。未升级的项目继续锁定旧版本；`check-workflow.ps1` 按项目自己的清单校验，不强制追最新。

如果项目手工修改了套件管理文件，升级会覆盖这些修改；应先把需要保留的差异写进采纳记录或提出 profile 变更。

## 8. 人工操作与自动化分工

| 动作 | 执行者 |
|---|---|
| 版本号 / 版本名指定与发布授权 | 仅 Owner；AI / 贡献者只能建议，不能自行命名或落盘 |
| 技术调研、方案接受、交互 / 架构取舍 | Owner 决定；AI / 贡献者用带推荐的选项提出，不自行假设 |
| 修改 `workflow-kit`、测试、提交 | 维护者 / 经授权的 AI；未命名改动只写 `Unreleased`，不自行改 `VERSION` / 打 tag |
| 并行任务拆分 / 工作树 | 维护者 / 经授权 AI，按方案和共享契约执行；一个工作树一个负责人 |
| 创建 GitHub 仓库、分支保护、合并队列、tag 保护、发布环境 | Owner（或 Owner 明确授权的自动化）一次性配置 |
| 初始化项目 / 更新套件到目标项目 | `bootstrap.ps1`；本地写操作按当前授权执行 |
| 代码、测试、文档、PR 描述 | 贡献者 / AI |
| 合并模拟 / 必需检查 CI | GitHub Actions；`workflow-check.yml` 与项目自身 CI |
| 合并决定、独立评审、接受例外 | Owner / 指派的评审者 |
| 正式发布构建 | tag 触发的受保护 CI |
| 发布批准 | Owner 在 GitHub 受保护环境中批准 |
| 交接更新 | 每个会话结束时的 AI / 贡献者 |

## 9. 当前套件边界

- 本地仓库路径：`D:\Projects\workflow-kit`；套件版本以根 `VERSION`、项目的 `.workflow-kit/VERSION` 和 Owner 指定为准。
- 含：通用标准、AI 协议、人类指南、流程图、运行手册、技术方案模板、交互规范起点、初始化模板、bootstrap / check、套件自测、GitHub 合规检查工作流；所有 PowerShell 工作只支持 PowerShell 7。
- 不含：正式发布产物构建 profile、代码签名、GitHub 远端创建与推送、其他项目的实际接入；这些需后续明确授权与验证。
- 如果 GitHub 远端尚未创建：先由 Owner 确定仓库名称、可见性并明确授权，再按第 2 节连接；远端建立后本地仍是唯一编辑源。
