# 文档总索引与维护约定

> 本页是 `docs/` 的入口：说明每份文档回答什么问题、以谁为准、什么时候必须更新。代码位置与测试地图见 [PROJECT_MAP.md](reference/PROJECT_MAP.md)，产品边界见 [DECISIONS.md](architecture/DECISIONS.md)。

## 目录结构

| 位置 | 内容 |
|---|---|
| 入口与当前状态（[../README.md](../README.md)、[../README.en.md](../README.en.md)、[STATUS.md](STATUS.md)、[ROADMAP.md](ROADMAP.md)、[CHANGELOG.md](CHANGELOG.md)） | 面向用户的发布说明、当前状态、路线图、当前更新日志 |
| [architecture/](architecture/) | 架构、模块依赖与分层解耦、产品决策、设计系统、源码级扩展指南、日语 UI 术语、安全模型与信任边界、schema v25 / v26 设计 |
| [guides/](guides/) | 打包与发布、元数据、代码签名评估 |
| [reference/](reference/) | 项目文件地图、性能基准、第三方组件与许可 |
| [history/](history/) | 阶段历史、压缩前的 CHANGELOG / ROADMAP 完整归档 |
| [releases/](releases/) | 各正式版本发布说明（历史事实不改写） |
| [plans/](plans/) | 技术方案、调研与决策记录（状态、复核日期、取代关系） |
| [workflow/](workflow/) | workflow-kit 入口、标准、AI 协议、采纳记录与模板（套件管理）；本项目选择与例外见 [ADOPTION.md](workflow/ADOPTION.md) |
| [INTERACTION_SPEC.md](INTERACTION_SPEC.md) | 交互与视觉规范入口；唯一权威内容仍为 [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) |
| [screenshots/](screenshots/) | README 与发布截图 |

## 1. 按任务选阅读顺序

| 目的 | 建议顺序 |
|---|---|
| 第一次了解产品 | [../README.md](../README.md) → [STATUS.md](STATUS.md) → [ARCHITECTURE.md](architecture/ARCHITECTURE.md) → [DECISIONS.md](architecture/DECISIONS.md) → [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) |
| 接手开发 / 改代码 | [../CONTRIBUTING.md](../CONTRIBUTING.md) → [PROJECT_MAP.md](reference/PROJECT_MAP.md) → [ARCHITECTURE.md](architecture/ARCHITECTURE.md) → [DEPENDENCIES.md](architecture/DEPENDENCIES.md) → [ROADMAP.md](ROADMAP.md) 的「当前状态」与里程碑 |
| 接手 / 按工作流开发 | 先运行 [context.ps1](../scripts/workflow/context.ps1)，再读 [工作流入口](workflow/README.md) → [采纳记录](workflow/ADOPTION.md) → [STATUS.md](STATUS.md) → [CONTRIBUTING.md](../CONTRIBUTING.md) |
| 新增分类 / 扩展名 / 页面 / 命令 / 主题 / 设置 / 迁移 / 备份字段 | [EXTENDING.md](architecture/EXTENDING.md) → [ARCHITECTURE.md](architecture/ARCHITECTURE.md) → [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) → [../CONTRIBUTING.md](../CONTRIBUTING.md) |
| 改 UI / 文案 | [DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) → [JAPANESE_UI_TERMINOLOGY.md](architecture/JAPANESE_UI_TERMINOLOGY.md) → [../CONTRIBUTING.md](../CONTRIBUTING.md) |
| 接元数据 / 在线来源 | [METADATA.md](guides/METADATA.md) → [DECISIONS.md](architecture/DECISIONS.md) §4 |
| 安全 / 威胁边界 | [../SECURITY.md](../SECURITY.md) → [SECURITY_MODEL.md](architecture/SECURITY_MODEL.md) → [PROJECT_MAP.md](reference/PROJECT_MAP.md) |
| 打包 / 发布 / 签名 | [PACKAGING.md](guides/PACKAGING.md) → [CODE_SIGNING.md](guides/CODE_SIGNING.md) → [CHANGELOG.md](CHANGELOG.md) 当前小节 → [releases/](releases/) |
| 性能 / 基准 | [BENCHMARK.md](reference/BENCHMARK.md) |
| 内部交接（本地忽略，不入库） | `docs/HANDOFF.md`（极简指针）→ `.local/v1.17.3/execution/HANDOFF.md`（唯一完整交接；含当前事实速查、红线与接手步骤） |

## 2. 文档分层与权威性

