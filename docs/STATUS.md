# 当前状态与发布快照

> 这是项目当前状态的快速入口。版本号仍以 `src/media_library/__init__.py` 为准，发布细节见对应 `releases/` 文档；本页在每次正式发布、重要维护合并或安全状态变化时更新。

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

- 数据库 schema **v26**；设置 schema **v13**；界面状态 schema **v2**；三语 locale 各 **2,397 keys**。
- 以下文件 / 测试计数由 `scripts/repo_metrics.py --write` 生成，请勿手工修改：
<!-- repo-metrics:start -->
- 源码 Python 文件：**301**（其中 `ui/`：**169**）
- `tests/test_*.py` 测试文件：**208**
<!-- repo-metrics:end -->
- Ruff check / format、mypy 通过（2026-12-29）。
- 运行时依赖：**Python 3.14+**（`requires-python = ">=3.14"`；当前 CI 只验证 3.14）；冻结发布构建使用官方 Python 3.14.11、PySide6 6.12.1、libmpv 1.0.8（固定 `libmpv-2.dll` 哈希 `c15bf9e44d671ecdb6dff648e84e0611a5fe10f7251567ddf9995bf8d0c75af5`）。
- 1.17.2 本地干净环境全量 pytest：**1706 passed / 4 skipped**（`-W error`，661.42s）；总体分支覆盖率 **86.61%**，13 个关键服务回退均在 1.0 个百分点阈值内。
- 未发布维护批次本地干净环境全量 pytest：**1709 passed / 4 skipped**（`-W error`，628.61s）；总体分支覆盖率 **86.59%**，13 个关键服务回退均未超过 1.0 个百分点阈值（`.local/v1.17.2/maint_coverage.log`）。
- 仓库卫生批次本地干净环境全量 pytest：**1710 passed / 4 skipped**（`-W error`，558.75s）；总体分支覆盖率 **86.61%**（46,610 / 52,166 statements、9,889 / 13,068 branches），13 个关键服务回退均未超过 1.0 个百分点阈值（`.local/v1.17.2/hygiene_coverage.log`）。
- Python 3.14-only 批次本地干净环境全量 pytest：**1710 passed / 4 skipped**（`-W error`，593.42s；日志 `.local/v1.17.2/py314_only_pytest.log`）；Ruff check / format 469 files、mypy 268 source files 通过。
- 1.17.2 的 GitHub Actions：发布提交 `a4ff250` 的 tag 触发 CI run `51930491116`（attempt 2）四个 job 全绿；发布后文档提交 `ee08e04` 的 CI run `51934953468` 同样全绿。
- 1.17.2 的 `SHA256SUMS.txt`、GitHub Release 资产 digest、冻结自检与隔离安装 / 升级 / 卸载验证均已回查一致。

## 已发布的 1.17.2 重点

- 漫画阅读模式与按条目 / 系列记忆；有序阅读 / 观看队列；搜索预览；多图对比；便携元数据导出；游戏完成状态与大屏模式；首次启动向导；暂不可用缓冲区；重复页检测。
- 智能合集、标签三态筛选与拖拽打标、每分类布局记忆。
- 网络请求 URL 安全加固与代理兼容、备份 / 归档读取上限、搜索索引回滚修复。
- 完整功能与限制见 [releases/v1.17.2.md](releases/v1.17.2.md) 和 [CHANGELOG.md](CHANGELOG.md)。

## 未发布的维护改动

以下改动尚未提升版本号，当前 `main` 开发线和下一版发布以 [CHANGELOG.md](CHANGELOG.md) 顶部「未发布」为准：

