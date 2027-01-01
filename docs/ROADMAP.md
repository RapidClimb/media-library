# 路线图与当前状态

> 快速状态快照见 [STATUS.md](STATUS.md)。历史工作项与逐项验证在 [ROADMAP_HISTORY.md](history/ROADMAP_HISTORY.md) 与 [history/ROADMAP_ARCHIVE.md](history/ROADMAP_ARCHIVE.md)（已脱敏）；本页只保留当前状态、版本里程碑与长期护栏。

## 当前状态（2027-01-01）

- 版本：**源码 1.17.3 已正式发布**（2027-01-01，未签名）；公开正式发布为 **v1.17.3**（GitHub Latest `v1.17.3`，tag → `e3c4d92`；[Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3)）。上一正式发布为 **v1.17.2**（2026-12-26，tag → `a4ff250`；[Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.2)）。
- 基线：数据库 schema **v26**、设置 schema **v13**、界面状态 schema **v2**、三语各 **2,401 keys**；文件 / 测试计数见 [STATUS.md](STATUS.md) 的自动生成指标。
- 运行 / 工程基线：Python 最低 **3.14**（当前 CI 只验证 3.14；3.15 尚无 CI 证据）；PySide6 6.12.1；mypy 2.5.0；libmpv 1.0.8（固定哈希见 [THIRD_PARTY.md](reference/THIRD_PARTY.md)）。CI 只有 `Test (Windows, Python 3.14)` 与 `Package and frozen self-check (Windows, Python 3.14)` 两个 job，`main` 两项必需检查对应这两个 job。
- 发布与证据：当前发布状态以 [STATUS.md](STATUS.md) 为准；发布流程、冻结字节与安装验证见 [PACKAGING.md](guides/PACKAGING.md)；历史发布说明在 [releases/](releases/)。
- 当前工作：1.17.3 稳定性与架构加固开发线已完成阶段 0～4B、批次 P/A/B/C/C4b、V1 收口、批次 D1–D6、静态全扫复验、审阅修复、V2 版本文档、安全守卫收尾、2027-01-01 两轮审阅修复、完整重建验证（构建源码 `6d5f021`）与 V4 发布；[v1.17.3 Release](https://github.com/RapidClimb/media-library/releases/tag/v1.17.3) 已发布并设为 Latest，CI run `53119026288` 两个必需 job 通过，R-10 关闭，详见 [PACKAGING.md](guides/PACKAGING.md) §6。
- 2027-01-01 两轮审阅修复：阻断完整恢复 / 回滚的目录链接目标，恢复成功后强制退出且不记录旧游戏会话，暂停恢复期间的游戏计时写入，回滚失败后关闭设置对话框即退出；跨版本回滚按原始 schema 恢复并校验后再由启动迁移；`--self-check` 共享 GUI 单实例锁、持锁写报告并容忍 app 导入失败，`gui.py` 延迟加载 Qt / UI；WorkerLane 修复阻塞写入、取消控制帧与超时 generation 竞态；安装验证强制隔离 home 与路径引号；构建 marker、`build-manifest.json` 与冻结发布预检共同绑定来源提交和安装器 / 便携包字节，未跟踪文件计入 dirty。完整全量 **2272 executed / 2268 passed / 4 skipped / 0 failed**、分支覆盖率 **86.7819%**，证据见 [STATUS.md](STATUS.md) 与 [PACKAGING.md](guides/PACKAGING.md) §6。

## 版本里程碑

| 版本 | 主题 |
|---|---|
| v1.0.0 | 阶段 1–10 完成：馆藏扫描、内嵌播放、游戏计时、元数据、标签、书签、整理移动、打包与自检 |
| v1.1.0 | 播放器重写（PotPlayer 风格）、安装器默认非系统盘、整理记录 |
| v1.2.x | DLsite 元数据：从自动抓取改为手动触发，最终切换公开只读 API + 可配置代理 |
| v1.3.x | 设置页、浅色 / 深色主题、版本号徽标 |
| v1.4.x–v1.10.x | 任务中心、控制器拆分、备份 / 导出 / 恢复、封面缓存、使用指南、目录监视、后台预取与基准 |
| v1.11.0–v1.13.0 | 工业机能风 UI、QSS → QPainter、全面去 QSS、多来源在线元数据 |
| v1.14.x | 猫娘 Logo、批量元数据、持久缓存、FTS5 搜索与高级筛选、标签树 / 别名 / 评分、空态换行修复 |
| v1.15.x | 在线来源开关、凭据迁入 Windows 凭据管理器、公开仓库审计与脱敏、Pillow 安全更新 |
| v1.16.0 | 发布工程基线：动态版本、`release.ps1`、CI 3.12/3.13、诊断包、代码签名评估 |
| v1.16.5 | 虚拟合集、馆藏体检、导入预览、阅读器、工业机能风 UI 重构 |
| v1.16.8 | 图片管理、混合合集、只读磁盘 / 重复查找、性能优化与代码精简 |
| v1.17.0 | 三语、全文搜索跳转、阅读器与全局版式、本地元数据与派生规则、扫描规则 UI、AVIF/HEIF、手动更新检查、高 DPI UI 收口、10k/30k/50k 合成基准 |
| v1.17.1 | 可读性、日语用字、短词搜索、完整备份、图片查看器与发布门禁 |
| v1.17.2 | 漫画阅读 / 队列 / 搜索预览 / 多图对比 / 游戏包 / 首启向导 / 维护与发布工程 |
| v1.17.3 | 数据可靠性、安全、解析进程隔离、架构与 UI 稳定性加固；2027-01-01 发布 |
| v1.17.3 | 稳定与安全加固：恢复 / 备份互斥、凭据与本地状态保护、worker 解析隔离、后台任务与 UI 稳定性、架构与测试底座 |

## 历史规划归档

压缩前的完整规划、逐项验收与当时测试数字在 [history/ROADMAP_ARCHIVE.md](history/ROADMAP_ARCHIVE.md)；更早的阶段 0–7 细节在 [ROADMAP_HISTORY.md](history/ROADMAP_HISTORY.md)。历史归档只读，当前状态以本页与 [STATUS.md](STATUS.md) 为准。

## 其他候选方向（非承诺）

- **真实大库与目标机器验收**：在目标机器上以真实数万条馆藏复测扫描、列表模型刷新 / 绘制、缩略图与全文索引；根据结果继续评估列表虚拟化、分页与增量渲染。
- **维护与整理工作流**：批量移动预览 / 进度 / 取消、馆藏体检的错误恢复与日志可见性（重复与相似图片的人工决策流程已纳入 v1.17.2 的 N-13）。
- **阅读与搜索细节**：更多阅读格式仅在有明确需求时评估（CBR / RAR、MOBI / AZW3 等）；字幕 / LRC 命中到时间轴定位；大文本搜索体验优化；PDF / DOCX 的全文索引与搜索。
- **分发与工程**：代码签名（v1.17.1 决定不签名，继续评估，见 [CODE_SIGNING.md](guides/CODE_SIGNING.md)；未来可优先考察 SignPath Foundation 等 OSS 免费方案）、第二台干净机器验证（按维护者决定暂缓）、可选依赖审计与打包体积优化。

## 工程护栏（每个版本都适用）

- 每阶段只做可演示、可验收的完整功能；先更新设计 / 边界再动代码。
- 新迁移必须递增并配测试；不重写已发布迁移；迁移前自动快照。
- UI 改动必须通过布局审计、三语 / 浅深主题 / 最小窗口 / 150% 缩放检查，并重拍受影响截图。
- 文案与用字改动必须三语同步（键集合与占位符一致），并通过文本适配与对比度守卫；日语用字以术语对照表为准（P2-4）。
- 文档中的当前事实、截图数量、发布产物哈希与真实验证状态同步更新；不把内部交接文档与本地证据提交。
- 不触碰真实媒体、真实安装目录与既有已发布资产；发布动作需明确授权。

## 明确不做

实时文件监控、自动整理、媒体服务器、云同步、账号 / 遥测、DRM 绕过、自动下载安装更新、插件系统、通用自定义字段、macOS / Linux 支持。