| 层级 | 文档 | 定位 | 冲突时怎么办 |
|---|---|---|---|
| 入口 | [../README.md](../README.md)、[../README.en.md](../README.en.md) | 面向用户的已发布版本功能、下载与限制说明 | 以已发布版本为准；新功能验收后才更新 |
| 规则 | [DECISIONS.md](architecture/DECISIONS.md)、[DESIGN_SYSTEM.md](architecture/DESIGN_SYSTEM.md) | 已确认的产品 / 技术边界与界面约定 | 先改约定文档，再改代码 |
| 现状 | [STATUS.md](STATUS.md)（快速入口）、[ARCHITECTURE.md](architecture/ARCHITECTURE.md) §7、[PROJECT_MAP.md](reference/PROJECT_MAP.md)、[ROADMAP.md](ROADMAP.md)「当前状态」、[CHANGELOG.md](CHANGELOG.md) 顶部、[releases/](releases/) | 当前版本、基线、模块地图、发布说明 | 以 `__version__`、git 历史与实际命令输出为准，发现漂移立即同步；STATUS 是精简入口，详细出处仍按本表 |
| 专题指南 | [PACKAGING.md](guides/PACKAGING.md)、[METADATA.md](guides/METADATA.md)、[EXTENDING.md](architecture/EXTENDING.md)、[JAPANESE_UI_TERMINOLOGY.md](architecture/JAPANESE_UI_TERMINOLOGY.md)、[CODE_SIGNING.md](guides/CODE_SIGNING.md)、[../CONTRIBUTING.md](../CONTRIBUTING.md)、[../SECURITY.md](../SECURITY.md)、[THIRD_PARTY.md](reference/THIRD_PARTY.md) | 某一领域的操作说明与边界 | 与 DECISIONS 冲突时以 DECISIONS 为准并修正文档 |
| 工作流 / AI 协作 | [workflow/README.md](workflow/README.md)、[workflow/ADOPTION.md](workflow/ADOPTION.md)、[../AGENTS.md](../AGENTS.md) | 本项目的 workflow-kit 采纳、等级与例外 | 套件标准与管理文件以套件版本为准；项目差异只写入采纳记录 |
| 历史归档 | [BENCHMARK.md](reference/BENCHMARK.md) 各次记录、[releases/v1.17.0.md](releases/v1.17.0.md)、[ROADMAP_HISTORY.md](history/ROADMAP_HISTORY.md)（阶段 0–7 已交付明细）、[history/CHANGELOG_ARCHIVE.md](history/CHANGELOG_ARCHIVE.md) 与 [history/ROADMAP_ARCHIVE.md](history/ROADMAP_ARCHIVE.md)（2026-12-27 压缩前快照，已脱敏） | 当时的环境、数字与决策过程 | 只读历史，不改写过去数字；新结论追加 |
| 内部交接 | `docs/HANDOFF.md`（tracked `.gitignore` 忽略；仅指向 `.local/v1.17.3/execution/HANDOFF.md` 唯一完整交接） | 当前事实速查、红线与接手步骤 | 不提交、不 `git add -f` |

## 3. 单一事实来源

| 事实 | 唯一来源 | 需要同步的位置 |
|---|---|---|
| 版本号 | `src/media_library/__init__.py::__version__` | CHANGELOG 当前小节、`docs/releases/vX.Y.Z.md`、STATUS、PACKAGING 摘要、ARCHITECTURE / ROADMAP / PROJECT_MAP / HANDOFF |
| 数据库 / 设置 schema | `database.py` / `settings.py` | PROJECT_MAP、ARCHITECTURE、PACKAGING、CONTRIBUTING、ROADMAP「当前状态」、HANDOFF |
| 测试基线（passed / skipped / 覆盖率） | 最新 CI 运行与 Release 证据；当前快照见 [STATUS.md](STATUS.md) | CHANGELOG 当前版本、`releases/vX.Y.Z.md`、ROADMAP「当前状态」、ARCHITECTURE §7、HANDOFF、CONTRIBUTING |
| 关键服务覆盖率基线 | [coverage_baseline.json](coverage_baseline.json) | `scripts/coverage_trend.py` 对照 |
| 发布产物大小与哈希 | 正式 Release / `SHA256SUMS.txt` | PACKAGING、`releases/vX.Y.Z.md`、winget / Scoop 清单 |
| 翻译键数 | `src/media_library/locales/{zh_CN,en,ja}.json` | DESIGN_SYSTEM §5、PROJECT_MAP、CONTRIBUTING、ROADMAP「当前状态」、CHANGELOG（当前未发布小节）、HANDOFF |
| 文件 / 测试计数 | [`scripts/repo_metrics.py`](../scripts/repo_metrics.py) | [STATUS.md](STATUS.md) 的 `repo-metrics` 生成块（`--write` 更新、`--check` 校验）；其他文档只链接该指标，不复制数字 |
| 当前发布快照 | 本表现有权威来源 + 正式 Release | [STATUS.md](STATUS.md)（精简入口）；每次发布或重要维护后先更新它，再同步详细文档 |
| 工作流规则与采纳等级 | [workflow/ADOPTION.md](workflow/ADOPTION.md)、当前套件版本 | 修改工作流做法前先更新采纳记录；套件管理文件不手改 |

