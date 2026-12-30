# 更新日志

> 当前源码版本为 **1.17.3**（2026-12-31 安全守卫收尾后重建候选，尚未公开，未签名）；公开最新正式版仍为 **1.17.2**（2026-12-26 已发布、未签名）。当前事实速查见 [STATUS.md](STATUS.md)，发布说明见 [releases/](releases/)。
>
> 本页只保留未发布维护、当前版本与最近两个版本的摘要；逐项实现记录与历史验证日志在 [history/CHANGELOG_ARCHIVE.md](history/CHANGELOG_ARCHIVE.md)。

## v1.17.3（2026-12-31，本地候选，尚未公开，未签名）

### v1.17.3 维护与安全加固

本版本聚焦数据可靠性、安全边界、后台任务生命周期与架构稳定；完整说明见 [releases/v1.17.3.md](releases/v1.17.3.md)。

- 安全守卫收尾与候选重建（2026-12-31，本地，未 push / 未打 tag / 未发布）：提交 `093ba47` 将构建 / 安装验证 / 环境引导 / worker 验证 / UI 审计 / 基准脚本的递归删除统一接入 `scripts/SafeRemoval.ps1`，UI 审计与 worker 验证拒绝清理调用方提供的任意目录，并补守卫回归；在干净提交 `093ba47` 上完成冻结构建 exit 0（119.46 秒）、冻结 `--self-check`（隔离 `MEDIA_LIBRARY_HOME`）`ok=true` / `frozen=true` / `app_version=1.17.3` / schema 26 / settings 13 / 2,401 keys，冻结 worker IPC 验证通过，隔离安装 / 升级 / 卸载验证 `INSTALL VERIFY: PASS`；4 分片全量 **2244 executed / 2240 passed / 4 skipped / 0 failed**（`-W error`，262.3 秒，含分支覆盖率 **86.2698%**）与 `coverage_trend.py` 关键服务趋势通过；Ruff / mypy / 架构 / 发布元数据 / 仓库指标 / 仓库卫生 / `test_version.py` / pip check / pip-audit 通过；产物大小与 SHA-256 见 [releases/v1.17.3.md](releases/v1.17.3.md) 与 `.local/v1.17.3/final-dist-release/SHA256SUMS.txt`；原 H1/H2 冻结资产与 V3 证据归档于 `.local/v1.17.3/history/`。

- 数据安全与供应链收敛（2026-12-30，本地提交未 push）：完整恢复与单库恢复接入持久回滚快照 `backups/restore-rollback/` 与外部原子标记 `active-restore.json`，启动时自动回滚进程中断现场并支持全表逻辑内容摘要核验；单库恢复接入 Journal，`metadata-export` / `portable-export` 在 Journal 对账中校验目标完整性；4 项对话框后台任务（元数据搜索 / 批量、更新检查、导入预览提交）迁移至 `TaskScope`，遗留裸 daemon 线程清零；凭据管理器写入失败时立即原子重写配置剥离代理 userinfo 与 TMDB 明文 key；GitHub Actions 全部固定到 40 位 commit SHA（保留 `# v7` 注释供 Dependabot 跟踪）。关闭 R-01、R-03～R-06、R-13、R-15、R-16，`accepted` 仅余 R-02、R-11；单轮 4 分片全量 **2216 executed / 2212 passed / 4 skipped**、总体含分支覆盖率 **86.3627%**、quick UI 与原生 2061 layouts 0 finding 通过（提交 `c325643`，证据 `.local/v1.17.3/evidence/accepted-batch-final/`）。

- 静态审计恢复加固与精简（2026-12-30，本地提交 `268a88b` / `48a7b41` / `506d671`，未 push）：修复已提交（`done`）恢复在清理标记前进程硬杀时重启误回滚并改写 Journal 状态的缺陷（标记推进 `applied` 并兼容 Journal `done` 判定做幂等收尾）；恢复与启动恢复入口加跨进程恢复互斥锁，防止多实例并发互删回滚快照或交叉回滚；清理更新检查遗留未使用信号桥与零引用常量，回滚 / 任务失败日志改记完整异常堆栈。按定向测试与快速门禁验证通过。

