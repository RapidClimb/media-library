# Schema v26 设计（v1.17.3 阶段 1 一次性迁移）

- **迁移**：`item_ignore_state_operation_journal`（`schema_migrations.py`，v25 之后唯一增量迁移）。
- **D1 忽略规则保留数据**：`library_items` 追加 `is_ignored INTEGER NOT NULL DEFAULT 0 CHECK(is_ignored IN (0, 1))` 与索引 `idx_library_items_ignored(is_ignored, root_id)`。忽略只改变条目的可见性、统计 / 搜索 / 合集 / 可用性参与与全文索引结果，不再删除 `library_items` 行；`item_tags`、`item_metadata_fields`、`playback_positions`、`reading_positions`、`collection_items`、`mixed_nodes`、`reading_list_items`、`game_progress` 等关联数据在忽略期间保持原样，取消规则并重新扫描后同 `item_id` 恢复。`is_ignored` 与 `is_missing` 分离：忽略条目不计入暂不可用，取消忽略时若文件已不存在才转为可见的缺失条目。
- **B1 操作日志**：`operations`（`kind`、`idempotency_key` 唯一、`state` 限定 `intent` / `prepared` / `applied` / `done` / `failed` / `needs_attention`、`payload_json`、`last_error`、`retryable`、`created_at` / `updated_at`）与 `operation_resources`（记录每个已应用资源，`(operation_id, resource)` 唯一，随操作级联删除），配 `idx_operations_state(state, updated_at)`、`idx_operations_kind(kind, id)`、`idx_operation_resources_operation(operation_id, id)`。payload 不存密码或媒体内容。
- **升级与回滚**：v25 → v26 为单事务迁移，只加列 / 加表，既有行保留且 `is_ignored` 默认 0；迁移前自动快照由 `BackupService.backup_before_migration()` 照旧生成。回滚到 v25 需恢复迁移前快照（或重建数据库后用旧版代码迁移）；v26 数据库不被旧版客户端接受。
- **验证**：`tests/test_ignore_rules.py`（v25→v26 迁移保留数据、唯一键约束、忽略 / 恢复全量关联数据与搜索 / 全文索引同步、缺失分离）、`tests/test_database.py`、`tests/test_pre_migration_backup.py`、`tests/test_selfcheck.py` 及既有 schema 断言同步到 v26。
