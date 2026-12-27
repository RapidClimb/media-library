# Schema v25 设计（v1.17.2 一次性迁移）

> 2026-12-23　|　状态：已落地（`database.py` migration 25，本地提交 `16cb138`，迁移测试与合成漫画夹具已补齐）　|　上一版：v24（`recoverable_library_roots`）

v1.17.2 的数据库变更合并为**一次**迁移落地，后续 N-03 / N-04 / N-05 / N-12 不再各自增加迁移版本；界面层仍不直接写 SQL。迁移在 `Database.connect()` / `initialize()` 中按既有事务机制执行，启动前已由 `BackupService.backup_before_migration()` 生成并校验 `library-pre-migration-v24-to-v25-*.db` 快照。

## 表与字段

| 表 / 变更 | 用途 | 关键约束 | 使用工作项 |
|---|---|---|---|
| `reader_profiles` | 按条目或系列保存阅读覆盖配置（方向、布局、适应方式、Webtoon、缩放、沉浸等 JSON） | `item_id` 或非空 `series_key` 恰好一个；`item_id` 删除级联；`profile_json` 文本由服务层校验 / 损坏回落默认；`idx_reader_profiles_item`（item 唯一）、`idx_reader_profiles_series`（series 唯一，`COLLATE NOCASE`） | N-03 |
| `reading_lists` | 用户命名的有序阅读 / 观看队列 | `name` 非空；`name_key` 唯一（服务层归一化）；`created_at` / `updated_at` | N-04 |
| `reading_list_items` | 队列成员与排序 | 主键 `(list_id, item_id)`；`list_id` / `item_id` 删除级联；`idx_reading_list_items_item`、`idx_reading_list_items_order(list_id, sort_order, item_id)`；缺失条目不删除记录，由查询保留占位 | N-04 |
| `game_progress` | 游戏完成状态 | `item_id` 主键并级联删除；`status` 仅 `in_progress` / `cleared` / `completed` / `dropped` / `planned`；`idx_game_progress_status(status, updated_at)` | N-12 |
| `saved_filters` 新列 | 智能合集固定 / 排序 / 图标 | `is_smart INTEGER NOT NULL DEFAULT 0 CHECK(is_smart IN (0, 1))`、`sort_order INTEGER NOT NULL DEFAULT 0`、`icon TEXT NOT NULL DEFAULT ''`；旧行原 `payload_json` 保留并默认普通筛选方案 | N-05 |

## 设计取舍

- **为什么一次建全表**：ROADMAP 要求 schema v25 合并为一次迁移，避免 N-03 / N-04 / N-05 / N-12 各自 bump schema、重复做迁移快照与旧库升级测试；未使用的新表 / 新列在对应功能落地前保持空表与默认值，不影响现有查询。
- **阅读配置双作用域**：条目覆盖优先于系列覆盖，系列键在服务层归一化（去首尾空白、大小写折叠），数据库再用 `COLLATE NOCASE` 唯一索引兜底；同一条目跨阅读器重开由同一行恢复。删除 `library_items` 行时条目配置随 `ON DELETE CASCADE` 清理。
- **队列不写条目状态**：`reading_list_items` 只保存成员身份与 `sort_order`，不冗余条目状态或播放进度；进度与下一项由既有 `reading_positions` / `playback_positions` / `playback_completion` 关联查询。删除库条目时成员自动清理；`is_missing` 条目保留成员行以便占位提示。
- **游戏状态独立于会话历史**：`game_sessions` 仍记录启动历史与时长，`game_progress` 只存用户选择的完成状态；后续 UI 与筛选按 `status` 查询，删除条目级联清理。
- **智能合集向后兼容**：`saved_filters` 采用追加列而非重建表，旧 `saved_filters` 记录无需回填；后续 UI 只把 `is_smart = 1` 的方案固定展示，旧筛选方案继续走原路径。
- **导出与备份**：`reader_profiles` / `reading_lists` / `reading_list_items` / `game_progress` 已加入 `backup.py` 的 `_EXPORT_TABLES`，可随元数据 JSON 导出；完整数据库备份与恢复始终包含全部表。

## 验证与回滚

- 旧库升级：`tests/test_database.py::test_v25_migration_preserves_v24_data_and_adds_v25_structures` 用 `MIGRATIONS[:24]` 建立 v24 旧库并保留根 / 条目 / 旧筛选方案，再迁移到 v25，校验版本、表、列、默认值、索引与数据留存。
- 回滚：`tests/test_database.py::test_v25_migration_failure_rolls_back_saved_filters_changes` 将 v25 语句与一条坏 SQL 组合为失败迁移，断言整个迁移事务回滚：版本仍为 v24、`saved_filters` 未加列、新表不存在且旧数据保持。
- 约束与级联：`tests/test_database.py::test_v25_constraints_validate_profiles_lists_and_game_progress` 覆盖 `reader_profiles` 约束 / 重复键、`reading_lists` 唯一键、`reading_list_items` 排序与双级联、`game_progress` 合法 / 非法状态与条目级联、`saved_filters` 新列默认值。
- 迁移前快照：`tests/test_pre_migration_backup.py` 使用动态 `LATEST` / `PREVIOUS` 验证 v24 → v25 升级前自动备份且旧库不变；`tests/test_backup.py` 验证元数据导出包含新表。
- 损坏配置回落：`profile_json` 不在数据库层强制 JSON 校验，避免单行损坏阻塞旧库升级；N-03 服务层读取时解析失败回落默认配置并纳入其验收测试，迁移阶段只保证表结构与约束可用。
- 迁移事务本身由 `apply_migrations()` 以 `BEGIN IMMEDIATE` 包裹，任一语句失败会回滚当前版本并重新抛出；既有 `test_failed_migration_rolls_back` 覆盖通用路径。
