# 模块依赖与分层解耦

> 面向维护者。本文记录源码包的分层主线、允许的依赖方向、2027-01-01 分层解耦的落地结果与剩余债务。模块与测试文件数量见 [STATUS.md](../STATUS.md) 的自动生成 `repo-metrics` 块；系统全貌见 [ARCHITECTURE.md](ARCHITECTURE.md)，文件定位见 [PROJECT_MAP.md](../reference/PROJECT_MAP.md)，本次决策见 [DECISIONS.md](DECISIONS.md) §33。

## 1. 分层主线

```text
┌─ 入口适配 ─────────────────────────────────────────────────────┐
│ __main__.py · gui.py（桌面 / worker / self-check 参数分发）      │
│ packaging/entry.py · pyproject console script                   │
│ media_worker.py（独立 worker 进程）· scripts/*（开发 / 审计工具） │
└───────────────────────────────┬────────────────────────────────┘
                                │ 只有 gui.py 可导入 ui/；app.py 不导入 ui
┌─ 组合根 ──────────────────────▼────────────────────────────────┐
│ app.py：bootstrap() / AppContext / 五段有序 wiring              │
└───────────────────────────────┬────────────────────────────────┘
                                │
┌─ 表示层 ui/ ──────────────────▼────────────────────────────────┐
│ MainWindow mixins · 对话框 · 功能切片 · 设计系统 / 主题          │
└───────────────────────────────┬────────────────────────────────┘
                                │ 调用服务与共享模型；AppContext 仅作类型引用
┌─ 应用服务层 ──────────────────▼────────────────────────────────┐
│ library · metadata · mixed · images · storage · playback · reader│
│ search_index / text_index · backup / moving / maintenance ...    │
└───────────────────────────────┬────────────────────────────────┘
                                │ 共享模型、错误合同与基础设施
┌─ 共享模型 / 基础设施 ─────────▼────────────────────────────────┐
│ reader_models · errors · categories · worker_* · text_* · ...    │
│ database · schema_migrations · paths · settings · filesystem ... │
└────────────────────────────────────────────────────────────────┘
```

这是按依赖方向划分的**主线**，不是要求所有文件都必须迁入独立子包的严格六边形架构：库内仍有 `library/`、`metadata/`、`mixed/` 等子包，部分服务直接协作（例如 `backup` 调用 `portable_metadata` 与 `search_index`）。硬性规则由自动守卫约束，见下一节；其余边界按本文与 [ARCHITECTURE.md](ARCHITECTURE.md) 维护。

## 2. 自动守卫的依赖规则

`scripts/check_architecture.py --check`（CI 与本地都执行）除原有 UI SQL / I/O、布局、mixin、私有引用与契约检查外，新增 `dependency_layer_violations`：

1. **导入时无环**：模块顶层运行时导入（含 `if` / `try` 等模块级语句，不含 `TYPE_CHECKING` 分支与函数内延迟导入）必须构成 DAG；出现任何 SCC 即失败。
2. **UI 边界**：只有 `ui/**` 与 `gui.py` 可以导入 `media_library.ui`，且不论导入位于模块顶层、函数内还是 `TYPE_CHECKING`；只有 `__main__.py` 可以导入 `gui`。`app.py` 及所有服务保持无 Qt Widgets / UI 导入。
3. **叶子合同**（仅允许列出的包内依赖，其余必须是标准库）：

   | 模块 | 允许的内部依赖 | 职责 |
   |---|---|---|
   | `errors.py` | 无 | `AppError` / `ErrorInfo` / 适配与脱敏；旧领域异常类的唯一定义处 |
   | `pdf_issue.py` | 无 | PDF 加密标记检测与文件级 issue 原语 |
   | `search_sql.py` | 无 | SQLite CJK bigram 标量函数与连接注册 |
   | `worker_results.py` | `reader_models` | worker 结果解码（`deserialize_book`） |
   | `database.py` | `schema_migrations`、`search_sql` | SQLite 连接、迁移门面与 SQL 函数注册 |