## 4. 维护约定

- **区分当前与历史**：当前事实写在各文档顶部或「当前状态」；已完成阶段保留当时的验证数字，不改写成新值；`docs/releases/vX.Y.Z.md` 发布后只补发布产物哈希，不改写正文结论。
- **不留占位符**：`PENDING_*` / `TODO` 不进入提交；未完成就写实际状态。
- **状态措辞统一**：`已本地提交 <hash>（未 push）`、`未发布`、`未签名`、`候选`，不使用含糊的“最新 / 已上线”。
- **链接可点**：相对链接必须指向仓库内真实文件；当前文档不记录具体本机证据路径，公开事实引用 CI / Release / 仓库内稳定文档。旧文档中的本机证据路径统一改写为 `<local-evidence>/...` 占位符（不是仓库路径，不保证外部可访问）；具体旧路径保留在该文件的 Git 历史中。
- **内部交接隔离**：`docs/HANDOFF*.md` 位于 tracked `.gitignore`（`/docs/HANDOFF.md`），不得提交或 `git add -f`；完整交接、工程规划、审阅稿与阶段证据归档在本地忽略的 `.local` 目录，公开文档只引用稳定结论。
- **当前事实自动校验**：修改数据库迁移（schema 版本）或 locale key 集合的提交必须通过 `scripts/check_release.py` 的「当前事实」校验（CI 已自动调用，无需新增依赖）；同时校验设置 schema 当前值。同步当前值时更新以下指定锚点句，**不要**改历史段落：`CONTRIBUTING.md` 的「当前数据库 schema … 设置 schema …」与「当前各 **N keys**」、`docs/architecture/DESIGN_SYSTEM.md` §5 的「当前各 **N keys**」、`docs/ROADMAP.md`「当前状态」首条 `- 基线：数据库 schema` 行、`docs/architecture/ARCHITECTURE.md` §7 的 `| 数据库 / 设置 schema |` 与 `| 翻译 |`（该行「当前各 N keys」片段）。删除或改名上述锚点同样会使校验失败；`docs/history/ROADMAP_HISTORY.md`、`CHANGELOG.md` 历史条目、`docs/architecture/JAPANESE_UI_TERMINOLOGY.md` 注明口径段与带日期历史记录中的 `v24` / `2,009` / `2,027` / `1238` / `1336` 等旧数字一律保留。
- **文件 / 测试计数自动生成**：源码 / UI / `test_*.py` 的当前计数只写在 [STATUS.md](STATUS.md) 的 `repo-metrics` 标记块中；运行 `python scripts/repo_metrics.py --write` 更新，不要手工修改该块。其他文档统一引用 STATUS 的自动生成指标，不复制精确数字；CI 的 `Repository metrics` step 与 `release.ps1` 均运行 `--check`。
- **改动文档后**：同步上表对应位置，并运行 `scripts/repo_metrics.py --check`、`scripts/check_release.py`、`scripts/check_repo_hygiene.py`、`git diff --check`；发布前按 [PACKAGING.md](guides/PACKAGING.md) 跑完整验证。
- **新增 / 删除文档**：同步更新 [PROJECT_MAP.md](reference/PROJECT_MAP.md)、本页与根 README 的「项目文档」区块。
- **快速状态入口**：[STATUS.md](STATUS.md) 汇总当前正式发布、基线、未发布维护改动与仍需关注事项；不要在其中复制会长期膨胀的逐次验证日志。
- **公开文档脱敏**：只写项目规则、任务范围、结果与验证；不得粘贴与用户 / 助手的逐轮对话、指令原话或授权原话，也不得写设计参考的软件 / 作品 / 模板 / 技能名称。第三方依赖、字体与资源的许可来源按必要范围保留。
