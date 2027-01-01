# 技术方案：在 Media Library 正式接入 workflow-kit

> 状态：accepted
> 负责人：RapidClimb
> 创建日期：2027-01-01
> 最后复核：2027-01-01
> 下次复核：2027-01-08
> 取代 / 被取代：无
> 关联 issue / PR：无

## 1. 问题与目标

Media Library 已有成熟的发布、文档、安全和测试流程，但接手仍依赖本项目自己的一套规则。`workflow-kit v1.0.0` 的试运行证明它可以在隔离副本完成初始化，但现有规则与套件有直接冲突，不能直接合并。

试运行结果（隔离副本，不改主工作树）：

- `check-workflow.ps1` 失败 19 项：现有 CI 的打包步骤调用 `powershell.exe`；18 个受跟踪文档有 449 处 `.local` / 本机路径。
- Media Library 仓库卫生检查失败 4 项：套件生成的 manifest 使用 CRLF、SVG 缺末尾换行、两个新的 PowerShell 脚本不含项目要求的 UTF-8 BOM。
- 393 个相对链接全部通过；`check_release.py` 通过；相关项目测试 34 passed / 1 failed，唯一失败来自上述卫生问题。
- Media Library 的发布链、安全删除桥接和部分测试仍明确依赖 Windows PowerShell 5.1；套件则要求 PowerShell 7 only。
- 套件新建的交互规范模板会与项目既有的设计系统文档重复。

目标：在不改变产品行为、不移动已发布 tag / Release 的前提下，正式接入套件，并让 `check-workflow`、`check-docs`、接手快照、项目卫生与适用测试全部通过。

验收标准：

1. 安装后 `check-workflow.ps1`、`check-docs.ps1`、`context.ps1` 均通过，且没有跳过检查。
2. 项目脚本、测试和 CI 不再执行 Windows PowerShell 5.1；`powershell.exe` 不作为自动化或维护入口。
3. 当前文档、历史归档和已发布说明各有明确规则，历史不被改写；当前事实不以本机路径作为唯一证据。
4. 文档索引、设计系统、PR 模板和当前交接只有一个权威入口，不出现第二套规范。
5. 项目卫生、版本元数据、架构守卫、定向与完成级测试、打包冻结自检和隔离安装验证通过；不发布新版本。
6. 仓库远端设置如需变更（push、必需检查、分支保护），单独取得 Owner 明确授权。

## 2. 非目标与限制

- 不改产品功能、不升 Media Library 版本、不重建或发布 1.17.3 资产；不移动或删除已发布 tag / Release。
- 不删除 `.local` 证据、备份和历史归档，不改写已发布说明和历史文档中的既有记录。
- 不把套件规则伪装成已生效的 GitHub 门禁；本地阶段只记录本地检查与自审，远端配置另行授权。
- 失败时回退本任务分支 / PR，不用强制重写历史。

## 3. 选项与决定

| 选项 | 做法 | 代价 / 风险 | 决定 |
|---|---|---|---|
| A | workflow-kit 先修正对成熟项目的兼容性（并入 `1.0.0`）；Media Library 同步迁 PowerShell 7、清理当前文档并接入 | 两个仓库、两个验证面 | **Owner 已接受** |
| B | 不改套件，全部在 Media Library 侧绕过：改写历史文档、手改生成文件、降低卫生规则严格度 | 破坏历史只读；升级时会被重新覆盖；维护成本高 | 不采用 |
| C | 只做临时豁免直接接入，以后再迁移 | 门禁长期红或被迫绕过 | 不采用 |

Owner 已明确：套件继续使用 `v1.0.0`，不新开版本号；本任务的兼容性修复在最终验证通过后更新本地 `v1.0.0` 标签（仓库无远端，未发布）。采纳等级为 **Tier B**。

## 4. 现有资产与复用

- 文档权威关系沿用 `docs/README.md`；设计系统继续以 `docs/architecture/DESIGN_SYSTEM.md` 为唯一规范。
- 复用现有 PR 模板、README、CONTRIBUTING、STATUS、CI、发布链、测试分片、安全删除守卫和当前交接路径。
- 套件复用 `bootstrap.ps1`、`check-workflow.ps1`、`check-docs.ps1`、`context.ps1`、技术方案与交接模板；不复制第二份标准。
- 新的 `docs/INTERACTION_SPEC.md` 作为指向现有设计系统的短入口，不重写设计系统。
- 保留 `.local` 环境、构建和发布证据；它们是本机工具与历史资料，不作为当前事实的唯一证明。

## 5. 实施边界与顺序

### 阶段 1：workflow-kit 兼容性修复（并入 1.0.0）