- 审阅与整理修复（2026-12-30，本地提交 `0efdfaf`，未 push）：凭据读取失败或配置回退后的普通设置保存不再误删 TMDB Key / 代理凭据，只有网络与在线来源页面的明确清除才删除；网络页重新填写同一已存账号而密码留空时复用已存密码，凭据库仍不可读时拒绝用空密码覆盖，修改已存账号但未填密码也拒绝覆盖；完整备份快照剥离历史明文 `tmdb_api_key` 并丢弃畸形代理 URL userinfo；恢复 marker 改存相对目录名并新增 `rolled-back` 终止态，回滚成功先持久化终态，marker 写入 / 清理失败时由 Journal `rollback` 记录或 `apply-complete` 资源提供幂等判定，重启不再误回滚已完成恢复或再次回滚；备份、恢复、迁移前备份与启动恢复统一取跨进程互斥锁，GUI 增加单实例锁，恢复前进入应用级维护模式，恢复成功后保持维护并自动关闭设置对话框与主窗口；设置页存储任务运行期间阻止关闭对话框，回滚失败保持维护模式，维护期间拒绝后续恢复与存储写任务；全库扫描接入协作取消，PDF 排队旧任务跳过，主窗口关闭收尾目录查询管理器；播放音量、活动记录与界面布局 JSON 在损坏 / 不可读后首次保存前先保留 `.corrupt-*` 备份再原子写入；主窗口在 `TaskCenter.shutdown()` 未于等待窗口内停止时忽略关闭并延迟重试，不再销毁窗口后继续写库；清理项目内 8 项可再生缓存，修正测试替身 / 关闭语义适配并固定 Webtoon 场景审计加载等待。验证（2026-12-30）：Ruff check / format 574 files、mypy 301 source files、architecture、repo_metrics 301 / 169 / 208、hygiene 615、pip check、`coverage_trend.py` 通过；4 分片全量 **2241 executed / 2237 passed / 4 skipped / 0 failed**（`b342f52` 复跑，250.4 秒），含分支覆盖率 **86.2698%**。

- 审阅修复（2026-12-30）：worker lane 的 stdin 关闭统一经 `_write_lock` 与帧写入互斥，写管道同时捕获 `OSError` / `ValueError` 并清理 `_pending`、按 `worker_exited` 归一为 `LaneError`，`on_request_id` 移到请求帧写出之后且在写锁外调用（避免取消通知先于请求帧或回调重入死锁）；CI 两个 Noto 字体固定到 `google/fonts` 提交 `2894aab31764f10f29c421bdfd2340d3b382d384` 并强制校验 SHA-256；`dev` 依赖固定 `pytest==9.2.0`、`ruff==0.17.8`；修正 `STATUS.md` 对 v25/v26 的描述并把 `STATUS.md` 数据库 / 设置 schema 行纳入 RV-37 `check_release.py` 当前事实门禁。

