# UI 与后台任务边界（B3）

> 面向维护者。描述 UI 对象如何提交长耗时操作、接收结果，以及对话框关闭时如何清理/移交任务所有权。

## 1. 运行接口

- `tasks/jobs.py`：`JobManager` / `JobSpec` / `JobContext` / `JobEvent` 是底层调度器（单飞 key、分组并发上限、取消、进度、128 条 pending 上限）。
- `tasks/boundary.py` 提供 UI 侧轻量契约：
  - `TaskScope(manager, parent)`：绑定一个 `JobManager`，维护本控件提交且尚未结束的 key 集合；把 `finished/failed/cancelled/progress` 转成 Qt 信号 `succeeded(key, result)` / `failed(key, error)` / `failed_info(key, ErrorInfo)` / `cancelled(key, reason)` / `progress(key, done, total, message)`（在主线程投递）。B5 起 `JobEvent` 同时携带 `error_info`（`ErrorInfo`）与兼容的脱敏 `error` 字符串；`failed_info` 与旧 `failed` 同时发射，旧监听方无需修改。
  - `submit(JobSpec)`：同一 key 单飞；scope 已关闭或重复提交返回 `False`。
  - `cancel(key=None)`：取消单个或全部已跟踪任务。
  - `close(cancel=True)`：默认取消已跟踪任务、断开 `manager.event` 连接并清空 key；关闭后迟到的工作线程事件不会再回调已关闭控件。`release()` 等同于 `close(cancel=False)`，把长生命周期任务留在共享 `JobManager` 中继续执行。
  - `require_background_thread(operation)` / `is_ui_thread()` / `UiThreadExecutionError`：长耗时 runner 入口强制断言不在 GUI 线程执行；`long_operation(key)` 查询 `LONG_OPERATIONS` 清单，未知 key 抛 `ValueError`。
- UI 层不直接创建裸线程；迁移后的入口只在 worker 中捕获服务/路径等普通对象，不引用对话框控件。结果处理、确认框和状态文案回调均在 UI 线程执行。

## 2. 对话框生命周期约定

- 对话框自持 `JobManager` + `TaskScope`（parent 为对话框），关闭/完成时 `scope.close(cancel=True)`：取消令牌、摘除事件订阅，不阻塞 UI 线程等待线程结束；不销毁运行中的 `QThread`。设置页的存储任务例外：运行期间禁用存储动作按钮与关闭按钮，`reject()` / `closeEvent()` 直接拒绝关闭，直到任务完成并交付成功 / 失败结果；因此恢复、导入等不可中断写入不会在失去结果所有权后继续执行。
- 需要比打开者活得更久的任务调用 `scope.release()`，由长生命周期 manager 继续拥有并最终回收；调用方不再接收结果。
- 其余对话框关闭后已开始的短阻塞式服务调用（例如已进入阻塞网络请求的候选搜索 / 更新检查）无法立即中断时仍在全局线程池中运行到结束，但其 `TaskScope` 已关闭（取消令牌并断开事件订阅），结果不再回调关闭的控件；F-02 全文搜索与 F-08 图片 / 对比 / 漫画解码迁到应用级长生命周期池并支持取消丢弃（见 DECISIONS §21）。当前 `LONG_OPERATIONS` 清单内所有项均为 `migrated`，无遗留 `legacy` 裸线程或自建池入口。全库扫描在逐根 / 逐条检查取消令牌并在取消时回滚当前根；`TaskCenter.begin_maintenance()` 取消并等待所有后台任务，维护期间拒绝新任务。主窗口 `closeEvent()` 检查 `TaskCenter.shutdown()` 的返回值：仍有任务未停止时忽略本次关闭并延迟重试，直到线程池确认结束才销毁页面、保存会话并关闭窗口。
- 恢复成功后先展示重启提示，再自动关闭设置对话框与主窗口，避免旧目录 / 旧设置视图继续写入恢复后的数据库；维护模式在成功期间保持，后续存储任务会被拒绝。自动回滚失败（Journal / 异常 `restore_rollback_failed`）时同样保持维护模式与禁用 watcher，等待人工处理后再重启。

## 3. 长 I/O 清单与迁移状态

机器可读清单为 `media_library.tasks.boundary.LONG_OPERATIONS`；`tests/test_task_boundary.py` 校验关键项存在且有 owner / status。

已迁移（`status == "migrated"`）：