- `check-docs.ps1` 对 `docs/history/**`、`docs/releases/**` 和变更记录中的历史本机引用不作为当前错误。
- 支持可选 `.workflow-kit/config.json` 的 `checkDocs.localPathAllowlist`：每项必须有路径前缀、准确文件清单和原因；拒绝通配符与整份文档豁免；默认仍严格报错。
- 生成文件格式：manifest 用 LF；SVG 以换行结尾；补充套件自测。
- 不改产品规范；不修改已发布版本。

### 阶段 2：Media Library 的 PowerShell 7 迁移

- 7 个受跟踪 `.ps1` 文件（`packaging/`、`scripts/` 下）统一为 PowerShell 7；移除对 5.1 的说明和调用；`MediaLibrary.iss` 仍按 Inno Setup 保留 BOM。
- `scripts/safe_removal.py`、CI 的打包构建 / 安装验证 / 发布入口和测试中的调用全部改为 `pwsh`。
- 把“5.1 语法解析”测试改为 PowerShell 7 解析与行为测试；仓库卫生规则把 BOM 要求收窄到 Inno Setup `.iss`，PowerShell 7 脚本的 BOM 可选。
- 更新 `AGENTS.md`、CONTRIBUTING、PACKAGING、DECISIONS 及相关文档中的 5.1 表述与本机路径示例。
- 不改数据库、不使用真实媒体 / 凭据 / 网络；只在隔离环境中验证构建与安装。

### 阶段 3：正式接入文档

- 在本任务分支提交本方案。
- 初始化时使用现有交接路径 `.local/v1.17.3/execution/HANDOFF.md`；Adapter 记录和 manifest 保持一致。
- `docs/INTERACTION_SPEC.md` 指向现有设计系统；`docs/workflow/ADOPTION.md` 填写远端、版本来源、命令、评审方式、单维护者例外和 Tier B。
- 当前文档中作为证据的本机路径改为稳定证据或移入历史归档；确需引用的开发环境路径只在配置白名单中登记。历史 / 发布说明 / 变更记录不改写。
- `docs/README.md`、PROJECT_MAP、根 README 只增加工作流入口 / 映射，不复制规则。
- 当前交接更新为简短状态，注明套件版本、验证与未决事项。

### 阶段 4：并行与接口

- 套件兼容性修复与项目 PowerShell 迁移按阶段推进；共享契约是 `config.json` 的白名单格式和检查口径。
- 当前只有一个实现工作树，不另建并行工作树；如拆分任务，再按工作树规则执行。
- 最终接入验证依赖套件兼容性修复与项目迁移两边都完成。

## 6. 测试与验证

- 套件：PowerShell 7 smoke 测试，包含历史路径豁免、窄白名单、通配符拒绝、manifest LF、SVG 末尾换行；运行脚本语法检查与 `git diff --check`。
- 项目局部：`check_repo_hygiene.py`、`check_release.py`、`repo_metrics.py --check`、`check_architecture.py --check`、`test_ci_alignment.py`、`test_version.py`、`test_extension_guide.py`、`test_packaging_installer.py`、`test_release_hardening.py`、安全删除守卫回归。
- 完成级重型回归：项目全量分片测试（-W error）、Ruff、mypy、架构 / 发布元数据 / 卫生、UI 布局审计、打包冻结构建、冻结 `--self-check`、worker IPC 与隔离安装 / 升级 / 卸载验证。
- 检查真实退出码与输出；未运行或失败的项目不能写成通过。

## 7. 发布、回滚、安全

- 本任务不是 Media Library 发布，不修改版本、tag、Release 或已发布资产；验证产物只放本地忽略目录。
- 如迁移导致无法通过验证，回退本任务分支 / PR，不改已发布历史。
- 远端 push、创建 PR、设置必需检查 / 分支保护需要 Owner 另外明确授权；在获得授权前保持本地验证状态。
- 不删除本地证据；清理临时文件只经现有安全守卫和受管目录。
- 新脚本不引入凭据或网络依赖；不把真实媒体 / 用户数据带入测试。

## 8. 未决问题

1. 已决定：套件继续使用 `v1.0.0`；最终验证通过后移动本地 `v1.0.0` 标签到最终提交，不推送。
2. 已决定：Media Library 的采纳等级采用 Tier B；Tier C 的额外要求另列后续升级项。
3. 已决定：接受本方案；按阶段实施。
4. 待另行授权：push、PR、配置 GitHub 必需检查 / 分支保护。

## 9. 决定与状态

- Owner 决定：接受方案；版本保持 `v1.0.0`；采纳 Tier B。
- 接受的例外及复查日期：Tier B；Tier C 升级项下次复核日 2027-01-08。
- 状态变更记录：2027-01-01 创建为 draft；2027-01-01 Owner 接受并更新为 accepted。