- 稳定性：窗口关闭 / 删除后，延迟的选择同步回调先检查 `shiboken6.isValid`，不再访问已销毁的 `LibraryGridView`；新增窗口销毁后回归验证。CI 首轮 tag run 的 3.12 偶发生命周期失败已有直接覆盖。
- 测试隔离：`test_benchmark_ui_quick_smoke_writes_report` 只验证报告结构，不在 pytest 子进程里重复校验对共享 runner 负载敏感的计时预算；预算仍由独立的 CI quick UI 步骤与 `--check-budgets` 校验，测试字体目录改为继承 `QT_QPA_FONTDIR`。`test_stage4_fulltext_index_dialog_toggle_start_clear` 在开启全文搜索后等待自动索引任务结束，再断言运行按钮启用，避免共享 runner 上的时序竞态。
- 完整备份恢复：保留 manifest 16 MiB 限制，新增 **50,000 条目 / 2 GiB 总解压大小**上限；恢复前拒绝超限归档，测试覆盖条目数与总大小拒绝路径。
- 审阅修复（2026-12-27）：`scripts/publish_frozen_release.ps1` 改为按名称校验 `Test (Windows, Python 3.14)` 与 `Package and frozen self-check (Windows, Python 3.14)` 两个必需 CI job，不再依赖已过期的 job 数量；新增 `filesystem.walk_without_links()`，媒体发现、全文索引、混合合集启动 / 媒体发现与 inbox 分类建议不再跟随 Windows 目录联接，跨盘移动在清单阶段拒绝含 junction 的文件夹；`backup_full()` 创建前复用恢复端的 50,000 条目 / 2 GiB 校验，避免生成无法恢复的包；同步 `CONTRIBUTING.md` 的 mypy 2.5.0 固定版本与当前测试 / Ruff 计数。
- 文档维护：新增 `scripts/repo_metrics.py`，把源码 / UI / `test_*.py` 文件计数收口到 `docs/STATUS.md` 的 `repo-metrics` 生成块（`--write` 更新、`--check` 校验，CI 与 `release.ps1` 接入）；ROADMAP、PROJECT_MAP、ARCHITECTURE 不再复制当前精确计数，统一引用 STATUS 的自动生成指标。
- 审阅修复验证（2026-12-27，`.local/v1.17.2/release-env` 刷新为 PySide6 6.12.1 + mypy 2.5.0，`pip check` 通过）：全量 pytest **1722 passed / 4 skipped**（`-W error`，619.83s，日志 `.local/review-media-library/pytest-metrics-final.log`），总体分支覆盖率 **86.62%**（46,676 / 52,237 statements、9,920 / 13,100 branches），13 个关键服务均未回退；Ruff check / format 475 files、mypy 268 source files、`check_repo_hygiene.py`、`check_release.py`、`repo_metrics.py --check`、quick UI `budgets_ok=true` 通过；新增 junction / 备份上限 / 发布脚本契约回归 10 项与仓库指标契约 2 项。
- 发布工具：新增 `scripts/publish_frozen_release.ps1`，默认只读预检（main 干净、annotated tag 与远端 tag、成功 CI、资产 / `SHA256SUMS.txt` / 发布说明哈希、无同名 Release），`-Publish` 才通过 GitHub API 建 draft、上传、发布并回查；不重建、不建 tag、不 push。`scripts/release.ps1 -Publish` 遇到发布说明含固定 SHA-256 时拒绝执行，防止先重建导致哈希不一致。
- 构建 / CI：新增 `scripts/bootstrap_release_env.ps1` 引导官方 Python 3.14.11 独立环境并校验安装包 SHA-256；CI 覆盖率测试拆成独立 step，避免退出码被覆盖；新增 Dependabot 配置与每周 `security-audit.yml`（`pip-audit`，当前显式忽略尚无修复版的 `GHSA-rr9w-vmjp-9cg9`）。
- 文档：新增 [STATUS.md](STATUS.md) 作为快速状态入口；本页的 `v1.17.2` 已发布记录保持不可改写。未提升版本号；下一版发布前再统一更新版本、基线数字与发布说明。
- 仓库卫生（2026-12-27）：清理 `.local/v1.17.2` 下可重建的 mypy / coverage 缓存、一次性 API 推送 / CI 等待脚本、旧安装包残留与临时 PR / CI 摘要（约 118 MiB）；用户确认保留历史阶段证据、旧测试包、旧版 winget 清单与历史基准脚本。新增 `scripts/check_repo_hygiene.py` 并在 CI 的 `Repository hygiene` step 执行：拒绝跟踪缓存 / 构建产物 / 日志 / 临时文件、空文件、大小写碰撞、CR 换行、缺少末尾换行、非 UTF-8 与无 BOM 的非 ASCII Windows 脚本。`.gitattributes` 统一 `* text=auto eol=lf`，`.gitignore` 增加 `.coverage`、`coverage.json`、日志 / 临时文件模式；移除 1 个 Markdown BOM，补齐 5 个文档的末尾换行。
- 支持范围（2026-12-27）：Python 支持基线为 **3.14**。`pyproject.toml` 的 `requires-python` 为 `>=3.14`（允许未来 3.15 安装，但当前 CI 只验证 3.14）、Ruff 目标 `py314`、mypy Python 3.14；CI 移除 3.12 / 3.13 版本 matrix，由单个 `Test (Windows, Python 3.14)` 执行 lint / 类型 / 发布元数据 / 仓库卫生 / 覆盖率 / quick UI，`package-windows` 继续使用 3.14；main 分支保护的必需检查同步收敛为 3.14 测试与 package 两项。历史 3.12 / 3.13 记录不改写。
- 依赖：Dependabot PR #4 将 GitHub Actions 升至 `checkout@v7` / `setup-python@v7` / `upload-artifact@v7`；PR #6 将 mypy 从 1.20.2 升至 2.5.0；两者均通过 Windows Python 3.14 CI 后合并。
- 依赖：Dependabot PR #5 将 PySide6 6.11.0 升级到 6.12.1；Qt 6.12 弃用 `QDragEnterEvent` 的 QPoint 构造重载，相关拖放测试改用 QPointF（5 个失败的弃用警告回归已修复）。当前开发 / 构建环境改为 PyPI PySide6 6.12.1；历史 1.17.2 的 6.11.0 记录保留。
- 维护批次验证（工作树基于 `ee08e04` + 本轮改动，使用官方 Python 3.14.11 干净环境与 CI 同款 Noto 字体）：全量 pytest **1709 passed / 4 skipped**（`-W error`，628.61s，`.local/v1.17.2/maint_coverage.log`），总体覆盖率 **86.59%**（46,600 / 52,166 statements、9,886 / 13,068 branches），13 个关键服务回退均未超过 1.0 个百分点阈值；Ruff check / format 468 files、mypy 268 source files、`test_version.py` 18 passed。相关 UI / 备份 / 发布脚本 / CI 守卫测试 46 passed（见各提交记录）。
- 仓库卫生批次验证（2026-12-27，工作树基于 `fb096a3` + 本轮改动，使用官方 Python 3.14.11 干净环境与 CI 同款 Noto 字体）：全量 pytest **1710 passed / 4 skipped**（`-W error`，558.75s，`.local/v1.17.2/hygiene_coverage.log`），总体覆盖率 **86.61%**（46,610 / 52,166 statements、9,889 / 13,068 branches），13 个关键服务回退均未超过 1.0 个百分点阈值；Ruff check / format 469 files、mypy 268 source files；新增 1 个卫生守卫测试（原 1709 + 1），不改变产品代码。
- Python 3.14-only 验证（2026-12-27，使用官方 Python 3.14.11 干净环境 + CI 同款 Noto 字体）：全量 pytest **1710 passed / 4 skipped**（`-W error`，593.42s，`.local/v1.17.2/py314_only_pytest.log`）；按 `py314` 目标运行 Ruff 格式化 51 个文件（PEP 758 异常语法风格），Ruff check / format 469 files、mypy 268 source files 通过。
- 历史文档压缩（2026-12-27）：本文件只保留未发布、当前版本与最近两个版本的摘要；脱敏后的历史日志归档到 [history/CHANGELOG_ARCHIVE.md](history/CHANGELOG_ARCHIVE.md)。归档中的用户 / 助手对话原话、指令过程与外部设计参考名称已移除。
- GitHub 页面与文档结构（2026-12-27）：README 中 / 英文增加 Python 3.14+ 徽章、分类文档入口与「参与与反馈」；`docs/` 重组为 `architecture/`、`guides/`、`reference/`、`history/`（根目录只留 README / STATUS / ROADMAP / CHANGELOG），全仓链接、当前事实锚点与测试路径同步；新增 PR 模板；GitHub About 简介更新为三语并补齐 topics（不启用 GitHub Pages）。
- 公开文档脱敏（2026-12-27）：清理历史文档与设计记录中针对维护者的逐轮对话原话、指令过程、外部设计参考名称与“借某软件布局”的表述；统一改为项目范围、设计规范与验证结果记录。`docs/` 当前文档、历史归档、`README` / `README.en` 与 `docs/releases/` 同步；代码模块 / 类的既有 `endfield_*` / `Endfield*` API 名称不改。
- 安全状态（2026-12-28，1.17.3 开发线，**尚未发布**）：当前正式发布仍为 v1.17.2，本段描述的是未发布开发分支的候选加固，不改变 v1.17.2 的 tag、Release、资产或历史发布说明。开发分支推进了输入 / 归档 / 字幕 / XML / 导入预算，代理凭据迁移与备份 / 诊断脱敏，统一 HTTPS 出站主机白名单与更新检查逐跳校验，构建链哈希与 libmpv 下载校验，以及安全模型文档与回归守卫；已知依赖告警 Pillow 13.0.0 `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9` 仍无上游修复版，应用不调用 `ImageMath`，审计流程保留带复查日期的单一忽略。完整安全边界、已知限制与发布前门禁见 [../SECURITY.md](../SECURITY.md) 与 [architecture/SECURITY_MODEL.md](architecture/SECURITY_MODEL.md)；发布前仍需全量测试与原生冒烟，不对安全性作绝对承诺。
- 错误合同与边界 DTO（2026-12-28，1.17.3 开发线，**尚未发布**）：新增 `errors.py`（`AppError` / `ErrorInfo` / `to_app_error` / `format_error_for_user` / `sanitize_error_detail`）与 `boundary_contracts.py` 冻结 DTO；备份恢复、移动 / 撤销、导入预览、读取器与更新检查旧异常保持兼容并提供统一字段与 `retryable`；任务失败事件携带 `error_info`，关键 UI 失败路径改用本地化包装与脱敏 detail（不直接展示原始 `str(exc)`）；三语新增 18 个 `error.app.*` key 至 2,397，数据库 / 设置 schema 不变。
- 源码级扩展指南（2026-12-28，1.17.3 开发线，**尚未发布**）：新增 `docs/architecture/EXTENDING.md`，说明新增分类 / 扩展名 / 动作、页面 / Surface、命令 / 菜单、主题 token / ThemeSpec、设置字段 / 数据库迁移 / 完整备份字段与测试 / 三语 / 无障碍的必改 / 可改 / 禁止文件、步骤与反例；文档索引与 `CONTRIBUTING.md` 验证命令已同步，新增 `tests/test_extension_guide.py` 守卫文档链接与当前 schema / locale / 备份 / 分类事实；不提供插件系统。
- 测试世界与架构守卫（2026-12-28，1.17.3 开发线，**尚未发布**）：新增 `tests/support/` 的 `TestWorld` / `AppContextBuilder` 与仅测试支持用的假扩展 / 假服务工厂（默认禁用在线元数据与真实凭据，不注册生产）；新增 `tests/test_world_invariants.py` 表驱动覆盖备份 v1/v2 闭环与失败回滚、路径 / junction / 归档成员边界、元数据导入边界与回滚、搜索索引无重复 / 陈旧引用；新增 `scripts/check_architecture.py` + `scripts/architecture_baseline.json` 与 `tests/test_architecture_guard.py`，并在 CI 增加 `--check` 守卫 UI SQL / 阻塞 I/O、功能切片、新增 mixin、私有控件测试引用基线、`MainWindowMixinBase` 的 `Any` 声明与公共异常 / DTO 约束；不改变数据库 schema、设置 schema、locale 键或版本号。
- 主窗口表面契约（2026-12-28，1.17.3 开发线，**尚未发布**，E2）：新增 `ui/features/shell/surfaces.py`（不可变 `SurfaceSpec` / `SurfaceRegistry` / 可选 `SurfacePageContract` / `DEFAULT_SURFACE_REGISTRY`），由分类注册表派生导航顺序、标题键、命令 / 快捷键、页面工厂与信号；`MainWindow` 据此生成导航按钮、`nav.<key>` 命令与惰性页面，并转发刷新 / 重译 / 主题 / 关闭清理钩子，保留旧导航常量与私有页面属性兼容层；新增 `tests/test_surface_contract.py` 5 项，不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- Chrome 模型与 AppShell（2026-12-28，1.17.3 开发线，**尚未发布**，U1）：新增 `ui/features/shell/chrome_model.py`（冻结、无 Qt 的 `ChromeAction` / `ChromeModel`）与 `app_shell.py`（`AppShell` 按模型渲染 `inline` / `stacked` 页头、解析翻译、转发动作与命令并随语言重译）；`UnavailablePage` 与 `ImageBrowserWidget` 试点迁移，保留旧属性 / 信号兼容层并支持注入 `chrome_shell_factory`；新增 `tests/test_shell_chrome.py` 5 项，不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 统一对话框生命周期（2026-12-28，1.17.3 开发线，**尚未发布**，U4）：`CenteredDialog` 新增 `register_cleanup` / `register_timer` / `register_task` / `cleanup_names` / `cleanup_done`，在 `accept` / `reject` / `done` / `closeEvent` / `finished` / `destroyed` 路径执行一次性逆序清理，单个回调异常写日志且不阻断其余清理；持后台资源 / 定时器的对话框迁移到统一生命周期，移除分散的关闭清理副本并断开长生命周期信号；新增 `tests/test_dialog_lifecycle.py` 5 项，不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 对话框后台资源清理（2026-12-28，1.17.3 开发线，**尚未发布**，F-02/F-08/F-09）：全文搜索迁到应用级任务运行时并补 SQLite 短索引 / 结果循环取消点，关闭销毁不再阻塞或销毁运行中的 QThread；图片查看 / 对比 / 漫画解码迁到应用级具名解码池，关闭仅取消令牌并丢弃迟到结果，不析构运行中的池；设置存储页磁盘扫描在 Esc / 关闭 / 接受路径幂等取消并释放 `heavy_disk` 槽位；新增 `tests/test_ui_lifecycle_cleanup.py` 7 项，不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 语义主题规范与组件目录（2026-12-29，1.17.3 开发线，**尚未发布**，U3）：新增 `ui/features/theme/spec.py`（不可变 `ThemeSpec` / `ThemeRegistry` / `DEFAULT_THEME_REGISTRY`，语义颜色角色与 `ThemeLayout` / `ThemeMotion` 引用；`with_spec()` 隔离扩展；不提供插件主题机制），旧 `endfield_tokens` / `token_color` / `endfield_card_palette` / `card_palette` / `THEMES` / `set_active_theme` / `widget_theme` 保持兼容并统一经注册表解析，`TYPE_SCALE` / `SPACE_SCALE` 与动效常量由 ThemeSpec 派生、移除硬编码色值；新增开发审计脚本 `scripts/ui_component_catalog.py`（3 语言 × 2 主题 × 100/125/150% 共 18 张截图基线 + 0 finding）与 `tests/test_theme_system.py` 6 项（含硬编码色值 / 主题名字面量守卫），不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 扩展设计 Token（2026-12-29，1.17.3 开发线，**尚未发布**，U10）：`ui/features/theme/spec.py` 新增不可变 `LayoutSpec`（窗口 / 侧栏 / 页头 / 详情宽度、卡片与网格尺寸、切角、边框 / 选中 / 焦点 / 强调条 / 命中区、零圆角零阴影、对话框节奏、密度 `compact` 与控件 / 行高）与 `BreakpointSpec`（游戏网格 540 / 900、窄窗口 1120），`ThemeMotion` 扩展缓动控制点 / 淡入起点 / 退出下限；`paint_kit` / `main_window_chrome` / `library_grid_view` / `game_fullscreen_cards` / `main_window` / `endfield_chrome` / `endfield_buttons` / `endfield_style` / `motion` 改读集中 token，组件目录 `manifest.json` 记录 `layout_tokens` 快照且 18 组仍 0 finding；新增 `tests/test_design_tokens.py` 5 项并明确禁止新增裸布局魔数；不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- ThemeManager 与统一重绘通知（2026-12-29，1.17.3 开发线，**尚未发布**，U12）：新增 `ThemeManager` / `theme_manager` 单一切换入口，切换时清空主题派生缓存、发出 `theme_changed` 信号并弱引用通知注册组件，已销毁 QObject 与监听异常隔离；MainWindow / SettingsDialog / AppShell / 组件目录接入并随生命周期注销，`set_active_theme` / `active_theme` / `token_color` / `card_palette` 旧 API 保持兼容；新增 `tests/test_theme_manager.py` 6 项，组件目录 18 组仍 0 finding；不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 统一错误与状态反馈（2026-12-29，1.17.3 开发线，**尚未发布**，U7）：新增 `ui/features/common/error_presenter.py::ErrorPresenter`，按对话框 / 内联条 / 状态反馈展示三语消息并脱敏技术 detail，支持重试 / 取消回调、PlainText、无障碍名称描述与可注入 fake `dialog_runner`；迁移设置保存、设置存储备份恢复导入导出诊断、元数据导入、更新检查、全文索引失败、导入预览、阅读器、图片查看 / 图片页、游戏启动、移动计划与媒体打开错误路径，并记录待迁移清单；新增 `tests/test_ui_error_presenter.py` 6 项，不改变数据库 / 设置 / 界面状态 schema、三语键（各 2,397）或版本号。
- 公共 UI 测试驱动（2026-12-29，1.17.3 开发线，**尚未发布**，U2）：新增 test-only `tests/support/page_driver.py::PageDriver`，以语义快照 / 动作 / 文本 / 公开信号 / 公开页面方法驱动和观察页面而不访问内部控件；`UnavailablePage` 与 `ImageBrowserWidget` 的 U1 试点测试迁移到 Driver，新增 `tests/test_page_driver.py` 4 项，私有引用基线不增加；不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。
- 页面 UI 稳定状态契约（2026-12-29，1.17.3 开发线，**尚未发布**，U8）：新增 `ui/features/shell/view_state.py::ViewState` / `CommandSnapshot` / `QueryState` 及 `view_state_from_chrome` / `view_state_for_page` / `legacy_page_view_state` 适配器，状态可 JSON 序列化并对未知字段 / 损坏载荷安全回退，`CommandSnapshot` 复用 `CommandRegistry.resolve` 的命令定义与三语禁用原因；`UnavailablePage`、`ImageBrowserWidget`、`ReaderDialog`（W1 解析试点）新增 `view_state()` 并保留旧 `view_snapshot()` 兼容；`PageDriver.snapshot` 只暴露 `ViewState` / `CommandSnapshot`；`UiState` 按稳定 `surface_id` 保存 / 恢复布局并兼容 `nav.*` / 旧 `collections` 别名，界面状态 schema 仍为 v2；新增 `tests/test_view_state.py` 7 项；不改变数据库 / 设置 / 界面状态 schema、三语键或版本号。