- 修复窗口删除后的延迟选择同步（避免测试清理阶段偶发 Qt 生命周期异常）。
- 完整备份恢复增加 **50,000 条目 / 2 GiB 总解压大小**上限。
- 审阅修复（2026-12-27）：发布预检按 CI job 名称校验两个必需 job；Windows 目录联接不再被媒体发现 / 全文索引 / 混合合集 / inbox 建议跟随，移动复制拒绝含 junction 的文件夹；完整备份创建前对齐恢复端条目与大小上限。
- 正式化冻结字节发布工具 `scripts/publish_frozen_release.ps1`；原 `release.ps1 -Publish` 拒绝含固定哈希的发布说明，防止重建导致哈希不一致。
- CI 覆盖率测试步骤拆分、依赖审计 workflow、Dependabot 配置、独立官方 Python 发布环境引导脚本。
- 新增本页作为当前状态入口，并收敛文档索引。
- 仓库卫生（2026-12-27）：清除 `.local` 下可再生缓存与一次性脚本；新增 `scripts/check_repo_hygiene.py` 并在 CI 执行；`.gitattributes` 统一 LF、`.gitignore` 补齐 coverage / 日志 / 临时文件模式；不删除保留的历史阶段证据与旧版清单。
- 支持范围（2026-12-27）：仅保留 Python 3.14；CI 单版本 test job，必需检查收敛为 3.14 测试与 `package-windows` 两项。
- 安全文档与回归集（2026-12-28）：新增 [architecture/SECURITY_MODEL.md](architecture/SECURITY_MODEL.md) 记录信任边界、威胁矩阵、备份范围与已接受残余风险；`SECURITY.md` 补齐支持版本、报告流程、凭据、供应链、备份范围、已知限制与可重复安全回归命令；`tests/test_security_regression.py` / `test_network_policy.py` / `test_supply_chain.py` 加入跨模块守卫，完整备份 manifest 拒绝 Windows 保留设备名 / 尾点空格并跳过链接式封面条目。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 3 架构（2026-12-28）：新增 `categories.py` 不可变分类能力单一注册表，五个文件夹分类的顺序、默认文件夹名、标签 / 封面键、扩展名、动作、导航分组与根目录 / 移动能力从一处派生；`all` / `bookmarks` / `mixed` / `inbox` 保持导航表面，旧常量 / 导入路径兼容，数据库 schema 仍为 v26；新增 `tests/test_category_registry.py` 9 项契约守卫，并补齐维护对话框 `maintenanceAttentionSummary` 的既有排版角色缺口以恢复基线 typography 守卫。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 3 服务契约（2026-12-28，E3）：`app.py::bootstrap()` 拆为 `_wire_core` / `_wire_library` / `_wire_playback_reading` / `_wire_metadata` / `_wire_maintenance` 五段有序 wiring，`AppContext` 40 个字段、默认值、启动计时 key 与初始化失败日志行为保持不变；新增 `ui/service_contracts.py` 仅类型窄 `Protocol`，`CatalogController` / `SettingsController` 改用组合上下文协议，`SimpleNamespace` 测试替身无需继承；新增 `tests/test_service_contracts.py` 6 项契约守卫（含 mypy 生产服务一致性探针），数据库 schema 仍为 v26。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 3 错误合同（2026-12-28，B5）：新增 `errors.py`（`AppError` / `ErrorInfo` / `to_app_error` / `format_error_for_user` / `sanitize_error_detail`）与 `boundary_contracts.py`（冻结 `OpenRequest` / `SelectionRequest` / `ScanOutcome` / `IndexOutcome` / `WorkerResult`）；`BackupError`、`MoveError`、`MaintenanceError`、`ReaderError`、`ImportPreviewError`、`UpdateCheckError` 与常见 `OSError` 统一适配，旧异常类型与字符串保持兼容；`JobEvent.error_info` + `TaskScope.failed_info` 传递脱敏结构化错误并保留旧 `failed` 信号；设置存储、读取器、导入预览、更新检查、移动 / 撤销与全文搜索失败路径不再直接展示原始 `str(exc)`；三语新增 18 个 `error.app.*` key 至 2,397，数据库 schema 仍为 v26。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 3 扩展指南（2026-12-28，E4）：新增 `docs/architecture/EXTENDING.md` 源码级扩展指南，覆盖新增文件夹分类 / 扩展名 / 动作、页面 / Surface（明确 E2 尚未实现）、命令 / 菜单项、主题 token / ThemeSpec（明确 U3 等尚未实现）、设置字段 / 数据库迁移 / 完整备份字段、测试 / 契约守卫 / 三语 / 无障碍，以及必改 / 可改 / 禁止文件、完成命令与反例；索引同步到根双语 README、`docs/README.md`、`PROJECT_MAP.md` 与 `CONTRIBUTING.md`；新增 `tests/test_extension_guide.py` 4 项守卫文档链接、当前 schema / locale / 备份事实与注册分类能力（E1 分类隔离假扩展不污染生产）；无运行时变化，数据库 schema 仍为 v26。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 3 测试世界与架构守卫（2026-12-28，B7）：新增 `tests/support/`（`TestWorld` / `AppContextBuilder` 真实服务临时世界、`FakeExtensionFactory` / 假 Surface / 假主题 / 假错误 / 假服务工厂，仅测试支持不注册生产）；新增 `tests/test_world_invariants.py` 覆盖备份 v1/v2 生成—恢复—校验闭环、失败回滚与清单外文件不动、路径 / junction / 归档成员不越界、元数据导入边界与回滚、搜索索引无重复 / 陈旧引用；新增 `scripts/check_architecture.py` + `scripts/architecture_baseline.json` 与 `tests/test_architecture_guard.py`，守卫 UI 直接 SQL / 阻塞 I/O、功能切片与平铺 UI 模块、新增 mixin、私有控件测试引用基线、`MainWindowMixinBase` 的 `Any` 声明基线及公共异常 / DTO 约束，CI 接入 `--check`；`EXTENDING.md` 同步 B7 已实现状态与守卫命令；不改数据库 schema（仍 v26）、设置 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 表面契约（2026-12-28，E2）：新增 `ui/features/shell/surfaces.py` 与包入口，提供不可变 `SurfaceSpec` / `SurfaceRegistry` / 可选 `SurfacePageContract` 与由分类注册表派生的 `DEFAULT_SURFACE_REGISTRY`；主窗口导航按钮、`nav.<key>` 命令 / 快捷键、按 key 惰性创建页面及刷新 / 重译 / 主题 / 关闭清理均从注册表派生，保留旧导航常量、`NAV_GROUPS` / `build_nav_groups()` 与私有页面属性兼容层，`CommandRegistry` 仍为命令元数据唯一来源；新增 `tests/test_surface_contract.py` 5 项守卫契约、三语标题与假 Surface 生命周期；不改数据库 schema（仍 v26）、设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A Chrome 模型与 AppShell（2026-12-28，U1）：新增 `ui/features/shell/chrome_model.py`（不可变、无 Qt / 回调的 `ChromeAction` / `ChromeModel`）与 `app_shell.py`（`AppShell.render_model()` 渲染页头 / 动作、翻译解析、`actionTriggered` / `commandRequested` 转发与语言重译）；`UnavailablePage` 与 `ImageBrowserWidget` 试点迁移，保留旧信号 / 属性 / 私有页面属性兼容层与注入 `chrome_shell_factory` 能力；新增 `tests/test_shell_chrome.py` 5 项覆盖模型校验、外壳渲染 / 转发、试点页面与注入布局；不改数据库 schema（仍 v26）、设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 统一对话框生命周期（2026-12-28，U4）：`CenteredDialog` 提供 `register_cleanup` / `register_timer` / `register_task` / `cleanup_names` / `cleanup_done`，在 `accept` / `reject` / `done` / `closeEvent` / `finished` / `destroyed` 路径做一次性逆序清理，异常写日志不阻断其余回调；设置、搜索、图片查看 / 对比、阅读器、播放器、元数据、更新检查、导入预览、维护、游戏全屏、重复页、决策流程、指南与元数据体检等持资源对话框迁移到统一生命周期并移除分散清理；新增 `tests/test_dialog_lifecycle.py` 5 项；不改数据库 schema（仍 v26）、设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 后台资源清理（2026-12-28，F-02/F-08/F-09）：全文搜索改为应用级 `_BodySearchRuntime`（`QRunnable` + 结果桥，关闭只取消不阻塞，SQLite / 短索引 / 结果循环取消点）；图片查看 / 对比 / 漫画解码迁到 `ui/features/common/decode_runtime.py` 应用级具名池（关闭取消并丢弃结果，不析构运行中的池）；设置存储页磁盘扫描在 Esc / X / accept 路径通过 `CenteredDialog` 清理幂等取消并释放 `heavy_disk` 槽位；新增 `tests/test_ui_lifecycle_cleanup.py` 7 项；不改数据库 schema（仍 v26）、设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 语义主题与组件目录（2026-12-29，U3）：新增 `ui/features/theme/spec.py` 与包入口，提供不可变 `ThemeSpec`（语义颜色角色 + `ThemeLayout` / `ThemeMotion` 引用）和 `DEFAULT_THEME_REGISTRY`（仅 `default` / `dark`，隔离 `with_spec()`）；旧 `END_LIGHT` / `END_DARK` / `endfield_tokens` / `token_color` / `card_palette` / `THEMES` / `set_active_theme` / `widget_theme` API 保持兼容并统一经注册表解析，`TYPE_SCALE` / `SPACE_SCALE` 与 `motion.py` 时长由 ThemeSpec 派生，移除 `CommandRail` 硬编码斜线色；新增开发用 `scripts/ui_component_catalog.py`（3 语言 × 2 主题 × 100/125/150% 共 18 张截图 + `manifest.json`，布局审计 0 finding）与 `tests/test_theme_system.py` 6 项守卫；不改数据库 / 设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 扩展设计 Token（2026-12-29，U10）：`ui/features/theme/spec.py` 新增不可变 `LayoutSpec`（窗口 / 侧栏 / 页头 / 详情宽度、卡片与网格尺寸、切角、边框 / 选中 / 焦点 / 强调条 / 命中区、零圆角零阴影、对话框节奏、密度 `compact` 与控件 / 行高）与 `BreakpointSpec`（游戏网格 540 / 900、窄窗口 1120），`ThemeMotion` 扩展缓动控制点 / 淡入起点 / 退出下限；`paint_kit` / `main_window_chrome` / `library_grid_view` / `game_fullscreen_cards`（含 `responsive_columns`）/ `main_window` / `endfield_chrome` / `endfield_buttons` / `endfield_style` / `motion` 改读集中 token，组件目录 `manifest.json` 增加 `layout_tokens` 快照且 18 组仍 0 finding；新增 `tests/test_design_tokens.py` 5 项与评审规则（禁止新增裸布局魔数）；不改数据库 / 设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A ThemeManager 与统一重绘通知（2026-12-29，U12）：新增 `ui/features/theme/manager.py::ThemeManager` 与 `theme.py::theme_manager` 单一切换入口，切换时清空主题派生缓存、发出 `theme_changed` 信号并以弱引用通知注册组件，已销毁 QObject 与监听异常隔离；MainWindow / SettingsDialog / AppShell / 组件目录接入生命周期注销，`set_active_theme` / `active_theme` / `token_color` / `card_palette` 旧 API 兼容；新增 `tests/test_theme_manager.py` 6 项，组件目录 18 组仍 0 finding；不改数据库 / 设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 统一错误与状态反馈（2026-12-29，U7）：新增 `ui/features/common/error_presenter.py::ErrorPresenter`（三语消息 + 脱敏 detail、对话框 / 内联条 / 状态反馈、重试 / 取消回调、PlainText 与无障碍名称描述、可注入 fake `dialog_runner`），迁移设置保存、设置存储备份恢复导入导出诊断、元数据导入、更新检查、全文索引失败、导入预览、阅读器、图片查看 / 图片页、游戏启动、移动计划与媒体打开错误路径，保留重试并记录待迁移清单；新增 `tests/test_ui_error_presenter.py` 6 项与定向回归 176 passed；不改数据库 / 设置 / 界面状态 schema、locale 键（各 2,397）或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 公共 UI 测试驱动（2026-12-29，U2）：新增 test-only `tests/support/page_driver.py::PageDriver`（语义快照 / 动作 / 文本 / 公开信号 / 公开导航 / 生命周期，未知动作与缺失能力抛 `PageDriverError`），`test_shell_chrome.py` 的 `UnavailablePage` 与 `ImageBrowserWidget` 试点测试迁移到 Driver 且保持等价语义，新增 `tests/test_page_driver.py` 4 项，私有引用基线保持 6,398 不增加；不改数据库 / 设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4A 页面 UI 稳定状态契约（2026-12-29，U8）：新增 `ui/features/shell/view_state.py` 的冻结、可序列化 `ViewState` / `CommandSnapshot` / `QueryState` 与 `view_state_from_chrome` / `view_state_for_page` / `legacy_page_view_state` 适配器；`CommandSnapshot` 经 `CommandRegistry.resolve` 复用命令定义，未知字段与损坏 JSON 安全回退；`UnavailablePage`、`ImageBrowserWidget`、`ReaderDialog`（W1 解析试点）新增 `view_state()` 并保留旧 `view_snapshot()` 兼容；`PageDriver.snapshot` 只暴露 `ViewState` / `CommandSnapshot`；`UiState` 按稳定 `surface_id` 保存 / 恢复布局并兼容 `nav.*` / 旧 `collections` 别名，界面状态 schema 仍为 v2；新增 `tests/test_view_state.py` 7 项，定向联合 154 passed；不改数据库 / 设置 / 界面状态 schema、locale 键或版本号。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。
- 阶段 4B 控制器 / 列表 / 渲染与 W1 收口（2026-12-29）：B4/U5/U6/U11 已完成（纯 Python 控制器与 ViewModel、`QueryListViewModel`、`ui/rendering` 绘制层、图片页测试去私有依赖，私有引用基线 6,388）；W1 补完：阅读器改为 worker 异步加载并丢弃关闭 / 切换后的迟到结果，PDF 视图改为 worker 离屏 QtPdf 探测 / 页面渲染，图片查看 / 对比、封面、书签图标、相似图片、重复页、NFO / ComicInfo / LRC 等剩余用户媒体解析入口全部迁入 worker（协议新增 `decode_image` / `image_dhash` / `scan_pages` / `pdf_probe` / `pdf_render_page` / `normalize_cover` / `bookmark_icon` / `read_lrc` 与本地文档 kind）；定向 667 + 52 passed、Ruff 563 files、mypy 298 source、架构 / release 1.17.2 / repo_metrics 298-169-201 / hygiene / version 18 通过；性能基线与冻结构建 / worker `--self-check` 验证见 `.local/v1.17.3/evidence/media-process-isolation/`。以上仍属 1.17.3 未发布开发线，正式发布仍为 v1.17.2。

## 仍需关注（不阻塞 1.17.2 使用）

- **Pillow Dependabot #44（中危）**：`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`，Pillow 13.0.0 的 `ImageMath` 可触发硬件异常；当前代码不使用 `ImageMath`，PyPI 暂无修复版。安全审计 workflow 在修复前显式忽略该条并加了注释，上游修复后升级 Pillow 并移除忽略。
- DNS 重绑定不是完全防御范围；实际使用代理时目标解析由代理完成。
- 第二台干净 Windows 机器验证按维护者决定暂缓。
- 不要使用含固定哈希正文的 `release.ps1 -Publish` 发布；使用冻结发布脚本并检查 `docs/releases/` 与 `SHA256SUMS.txt` 一致。
