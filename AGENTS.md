# Media Library Agent 永久安全规则

本文件适用于 `D:\Projects\media-library` 仓库及其全部子目录中的每一个 Agent 会话。它在每个会话开始时自动加载，**不是可选建议**。开始任何检测、整理、构建、打包、安装验证或清理任务前必须先遵守本文件；违反以下规则的命令即使看起来能完成任务也不得执行。

## 1. 删除数据的绝对红线

1. **禁止递归删除项目之外的任何目录或文件。** 包括但不限于当前用户主目录（`%USERPROFILE%`）、桌面、文档、下载、`AppData`、`.dsh`、`.cache`、`Program Files`、盘符根目录、DSH 安装目录以及其他项目的目录。它们对本项目是只读的。
2. 本项目维护脚本只允许清理项目自己管理的位置：`<project>\.local\...`、`<project>\build\...`，以及显式传给打包脚本的 `$distDir` 下的暂存目录。清理外部用户目录永远不属于本项目的“整理”或“检测”范围。
3. 需要清理临时数据时，使用明确的、本次运行独占的目录，例如：
   - PowerShell：`D:\Projects\media-library\.local\<run-id>\temp`；
   - Python pytest：使用 `tmp_path` / `tmp_path_factory`；
   - 不要把“默认临时目录”、`$env:TEMP`、`$env:USERPROFILE`、`$HOME` 或 `$home` 当作待删除根目录。
4. **`$HOME` / `$home` 是 PowerShell 的自动变量，等于当前用户的整个主目录，禁止把它用作临时目录变量、清理变量或 `Remove-Item` 的参数。** 不要写：
   ```powershell
   # 永久禁止：$home 不是你的测试目录，它等于当前用户主目录
   Remove-Item -LiteralPath $home -Recurse -Force
   ```
   也不要通过 `$env:USERPROFILE`、`$env:LOCALAPPDATA`、`$env:APPDATA` 派生待删除路径。

> 事故记录：2026-12-30 21:42，旧验证会话的内联 PowerShell 脚本第 40 行执行了 `Remove-Item -LiteralPath $home -Recurse -Force`。因为 `$home` 未被赋值为测试目录，实际指向当前用户主目录，递归强制删除了 DSH 配置、插件、会话、豆包工作登录数据及大量 `AppData\Local` 数据。`Remove-Item` 不经过回收站，被占用文件的报错并不能说明其他文件安全。

## 2. 递归删除只能用安全守卫

1. 项目维护脚本中的递归删除必须调用 [`scripts/SafeRemoval.ps1`](scripts/SafeRemoval.ps1) 提供的：
   ```powershell
    . (Join-Path $projectRoot 'scripts\SafeRemoval.ps1')
    Remove-SafeTree -Path $explicitChildPath -AllowedRoot $explicitManagedRoot
    ```
   `-AllowedRoot` 必须是硬编码/从项目根推导的受管目录，例如 `<project>\.local`、`<project>\dist`；绝不能从不可信的环境变量或用户输入得到整个用户目录。
   Python 维护脚本通过 `scripts/safe_removal.py` 调用同一个 `SafeRemoval.ps1` 守卫，不得直接实现递归删除。
2. 禁止在项目脚本或 Agent 临时命令中使用裸的：
   - `Remove-Item ... -Recurse`（包括 `-Force`、`-LiteralPath`、`Get-ChildItem | Remove-Item`）；
   - `cmd /c rd /s`、`rmdir /s`、`del /s`；
   - `shutil.rmtree`、`os.rmdir` 递归清理任意路径（测试夹具只能在 `tmp_path` 下使用，并保持既有边界）。
3. 安全守卫会拒绝：空路径/相对路径、UNC/设备路径、盘符根、受管根本身、受管根之外的兄弟目录或 `..` 穿越、`USERPROFILE`/`Desktop`/`Documents`/`AppData`/Windows/Program Files 等受保护位置，以及路径上的 junction/symlink/reparse point。不要绕过、削弱或复制一份去掉检查的版本。
4. 删除前先预检并留证：
   ```powershell
   # 先只打印目标与 WhatIf，人工/Agent 检查后确认它确实位于项目 .local 内再正式删除
   Remove-SafeTree -Path $explicitChildPath -AllowedRoot $localRoot -WhatIf
   Remove-SafeTree -Path $explicitChildPath -AllowedRoot $localRoot
   ```
   能保留证据时优先保留，或先改名为隔离目录再清理；不要为了“省空间”临时手写内联清理代码。