- 工程结构（未发布开发线，2026-12-29，阶段 4B 前四项）：新增纯 Python `ScanController` / `SelectionController` / 页级 ViewModel（B4），通用 `QueryListViewModel` 接入图片、混合、阅读队列、合集与 Catalog 列表（U5），抽取 `ui/rendering` 共享卡片/列表绘制几何与省略（U6），并将图片页试点测试迁至公开卡片/查看器契约，私有引用基线 6,398 → 6,388、`test_image_ui.py` 10 → 0（U11）；未提升版本号、未发布 1.17.3（阶段 5 的 V1 与 D6 全量验证其后已完成，R-08 已关闭）。

## v1.17.2（2026-12-26，已发布，未签名）

### v1.17.2 正式发布（2026-12-26）

- 发布说明、产物哈希、完整验证与限制见 [releases/v1.17.2.md](releases/v1.17.2.md)；当前基线见 [STATUS.md](STATUS.md)。
- 主要内容：漫画阅读与 Webtoon、阅读 / 观看队列、搜索预览、多图对比、便携元数据导出、游戏完成状态与大屏模式、首次启动向导、暂不可用缓冲区、重复页检测、智能合集与三态标签筛选、每分类布局记忆、URL 安全与备份边界加固。
- 发布状态：GitHub Latest `v1.17.2`；安装器 / 便携包未签名；`v1.17.2` 的 tag、Release 与资产不变。