4. **worker 边界**：`media_worker_client` 不得导入 worker 进程入口 `media_worker` 或漫画实现 `reader_comic`；`worker_pdf` 不得导入 `duplicate_pages`。

完整图（包含 `TYPE_CHECKING` 与函数内延迟导入）不由守卫强行要求无环，当前剩余环见 §4，作为后续 UI 内部整理债务保留。

## 3. 2027-01-01 分层解耦结果

| 问题 | 原反流 / 环 | 处理 | 兼容性 |
|---|---|---|---|
| 错误合同反向依赖领域 | `errors._classify_legacy_error` 函数内导入 `backup`、`import_models`、`library.models`、`maintenance_common`、`moving`、`operation_journal`、`reader_models`、`update_check` | 将 `LibraryError`、`ImportPreviewError`、`ImportPreviewCancelled`、`BackupError`、`MoveError`、`MaintenanceError`、`OperationJournalError`、`ReaderError`、`UpdateCheckError` 定义集中到 `errors.py`；各领域模块继续重导出原名称 | 旧导入路径、类名、`isinstance` 与 `.to_app_error()` 方法保持 |
| 数据库反向依赖搜索 | `database.connect()` 延迟导入 `search_index.register_sql_functions`，`search_index` 又导入 `database` | 新增 `search_sql.py` 叶子承载 CJK bigram 函数；`database` 直接引用；`search_index` / `text_index` 改用叶子，`search_index` 保留旧名称重导出 | `search_index.bigram_tokens` / `register_sql_functions` 仍可用 |
| 组合根与桌面入口混合 | `app.py` 顶层导入 `ui.main_window` / `ui.theme` 与 Qt Widgets，并承载 `main()` | 新增 `gui.py`：唯一 Qt 桌面入口及 `--media-worker` / `--self-check` 分发；`app.py` 只保留无 UI 的 bootstrap / wiring / `release_instance_lock()`；`__main__.py`、`packaging/entry.py`、`pyproject.toml` 与测试改指 `gui.main` | 包控制台脚本、冻结入口与 `--media-worker` 行为不变 |
| 核心包夹带开发 UI | `playback/lab.py` 位于核心包并顶层导入品牌、主题、控件与格式化 UI | 迁至 `scripts/playback_lab.py`（开发手工验证工具）；`tests/test_playback_helpers.py` 改从 `ui.formatting` 导入 `format_clock` | `python scripts/playback_lab.py` 运行方式，`lab.*` 文案不变；核心 `playback/` 不再依赖 UI |
| 主进程客户端导入 worker 入口 | `media_worker_client` 顶层导入 `media_worker.deserialize_book` | 新增 `worker_results.py` 承载纯解码；客户端与 `media_worker` 均从叶子导入，`media_worker` 保留兼容重导出 | 旧测试与调用方从 `media_worker` 导入 `deserialize_book` 仍可用 |
| 主进程客户端导入漫画实现 | `media_worker_client` / `media_parse` 从 `reader_comic` 导入限额与探测 DTO，形成经文件/馆藏服务返回的环 | 将 `ComicArchiveLimits`、`ComicProbeResult` 及其常量移入共享 `reader_models`；`reader_comic`、`reader.py` 保留重导出；调用方改从 `reader_models` 导入 | `reader_comic.ComicArchiveLimits` 等旧路径与测试探针保持 |
| PDF worker 反向依赖重复页服务 | `worker_pdf._pdf_issue` 延迟导入 `duplicate_pages` | 新增 `pdf_issue.py` 叶子承载 issue 常量、`_FileIssue` 与加密标记检测；`duplicate_pages` 重导出旧名称 | 旧常量 / 私有 helper 引用仍可用 |
| 备份与便携导出互相引用 | `backup → portable_metadata`，`portable_metadata` 又延迟导入 `backup.BackupError` | `portable_metadata` 改从 `errors` 导入 `BackupError` | 异常类身份不变 |