5. 禁止把可变字符串拼接、`Invoke-Expression`、动态生成的 `Remove-Item` 当作清理捷径。需要新清理逻辑时，把它写成项目内可审查的脚本并走守卫，而不是在 Agent 工具调用里即时拼一段 PowerShell。
6. 新增或修改含删除逻辑的脚本后，必须通过 Windows PowerShell 5.1 语法解析，并运行工作区自测 `D:\DSH-Workspace\dsh-recovery-2026-12-30-2143\scripts\Test-SafeRemoval.ps1` 或等价测试，确认危险目标全部被拒绝。

## 3. 自检、隔离安装与验证的额外要求

1. Media Library 的 `--self-check`、冻结验证、安装/升级/卸载验证必须显式设置隔离的 `MEDIA_LIBRARY_HOME`、测试根与 AppId；**绝不允许使用真实用户目录或真实已安装的 Media Library 作为测试清理目标。**
2. 运行自检前先打印/确认隔离变量与预期路径；自检报告中 `home` 必须位于项目 `.local` 的隔离目录内。若发现 `home` 等于当前用户主目录或生成了用户主目录下的 `data`，应立即停止、报告并只清除已确认的误写产物，绝不能以“清理测试目录”为由执行递归删除用户目录。
3. 安装验证脚本只能删除经 `Remove-SafeTree` 校验的隔离 `$TestRoot`；冻结发布、真实安装、用户媒体库和真实卸载目录不得作为测试清理对象。
4. 任何自检/卸载验证都不自动等于授权删除其他残留；目标不明确时停下来问用户。

## 4. 权限与审批

1. 本项目任务默认使用 **工作区写入（`workspace-write`）+ 审批 `ask`**。不要把会话切换为 `danger-full-access`，不要把审批改为 `never`，也不要要求用户为了检测、构建或清理这样做。
2. 需要写项目工作区之外的位置时，先说明具体路径和原因并取得用户明确同意；只允许最小必要操作，完成后立刻恢复安全权限。用户之前给出的宽泛权限不能扩展成删除其个人目录的授权。
3. 不要尝试修改 DSH 的权限状态、沙箱配置、安全软件或审批机制来绕过限制。不要通过重启、提权、关闭占用进程、接管文件所有权等方式强行删除被拒绝/占用的文件。

## 5. 发现异常时的强制动作

1. 如果命令输出出现 `Remove-Item ... denied`、大量 “being used by another process”、“目录不是空的”、目标变量为空或是用户目录、或删除范围明显超出项目，立即停止该工具/会话，不重试、不换用更强权限重试。
2. 立即报告：实际命令、解析后的目标路径、已经发生的后果、受影响范围；保留证据和恢复目录，不继续写入或清理现场。
3. 若怀疑已误删 DSH 或用户数据，先保全快照与证据，再评估卷影副本/备份的定向恢复；不要把恢复目录或备份当临时垃圾删除。

## 6. 常规工程约束

1. 先读 `README.md`、`CONTRIBUTING.md`、`docs/guides/PACKAGING.md`、`.local` 交接资料和 `git status`，尊重冻结输入、未跟踪/已忽略目录和历史归档；未经授权不改版本号、不 push、不打 tag、不发布。
2. 构建/测试产物放 `.local`、`build`、`dist` 等明确位置；不要为了清理而删除真实媒体库、用户配置、浏览器/聊天软件数据、其他项目或系统目录。
3. 修改后运行与实际改动匹配的测试、Windows PowerShell 5.1 解析检查和仓库卫生检查，并如实报告未验证项。

**规则优先级：安全与不越界删除高于任务完成速度。目标不明确时，停下来问用户；宁可留下可清理的临时目录，也不猜测路径执行递归删除。**