## v1.17.1（2026-12-23，已发布，未签名）

- 可读性、日语用字、短词搜索、完整备份、图片查看器与发布门禁；详见 [releases/v1.17.1.md](releases/v1.17.1.md)。

## v1.17.0（2026-12-21，已发布，未签名）

- 三语界面、全文搜索跳转、阅读器、本地元数据、扫描规则、AVIF / HEIF 与 UI 收口；详见 [releases/v1.17.0.md](releases/v1.17.0.md)。

## 历史版本摘要

- **v1.15.x（2026-12-16）**：在线元数据来源开关与 Provider 状态；公开仓库审计与历史脱敏重建；`v1.15.2` 全仓精简与健壮性修复；`v1.15.3` 升级 Pillow 13.0.0 修复安全告警。
- **v1.14.x（2026-12-16）**：猫娘 Logo；批量元数据、7 天持久缓存、画师 / 声优字段与封面缓存；FTS5 搜索与高级筛选、保存的筛选方案；标签树 / 别名 / 合并、0–5 星评分；`v1.14.1` 空态换行修复。
- **v1.13.0（2026-12-16）**：全量去 QSS，QPainter 自绘；多来源在线元数据（Steam / Bangumi / VNDB / TMDB）。
- **v1.12.0（2026-12-16）**：QSS → QPainter 自绘控件。
- **v1.11.0（2026-12-16）**：工业机能风 UI 重构。
- **v1.10.0 / v1.9.0（2026-12-15）**：目录监视、后台缩略图预取、大库基准、自检优化。
- **v1.8.0 / v1.7.0 / v1.6.0 / v1.5.0（2026-12-15）**：设置页版本概要与指南、封面缩略图缓存、备份 / 导出 / 恢复、播放位置记忆。
- **v1.4.x / v1.3.x（2026-12-15）**：任务中心与控制器拆分；元数据缓存、网络设置与失败重试；Steam 风格设置页、浅色 / 深色主题与版本徽标。
- **v1.2.x（2026-12-15）**：DLsite 元数据从自动抓取改为手动触发，最终切换公开只读 API + 可配置代理。
- **v1.1.0（2026-12-15）**：PotPlayer 风格播放器、安装器默认非系统盘、整理记录与安装器写探针。
- **v1.0.0（2026-12-15）**：阶段 1–10 完成——馆藏扫描、内嵌播放、游戏计时、元数据、标签、书签、整理移动、书签 / 备份、打包与自检。