**未改动**：数据库 schema、设置 schema、界面状态 schema、locale 键、源码版本号、CI 必需 job 与发布资产。所有 `.py` 变更仅为结构 / 导入调整与测试同步。

## 4. 解耦后的依赖快照

以下为 2027-01-01 审计时的结构性指标，可由 AST 复核；模块数量不在此处复制，统一见 [STATUS.md](../STATUS.md)。

| 指标 | 解耦前 | 解耦后 |
|---|---|---|
| 导入时运行时 SCC | 0 | **0**（现由守卫强制） |
| 完整图（含 `TYPE_CHECKING` + 延迟导入）SCC | 5 个：96、26、4、3、2 模块；其中 3 个含非 UI 模块（96 混合、26 核心、2 `database`/`search_index`） | **5 个，全部位于 `ui/` 内**（7、4、3、2、2 模块）；**非 UI SCC：0** |
| 非 UI 模块直接导入 UI 的导入边 | 7 条：`app.py` 2 条、`playback/lab.py` 5 条 | **2 条，均来自 `gui.py`**（对 `ui.main_window`、`ui.theme`） |
| `errors` 对领域模块的反向导入 | 8 个领域模块（函数内延迟导入） | **0** |

完整图剩余的 5 个 UI 内部 SCC（都属于延迟导入或仅类型引用，不形成模块顶层运行时环）：

| 规模 | 成员 | 形成方式 / 后续方向 |
|---:|---|---|
| 7 | `ui.collections_workspace`、`ui.features.images.image_page`、`ui.features.mixed`、`ui.features.mixed.mixed_page`、`ui.features.shell`、`ui.features.shell.surfaces`、`ui.unavailable_page` | 表面注册表惰性导入页面、页面回引 shell / 工作区；后续可经页面工厂协议或将共享状态移到独立 view-model 解除 |
| 4 | `ui.endfield`、`ui.endfield_style`、`ui.paint_kit`、`ui.theme` | 设计系统 token / 调色板互引与主题广播；后续拆出只读 token 模块并保持旧 API 重导出 |
| 3 | `ui.reader_comic_options`、`ui.reader_comic_view`、`ui.reader_comic_webtoon_view` | 漫画选项菜单与两个视图互引；后续抽选项模型契约 |
| 2 | `ui.features.storage.cleanup_list_dialog`、`ui.features.storage.decision_flow` | 决策流延迟打开清理清单；后续抽公共决策基类 / 信号契约 |
| 2 | `ui.main_window`、`ui.settings_dialog` | `settings_dialog` 仅在 `TYPE_CHECKING` 下引用 `MainWindow`；后续可用父窗口 Protocol 或 `QWidget` 替代 |

另有：`ui/` 中 **33 个模块** 仅在 `TYPE_CHECKING` 下 `from ..app import AppContext`，运行时无 UI→`app` 的反向边。这些类型引用是有意保留的窄耦合，未来若要让表示层完全脱离组合根，可将 `AppContext` 类型收敛到独立契约模块；在此之前不得把这类引用改成运行时导入。

## 5. 验证方式

```powershell
$py = '.\.local\v1.17.2\release-env\Scripts\python.exe'
$py scripts\check_architecture.py --check
$py -m pytest tests\test_architecture_guard.py tests\test_error_contract.py tests\test_short_search_index.py tests\test_media_worker.py tests\test_comic_input_budget.py tests\test_duplicate_pages.py tests\test_bootstrap.py tests\test_playback_helpers.py -q -W error -p no:cacheprovider
```

依赖规则的负例与叶子 / UI 边界回归在 `tests/test_architecture_guard.py::test_architecture_guard_enforces_import_acyclicity_and_core_ui_boundary`；本轮解耦的完整验证结果与本地提交见 [CHANGELOG.md](../CHANGELOG.md) 与 `<local-evidence>/v1.17.3/` 交接记录。
