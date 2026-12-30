# 当前状态与发布快照

> 这是项目当前状态的快速入口。版本号仍以 `src/media_library/__init__.py` 为准，发布细节见对应 `releases/` 文档；本页在每次正式发布、重要维护合并或安全状态变化时更新。逐项变更与历史验证记录保留在 [CHANGELOG.md](CHANGELOG.md)、[DECISIONS.md](architecture/DECISIONS.md) 与 `.local/v1.17.3/` 证据中，本页只保留当前快照。

## 当前正式发布

| 项目 | 值 |
|---|---|
| 版本 | **1.17.2**（2026-12-26 发布） |
| 发布页 | https://github.com/RapidClimb/media-library/releases/tag/v1.17.2 |
| GitHub Latest | `v1.17.2` |
| Annotated tag | `v1.17.2` → `a4ff250e1e875cd93a7368a739421453cd76943e` |
| 签名状态 | **未签名**（`NotSigned`）；继续不引入代码签名 |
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

- 数据库 schema **v26**；设置 schema **v13**；界面状态 schema **v2**；三语 locale 各 **2,401 keys**。
- 以下文件 / 测试计数由 `scripts/repo_metrics.py --write` 生成，请勿手工修改：
<!-- repo-metrics:start -->
- 源码 Python 文件：**301**（其中 `ui/`：**169**）
- `tests/test_*.py` 测试文件：**208**
<!-- repo-metrics:end -->
- Ruff check / format、mypy 通过（2026-12-30 整理后复核）。
- 运行时依赖：**Python 3.14+**（`requires-python = ">=3.14"`；当前 CI 只验证 3.14）；冻结发布构建使用官方 Python 3.14.11、PySide6 6.12.1、libmpv 1.0.8（固定 `libmpv-2.dll` 哈希 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`）。
- 1.17.2 正式发布本地干净环境全量 pytest：**1706 passed / 4 skipped**（`-W error`，661.42s）；总体分支覆盖率 **86.61%**，13 个关键服务回退均在 1.0 个百分点阈值内。
- 1.17.3 未发布开发线最近全量门禁验证提交（`c325643`，2026-12-30）：单轮 4 分片并行全量 pytest **2216 executed / 2212 passed / 4 known skipped / 0 failed**（`-W error`），总体含分支覆盖率 **86.3627%**，13 个关键服务趋势检查 exit 0；quick UI `budgets_ok=true`；原生三档三语双主题 `--no-show` **2061 layouts / 0 finding**；Ruff / mypy / 架构守卫 / repo_metrics / release 1.17.2 / 仓库卫生 / 依赖门禁通过（证据 `.local/v1.17.3/evidence/accepted-batch-final/`）。此前 V1（`048c6c3`）与 D6 V1b（`2c829df`）均完成 3 次 4 分片并行 + 1 次串行全量门禁，历史数字见 `.local/v1.17.3/execution/HANDOFF.md` 与 `evidence/`。
- 1.17.2 的 GitHub Actions：发布提交 `a4ff250` 的 tag 触发 CI run `51930491116`（attempt 2）四个 job 全绿；发布后文档提交 `ee08e04` 的 CI run `51934953468` 同样全绿。
- 1.17.2 的 `SHA256SUMS.txt`、GitHub Release 资产 digest、冻结自检与隔离安装 / 升级 / 卸载验证均已回查一致。

## 已发布的 1.17.2 重点

- 漫画阅读模式与按条目 / 系列记忆；有序阅读 / 观看队列；搜索预览；多图对比；便携元数据导出；游戏完成状态与大屏模式；首次启动向导；暂不可用缓冲区；重复页检测。
- 智能合集、标签三态筛选与拖拽打标；每分类布局记忆。
- 网络请求 URL 安全加固与代理兼容、备份 / 归档读取上限、搜索索引回滚修复。
- 完整功能与限制见 [releases/v1.17.2.md](releases/v1.17.2.md) 和 [CHANGELOG.md](CHANGELOG.md)。

## 未发布的 1.17.3 开发线

以下改动尚未提升版本号，当前分支 `1.17.3-stability`，最近全量门禁验证提交 `c325643`（其后的静态审计修复、文档整理与恢复锁回归修复等本地提交，经维护者指定仅做定向测试与快速门禁验证；完整提交链见 `.local/v1.17.3/execution/HANDOFF.md`）；**未 push、未打 v1.17.3 tag、未创建或修改 GitHub Release**，源码版本仍为 `1.17.2`。发布仍以 [CHANGELOG.md](CHANGELOG.md) 顶部「未发布」与本地交接文档为准。

- 当前开发基线：数据库 schema **v26**（忽略隐藏 `is_ignored` 与操作日志迁移）、设置 schema **v13**、界面状态 schema **v2**；完整备份包格式为 v2（备份包格式版本，不是数据库迁移版本）。

- 数据安全与持久化：完整备份增加 **50,000 条目 / 2 GiB 总解压大小**上限且创建前对齐恢复端约束；Windows 目录联接不跟随；完整恢复与单库恢复均接入 Journal、持久回滚快照与外部原子标记，支持进程内失败回滚（含数据库全表逻辑内容摘要核验）与启动中断自动回滚，已提交完成的恢复在重启时不被误回滚；GUI 按数据目录单实例锁运行；备份、恢复、迁移前备份与启动恢复共用跨进程互斥锁，恢复期间进入应用级维护模式停止并阻止后台写任务，恢复 marker 保存相对目录名并支持 `rolled-back` 终止态与清理失败后的幂等恢复；普通设置保存不会误删凭据，完整备份剥离历史明文 TMDB Key 与代理 userinfo；播放音量 / 活动记录 / 界面布局 JSON 读取失败后首次保存先保留 `.corrupt-*` 备份，主窗口关闭在 `TaskCenter.shutdown()` 未停止前会延迟重试；导出 / 便携导出在 Journal 对账中校验目标完整性；凭据写入凭据管理器失败时立即剥离磁盘上的代理 userinfo 与明文 API key；忽略隐藏与操作日志持久化、完整备份包格式 v2 与拒绝保留设备名校验；统一 `AppError` / `ErrorInfo` 错误合同与脱敏（B5）；任务边界（B3）、缓存合同（B6）、测试世界与架构守卫（B7）。
- 架构与扩展：`categories.py` 不可变分类注册表（E1）、`ui/features/shell/surfaces.py` 表面契约（E2）、`app.py` 五段 wiring + `service_contracts.py` 窄协议（E3）、`EXTENDING.md` 扩展指南（E4）；纯 Python 控制器 / ViewModel（B4/U5）、`ui/rendering` 绘制层（U6）、图片页测试迁至公开契约（U11）、`ui/features/__init__.py` 功能切片登记（U9）。
- UI 与后台隔离：`AppShell` / `ChromeModel`（U1）、`PageDriver`（U2）、`ThemeSpec` / `LayoutSpec` / `ThemeManager` 与统一重绘（U3/U10/U12）、`CenteredDialog` 统一生命周期（U4）、`ErrorPresenter`（U7）、`ViewState`（U8）；用户媒体解析全部迁入隔离 worker（W1），PDF / 漫画 / 图片异步加载与关闭取消，封面统一走缩略图异步加载（C4）；元数据搜索 / 批量、更新检查与导入预览提交均接入对话框 `TaskScope`，遗留裸 daemon 线程清零（R-13 已关闭）。
- V1 后审阅修复与复验：D1–D5 修复 worker 取消二进制响应、封面 / 书签图标 EXIF 方向、PDF 加密探测问题分类缓存、worker 协议反序列化校验、搜索刷新重复 id；D6 完成 V1b 全量复验；D1–D4 对应风险 R-30～R-33 已关闭。
- 发布预检：`scripts/publish_frozen_release.ps1` 冻结字节发布工具；`release.ps1 -Publish` 拒绝含固定哈希的发布说明；CI 覆盖率步骤拆分、依赖审计 workflow、Dependabot 与官方 Python 3.14 发布环境引导脚本；支持范围收敛为 Python 3.14，必需检查为 3.14 测试与 `package-windows` 两项。

## 仍需关注（不阻塞 1.17.2 使用）

- **Pillow Dependabot #44（中危）**：`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`，Pillow 13.0.0 的 `ImageMath` 可触发硬件异常；当前代码不使用 `ImageMath`，PyPI 暂无修复版。安全审计 workflow 在修复前显式忽略该条并加了注释，上游修复后升级 Pillow 并移除忽略。
- DNS 重绑定不是完全防御范围；实际使用代理时目标解析由代理完成。
- 第二台干净 Windows 机器验证按计划暂缓。
- 不要使用含固定哈希正文的 `release.ps1 -Publish` 发布；使用冻结发布脚本并检查 `docs/releases/` 与 `SHA256SUMS.txt` 一致。
- 未关闭风险：**R-10**（V2～V4 发布 / 升级 / 卸载全链路验证）、**R-27**（仅余 V2 升版绑定的版本 / 发布文档同步）；`accepted` 延期风险仅剩 **R-02**（真实 ACL / 磁盘满原生故障注入环境限制）与 **R-11**（真实 OneDrive / WOF / DEDUP 样本限制）。R-01、R-03～R-06、R-13、R-15、R-16 已于 2026-12-30 修复并关闭（本地提交未 push）。