旧版本的逐项记录、完整测试数字和当时证据路径不再复制到本页；需要时查 [history/CHANGELOG_ARCHIVE.md](history/CHANGELOG_ARCHIVE.md)、[ROADMAP_HISTORY.md](history/ROADMAP_HISTORY.md) 或 git 历史。

- 功能切片与交互修复（2026-12-29，1.17.3 开发线，**尚未发布**：U9）：新增 `ui/features/__init__.py` 字面量 `FEATURE_SLICES` 清单声明各功能切片及公开入口模块，`scripts/check_architecture.py::feature_slice_violations` 校验切片清单一致、入口文件存在、包文档字符串及禁止切片导入 `main_window*` 私有实现；`docs/architecture/EXTENDING.md` §10 写入切片约定与 fake feature 示例（`tests/test_feature_slices.py` 3 项）。F-07：图片页与混合合集管理器的集合条目选择器仅在 `Accepted` 时读取 `selected_item_ids`，取消不再误写入；F-14：`SettingsDialog.metadataImported(result)` 在元数据导入成功后通知宿住，`MainWindow.apply_metadata_import_result()` 仅在 `changed_item_ids` 非空时刷新列表、当前详情与统计，无变更不触发刷新。新增 `tests/test_picker_metadata_refresh.py` 4 项；不改变数据库 / 设置 / 界面状态 schema、三语键（各 2,397）或源码版本。