| key | UI 入口 | 后台 runner | 生命周期 |
|---|---|---|---|
| `backup_database` | 设置 → 存储与备份 → 立即备份数据库 | `BackupService.backup_database` | 设置对话框 scope；运行期间阻止关闭，失败 / 取消解除忙态；备份自身取跨进程互斥锁 |
| `backup_full` | 完整备份包… | `BackupService.backup_full` | 同上；运行期间阻止关闭，备份自身取跨进程互斥锁 |
| `restore_database` | 从备份恢复…（确认后） | `BackupService.restore_database` | 确认后先进入应用级维护模式（停止 / 阻止后台写任务），运行期间阻止关闭；失败 / 取消恢复后台任务，成功后保持维护模式、提示并自动关闭主窗口；回滚失败保持维护模式 |
| `restore_full_backup` | 从完整备份包恢复…（确认后） | `BackupService.restore_full_backup` | 同上 |
| `export_metadata` | 导出元数据 JSON | `BackupService.export_metadata` | 设置对话框 scope；运行期间阻止关闭 |
| `export_portable_metadata` | 导出便携元数据包… | `BackupService.export_portable_metadata(archive=True)` | 同上 |
| `import_metadata_preview` | 导入元数据 JSON…（预览） | `BackupService.preview_metadata_import` | 同上；确认框回 UI 线程 |
| `import_metadata` | 导入元数据 JSON…（确认后应用） | `BackupService.import_metadata` | 同上；完成经 `metadataImported` 刷新主窗口 |
| `export_diagnostics` | 导出脱敏诊断包…（收集 + 写入） | `diagnostics.build_diagnostic_bundle` / `write_diagnostic_bundle` | 同上；确认框回 UI 线程 |
| `local_metadata_probe` | 元数据对话框本地按钮计数 / 本地元数据对话框 | `LocalMetadataService.probe` | 各对话框 scope；加载态 -> 结果/错误，关闭取消 |
| `metadata_search_remote` | 元数据对话框在线来源搜索 | `MetadataMatcher.search` / `search_partial` | 对话框 `_search_scope`（`JobSpec` 唯一 generation key）；新搜索或本地搜索取消旧任务，结果经 `succeeded` → `search_finished` 回主线程并校验 generation；关闭取消并断开回调 |
| `metadata_batch` | 批量元数据查询 / 单项重查 | `MetadataMatcher.search_partial`（逐项） | 对话框 `_batch_scope`（固定 key `metadata.batch`）；停止/取消通过 `_cancel_event` + JobSpec token 协作退出，完成/取消经 scope 信号发 `batch_finished`；关闭清理 scope |
| `update_check` | 手动更新检查 / 重新检查 | `UpdateChecker.check` | 对话框 `_scope`（key `update.check`）；异常保留原 `UpdateCheckError` code / unexpected 契约经 scope `succeeded` 分发；关闭 `_detach` 关闭 scope |
| `import_preview_commit` | 导入预览分析、确认导入与写库后预览刷新 | `ImportPreviewWorker` / `ImportCommitWorker`（`preview_import` / `apply_import`） | 对话框 `_task_scope`：分析 `preserve_result_on_cancel=False`，提交 `preserve_result_on_cancel=True`；写库 / 扫描开始后不中断并落盘，写库完成立即 `applied` 解锁关闭，之后关闭只取消只读 refresh（取消回调经 `_CancelBridge` 同时响应 `worker.cancel()` 与 JobSpec token），所有回调先检查 `_closing` / `_alive()` 不触碰已关闭或已销毁控件 |
| `fulltext_body_search` | 全文搜索正文匹配 | `FullTextIndex.body_matches` | F-02 应用级 `_BodySearchRuntime`（具名 `QThreadPool` + 取消令牌 / SQLite progress handler，关闭不 `wait` 阻塞） |
| `image_viewer_decode` / `image_compare_decode` / `reader_comic_decode` | 图片查看 / 多图对比 / 漫画页解码 | 应用级具名解码池 `decode_pool(...)` | F-08 应用级具名 `QThreadPool`；关闭取消令牌并丢弃结果，不析构运行中的池 |

`status == "legacy"` 的条目当前为零；F-09 设置磁盘扫描关闭清理通过 `DiskUsagePanel.shutdown` 完成。

设置存储旧同步方法（`_on_backup_clicked`、`_restore_from_path`、`_import_metadata_from_path` 等）保留为同步测试/API 适配器；真实按钮接 `*_async` 槽，期间禁用存储动作按钮并阻止关闭以避免并发写操作或丢失结果；恢复同步适配器同样先进入维护模式，失败才解除。`LocalMetadataDialog(..., background_probe=False)` 与 `MetadataDialog._local_probe` 完成后结构保持原有字段与候选内容。

## 4. 接入示例

```python
scope = TaskScope(JobManager(self), self)
scope.succeeded.connect(self._on_done)
scope.failed.connect(self._on_failed)


def runner(ctx) -> object:
    require_background_thread("backup_database")
    return service.backup_database()


scope.submit(JobSpec("my.feature.backup", "feature", runner))
# 对话框 finished / closeEvent:
scope.close(cancel=True)
```

异常由 `JobManager` 捕获为 `failed(key, error)` 事件（B5 起同时带 `error_info` 与脱敏 detail，`RuntimeError("disk full")` 等既有字符串保持兼容），UI 应翻译为已有错误文案并通过 `format_error_for_user` / `ErrorInfo` 只注入脱敏 detail（不要把原始路径或凭据直接展示给用户）。新增长耗时 UI 操作时必须先登记到 `LONG_OPERATIONS` 并使用本契约，禁止在按钮槽同步执行或新建裸线程。

## 5. 验证

- `tests/test_task_boundary.py`：UI 线程守卫、清单、单飞/进度/成功/失败/取消、关闭断开回调、释放移交、设置存储按钮后台化结果/错误、关闭被存储任务阻止直到完成并交付结果/本地 probe 后台化与加载态；`tests/test_tasks.py` 覆盖全库扫描协作取消、维护模式停止后台任务与阻止新任务。
- `tests/test_error_contract.py`（B5）：`AppError` / `ErrorInfo` / 脱敏与旧异常适配、`TaskScope.failed_info` 与旧 `failed` 双发、导入预览 / 设置存储失败路径脱敏与三语 `error.app.*` key。
- 功能矩阵：`#4 元数据`、`#6 导入与元数据`、`#12 数据与设置`、`#13 全局交互`（i18n 键集合与布局受影响项）。