- 全屏运行态视觉与解析进程隔离（2026-12-29，1.17.3 开发线，**尚未发布**，F-16 / W1）：F-16 全屏游戏卡片运行中徽标改用 `selected_bg` / `title_selected` 语义 token，非运行状态使用 `offline_bg` / `offline_text`，保持状态文本、几何、点击、焦点与无障碍名称不变（`test_game_fullscreen.py` 新增浅 / 深主题像素断言）。W1 新增 `media_worker.py` / `media_worker_client.py` / `media_parse.py`：版本化长度前缀帧协议、允许操作白名单与参数 / 输出上限、清理环境变量（不含代理与凭据）、开发 / 冻结 `--media-worker` 入口、超时 / 崩溃检测 / kill 与自动重启；阅读器 EPUB / DOCX / CBZ / TXT 改为 worker 异步加载并丢弃关闭 / 切换后的迟到结果，PDF 视图改为 worker 离屏 QtPdf 探测 / 页面渲染；协议新增 `decode_image` / `image_dhash` / `scan_pages` / `pdf_probe` / `pdf_render_page` / `normalize_cover` / `bookmark_icon` / `read_lrc` 与本地 NFO / ComicInfo / LRC kind；图片查看 / 对比、封面归一化、书签图标、相似图片、重复页与本地元数据 / LRC 均经 worker（保留主进程的仅网络提供方响应、自检合成资源、派生缓存与应用自有归档，理由见 `SECURITY.md`）；`packaging/media_library.spec` 包含 worker 隐藏导入。worker 入参路径经 `regular_file_stat` 拒绝 symlink / junction / 未知 reparse，本地元数据候选提交前同样校验；缩略图单飞与坏源回归改为拦截 `render_thumbnail_isolated`。新增 `tests/test_media_worker.py` 10 项与阅读器异步加载 / 迟到结果丢弃 / PDF worker 渲染回归；进程边界用于崩溃 / 卡死 / 资源隔离，不是 OS 权限沙箱。
