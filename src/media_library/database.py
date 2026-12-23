"""SQLite connections and versioned schema migrations."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class SchemaVersionError(RuntimeError):
    """Raised when the database is newer than this application understands."""


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        name="baseline",
        statements=(
            """
            CREATE TABLE app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        version=2,
        name="library_catalog",
        statements=(
            """
            CREATE TABLE library_roots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL CHECK(category IN (
                    'games', 'anime', 'videos', 'images', 'voice'
                )),
                volume_serial TEXT NOT NULL DEFAULT '',
                volume_label TEXT NOT NULL DEFAULT '',
                relative_path TEXT NOT NULL DEFAULT '',
                last_known_path TEXT NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0 CHECK(is_default IN (0, 1)),
                created_at TEXT NOT NULL,
                last_scan_at TEXT,
                last_scan_error TEXT
            )
            """,
            """
            CREATE UNIQUE INDEX idx_library_roots_identity
            ON library_roots(category, volume_serial, relative_path COLLATE NOCASE)
            """,
            """
            CREATE TABLE library_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                root_id INTEGER NOT NULL,
                relative_path TEXT NOT NULL,
                name TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL CHECK(category IN (
                    'games', 'anime', 'videos', 'images', 'voice'
                )),
                kind TEXT NOT NULL,
                size_bytes INTEGER,
                modified_ns INTEGER,
                is_missing INTEGER NOT NULL DEFAULT 0 CHECK(is_missing IN (0, 1)),
                indexed_at TEXT NOT NULL,
                UNIQUE(root_id, relative_path),
                FOREIGN KEY(root_id) REFERENCES library_roots(id) ON DELETE CASCADE
            )
            """,
            "CREATE INDEX idx_library_items_category ON library_items(category)",
        ),
    ),
    Migration(
        version=3,
        name="playback_history",
        statements=(
            """
            CREATE TABLE playback_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL CHECK(duration_seconds >= 0),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX idx_playback_sessions_item
            ON playback_sessions(item_id, started_at)
            """,
        ),
    ),
    Migration(
        version=4,
        name="game_launching",
        statements=(
            """
            CREATE TABLE game_targets (
                item_id INTEGER PRIMARY KEY,
                executable_relative_path TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE game_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL CHECK(duration_seconds >= 0),
                executable_relative_path TEXT,
                exit_code INTEGER,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX idx_game_sessions_item
            ON game_sessions(item_id, started_at)
            """,
        ),
    ),
    Migration(
        version=5,
        name="item_metadata",
        statements=(
            """
            CREATE TABLE item_metadata_links (
                item_id INTEGER PRIMARY KEY,
                provider_id TEXT NOT NULL,
                provider_item_id TEXT NOT NULL,
                source_url TEXT,
                confidence INTEGER NOT NULL CHECK(confidence BETWEEN 0 AND 100),
                reason TEXT,
                bound_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE item_metadata_fields (
                item_id INTEGER NOT NULL,
                field TEXT NOT NULL CHECK(field IN (
                    'title', 'original_title', 'creator', 'release_date', 'description'
                )),
                origin TEXT NOT NULL CHECK(origin IN ('provider', 'manual')),
                value TEXT NOT NULL,
                provider_id TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(item_id, field, origin),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX idx_item_metadata_fields_item
            ON item_metadata_fields(item_id)
            """,
        ),
    ),
    Migration(
        version=6,
        name="inbox_moves",
        statements=(
            """
            CREATE TABLE move_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_path TEXT NOT NULL,
                destination_path TEXT NOT NULL,
                original_name TEXT NOT NULL,
                final_name TEXT NOT NULL,
                destination_category TEXT NOT NULL CHECK(destination_category IN (
                    'games', 'anime', 'videos', 'images', 'voice'
                )),
                method TEXT NOT NULL CHECK(method IN ('rename', 'copy_verify_delete')),
                conflict_renamed INTEGER NOT NULL DEFAULT 0 CHECK(conflict_renamed IN (0, 1)),
                status TEXT NOT NULL CHECK(status IN ('completed', 'partial', 'failed')),
                file_count INTEGER NOT NULL DEFAULT 0 CHECK(file_count >= 0),
                bytes_moved INTEGER NOT NULL DEFAULT 0 CHECK(bytes_moved >= 0),
                message TEXT,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_move_history_finished
            ON move_history(finished_at)
            """,
        ),
    ),
    Migration(
        version=7,
        name="tags_and_filters",
        statements=(
            """
            CREATE TABLE tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN (
                    'highlights', 'situations', 'play', 'items',
                    'characters', 'appearance', 'mania'
                )),
                color TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE item_tags (
                item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                origin TEXT NOT NULL CHECK(origin IN ('manual', 'metadata')),
                created_at TEXT NOT NULL,
                PRIMARY KEY (item_id, tag_id, origin)
            )
            """,
            """
            CREATE INDEX idx_item_tags_tag ON item_tags(tag_id)
            """,
            """
            CREATE INDEX idx_item_tags_item ON item_tags(item_id)
            """,
        ),
    ),
    Migration(
        version=8,
        name="bookmarks_and_favorites",
        statements=(
            """
            ALTER TABLE library_items
            ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0, 1))
            """,
            """
            CREATE TABLE bookmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                icon_filename TEXT,
                favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_bookmarks_created ON bookmarks(created_at)
            """,
            """
            CREATE TABLE bookmark_tags (
                bookmark_id INTEGER NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (bookmark_id, tag_id)
            )
            """,
            """
            CREATE INDEX idx_bookmark_tags_tag ON bookmark_tags(tag_id)
            """,
        ),
    ),
    Migration(
        version=9,
        name="dlsite_metadata_genres",
        statements=(
            # SQLite cannot alter a CHECK constraint. Rebuild tags while temporarily
            # detaching both child tables so ON DELETE CASCADE cannot erase tag links.
            """
            CREATE TABLE item_tags_backup_v9 AS
            SELECT item_id, tag_id, origin, created_at FROM item_tags
            """,
            """
            CREATE TABLE bookmark_tags_backup_v9 AS
            SELECT bookmark_id, tag_id, created_at FROM bookmark_tags
            """,
            "DROP TABLE item_tags",
            "DROP TABLE bookmark_tags",
            """
            CREATE TABLE tags_v9 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN (
                    'highlights', 'situations', 'play', 'items',
                    'characters', 'appearance', 'mania', 'dlsite_genres'
                )),
                color TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            INSERT INTO tags_v9 (id, name, name_key, kind, color, created_at, updated_at)
            SELECT id, name, name_key, kind, color, created_at, updated_at FROM tags
            """,
            "DROP TABLE tags",
            "ALTER TABLE tags_v9 RENAME TO tags",
            """
            CREATE TABLE item_tags (
                item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                origin TEXT NOT NULL CHECK(origin IN ('manual', 'metadata')),
                created_at TEXT NOT NULL,
                PRIMARY KEY (item_id, tag_id, origin)
            )
            """,
            "CREATE INDEX idx_item_tags_tag ON item_tags(tag_id)",
            "CREATE INDEX idx_item_tags_item ON item_tags(item_id)",
            """
            INSERT INTO item_tags (item_id, tag_id, origin, created_at)
            SELECT item_id, tag_id, origin, created_at FROM item_tags_backup_v9
            """,
            """
            CREATE TABLE bookmark_tags (
                bookmark_id INTEGER NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (bookmark_id, tag_id)
            )
            """,
            "CREATE INDEX idx_bookmark_tags_tag ON bookmark_tags(tag_id)",
            """
            INSERT INTO bookmark_tags (bookmark_id, tag_id, created_at)
            SELECT bookmark_id, tag_id, created_at FROM bookmark_tags_backup_v9
            """,
            "DROP TABLE item_tags_backup_v9",
            "DROP TABLE bookmark_tags_backup_v9",
        ),
    ),
    Migration(
        version=10,
        name="metadata_cache",
        statements=(
            """
            CREATE TABLE metadata_cache (
                provider_id TEXT NOT NULL,
                provider_item_id TEXT NOT NULL,
                payload_json TEXT,
                fetched_at TEXT,
                last_error TEXT,
                error_code TEXT,
                PRIMARY KEY (provider_id, provider_item_id)
            )
            """,
            """
            CREATE INDEX idx_metadata_cache_fetched_at
            ON metadata_cache(fetched_at)
            """,
        ),
    ),
    Migration(
        version=11,
        name="playback_positions",
        statements=(
            """
            CREATE TABLE playback_positions (
                item_id INTEGER PRIMARY KEY,
                media_relative_path TEXT NOT NULL,
                position_seconds REAL NOT NULL CHECK(position_seconds >= 0),
                duration_seconds REAL NOT NULL CHECK(duration_seconds > 0),
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
        ),
    ),
    Migration(
        version=12,
        name="ratings_hierarchy_filters_search_cache",
        statements=(
            "ALTER TABLE item_metadata_fields RENAME TO item_metadata_fields_backup_v12",
            """
            CREATE TABLE item_metadata_fields (
                item_id INTEGER NOT NULL,
                field TEXT NOT NULL CHECK(field IN (
                    'title', 'original_title', 'creator', 'release_date', 'description',
                    'artists', 'voice_actors'
                )),
                origin TEXT NOT NULL CHECK(origin IN ('provider', 'manual')),
                value TEXT NOT NULL,
                provider_id TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(item_id, field, origin),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            INSERT INTO item_metadata_fields
                (item_id, field, origin, value, provider_id, updated_at)
            SELECT item_id, field, origin, value, provider_id, updated_at
            FROM item_metadata_fields_backup_v12
            """,
            "DROP TABLE item_metadata_fields_backup_v12",
            """
            CREATE INDEX idx_item_metadata_fields_item
            ON item_metadata_fields(item_id)
            """,
            """
            ALTER TABLE library_items ADD COLUMN rating INTEGER NOT NULL DEFAULT 0
            CHECK(rating BETWEEN 0 AND 5)
            """,
            """
            ALTER TABLE tags ADD COLUMN parent_id INTEGER
            REFERENCES tags(id) ON DELETE SET NULL
            """,
            "CREATE INDEX idx_tags_parent ON tags(parent_id)",
            """
            CREATE TABLE tag_aliases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                alias TEXT NOT NULL,
                alias_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX idx_tag_aliases_tag ON tag_aliases(tag_id)",
            """
            CREATE TABLE saved_filters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE online_metadata_cache (
                cache_key TEXT PRIMARY KEY,
                provider_id TEXT NOT NULL,
                query_text TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT '',
                candidates_json TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_online_metadata_cache_fetched_at
            ON online_metadata_cache(fetched_at)
            """,
            """
            CREATE VIRTUAL TABLE library_search USING fts5(
                entity_type UNINDEXED,
                entity_id UNINDEXED,
                text,
                tokenize='trigram'
            )
            """,
        ),
    ),
    Migration(
        version=13,
        name="maintenance_fingerprints_scan_rules",
        statements=(
            "ALTER TABLE library_items ADD COLUMN missing_at TEXT",
            """
            CREATE TABLE library_item_fingerprints (
                item_id INTEGER PRIMARY KEY REFERENCES library_items(id) ON DELETE CASCADE,
                algo TEXT NOT NULL,
                value TEXT NOT NULL,
                file_count INTEGER,
                total_bytes INTEGER,
                computed_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_item_fingerprints_value
            ON library_item_fingerprints(value)
            """,
            """
            CREATE TABLE maintenance_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('item_relink', 'root_relocate')),
                target_id INTEGER NOT NULL,
                before_json TEXT NOT NULL,
                after_json TEXT NOT NULL,
                evidence_json TEXT,
                created_at TEXT NOT NULL,
                undone_at TEXT
            )
            """,
            """
            CREATE TABLE root_scan_rules (
                root_id INTEGER PRIMARY KEY REFERENCES library_roots(id) ON DELETE CASCADE,
                rules_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        version=14,
        name="virtual_collections",
        statements=(
            """
            CREATE TABLE collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                cover_item_id INTEGER REFERENCES library_items(id) ON DELETE SET NULL,
                rating INTEGER NOT NULL DEFAULT 0 CHECK(rating BETWEEN 0 AND 5),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE collection_items (
                collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
                added_at TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                PRIMARY KEY (collection_id, item_id)
            )
            """,
            """
            CREATE INDEX idx_collection_items_item
            ON collection_items(item_id)
            """,
            """
            CREATE INDEX idx_collections_cover_item
            ON collections(cover_item_id)
            """,
        ),
    ),
    Migration(
        version=15,
        name="playback_completion",
        statements=(
            """
            CREATE TABLE playback_completion (
                item_id INTEGER PRIMARY KEY REFERENCES library_items(id) ON DELETE CASCADE,
                completed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_playback_completion_completed_at
            ON playback_completion(completed_at)
            """,
        ),
    ),
    Migration(
        version=16,
        name="reading_positions",
        statements=(
            """
            CREATE TABLE reading_positions (
                path_key TEXT PRIMARY KEY,
                locator TEXT NOT NULL,
                percent REAL NOT NULL DEFAULT 0
                    CHECK(percent >= 0 AND percent <= 100),
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_reading_positions_updated_at
            ON reading_positions(updated_at)
            """,
        ),
    ),
    Migration(
        version=17,
        name="game_actions",
        statements=(
            """
            CREATE TABLE game_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                executable_relative_path TEXT NOT NULL,
                arguments TEXT NOT NULL DEFAULT '',
                working_directory TEXT NOT NULL DEFAULT '',
                tracking_mode TEXT NOT NULL DEFAULT 'process_tree'
                    CHECK(tracking_mode IN (
                        'process_tree', 'original_process', 'directory', 'process_name'
                    )),
                is_default INTEGER NOT NULL DEFAULT 0 CHECK(is_default IN (0, 1)),
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX idx_game_actions_item
            ON game_actions(item_id, sort_order, id)
            """,
            """
            CREATE UNIQUE INDEX idx_game_actions_one_default
            ON game_actions(item_id) WHERE is_default = 1
            """,
            # Keep the legacy game_targets table as a compatibility mirror of each item's
            # default action; existing rows become the first (default) action.
            """
            INSERT INTO game_actions (
                item_id, name, executable_relative_path, arguments, working_directory,
                tracking_mode, is_default, sort_order, created_at, updated_at
            )
            SELECT item_id, 'Default', executable_relative_path, '', '',
                   'process_tree', 1, 0, updated_at, updated_at
            FROM game_targets
            """,
        ),
    ),
    Migration(
        version=18,
        name="fingerprint_freshness",
        statements=(
            "ALTER TABLE library_item_fingerprints ADD COLUMN source_size_bytes INTEGER",
            "ALTER TABLE library_item_fingerprints ADD COLUMN source_modified_ns INTEGER",
        ),
    ),
    Migration(
        version=19,
        name="mixed_collections_and_disk_snapshots",
        statements=(
            """
            CREATE TABLE mixed_collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                source_kind TEXT NOT NULL CHECK(source_kind IN ('folder', 'loose_file')),
                source_relpath TEXT NOT NULL,
                source_key TEXT NOT NULL UNIQUE,
                cover_node_id INTEGER REFERENCES mixed_nodes(id) ON DELETE SET NULL,
                ordering_mode TEXT NOT NULL DEFAULT 'natural'
                    CHECK(ordering_mode IN ('natural', 'manual')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE mixed_nodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_id INTEGER NOT NULL
                    REFERENCES mixed_collections(id) ON DELETE CASCADE,
                parent_id INTEGER REFERENCES mixed_nodes(id) ON DELETE CASCADE,
                source_kind TEXT NOT NULL CHECK(source_kind IN ('managed', 'library')),
                library_item_id INTEGER REFERENCES library_items(id) ON DELETE CASCADE,
                relative_path TEXT NOT NULL DEFAULT '',
                path_key TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                category TEXT NOT NULL
                    CHECK(category IN ('images', 'videos', 'voice', 'games', 'mixed')),
                kind TEXT NOT NULL,
                size_bytes INTEGER,
                modified_ns INTEGER,
                sort_order INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE UNIQUE INDEX idx_mixed_nodes_managed_key
            ON mixed_nodes(collection_id, path_key)
            WHERE source_kind = 'managed'
            """,
            """
            CREATE UNIQUE INDEX idx_mixed_nodes_library_item
            ON mixed_nodes(library_item_id)
            WHERE library_item_id IS NOT NULL
            """,
            """
            CREATE INDEX idx_mixed_nodes_collection_parent
            ON mixed_nodes(collection_id, parent_id, sort_order, id)
            """,
            """
            CREATE INDEX idx_mixed_nodes_library
            ON mixed_nodes(library_item_id)
            """,
            """
            CREATE TABLE mixed_ignored_paths (
                path_key TEXT PRIMARY KEY,
                relative_path TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('folder', 'loose_file', 'member')),
                ignored_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE disk_usage_snapshots (
                volume_key TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                mount_path TEXT NOT NULL DEFAULT '',
                total_bytes INTEGER NOT NULL DEFAULT 0,
                used_bytes INTEGER NOT NULL DEFAULT 0,
                free_bytes INTEGER NOT NULL DEFAULT 0,
                managed_bytes INTEGER NOT NULL DEFAULT 0,
                managed_root_count INTEGER NOT NULL DEFAULT 0,
                media_percent REAL NOT NULL DEFAULT 0,
                online INTEGER NOT NULL DEFAULT 0 CHECK(online IN (0, 1)),
                captured_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        version=20,
        name="local_metadata_sources_and_covers",
        statements=(
            "ALTER TABLE item_metadata_fields RENAME TO item_metadata_fields_backup_v20",
            """
            CREATE TABLE item_metadata_fields (
                item_id INTEGER NOT NULL,
                field TEXT NOT NULL CHECK(field IN (
                    'title', 'original_title', 'creator', 'release_date', 'description',
                    'artists', 'voice_actors'
                )),
                origin TEXT NOT NULL CHECK(origin IN ('provider', 'manual', 'local')),
                value TEXT NOT NULL,
                provider_id TEXT,
                source_detail TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(item_id, field, origin),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            INSERT INTO item_metadata_fields
                (item_id, field, origin, value, provider_id, source_detail, updated_at)
            SELECT item_id, field, origin, value, provider_id, NULL, updated_at
            FROM item_metadata_fields_backup_v20
            """,
            "DROP TABLE item_metadata_fields_backup_v20",
            """
            CREATE INDEX idx_item_metadata_fields_item
            ON item_metadata_fields(item_id)
            """,
            """
            CREATE TABLE item_manual_covers (
                item_id INTEGER PRIMARY KEY,
                stored_filename TEXT NOT NULL,
                source_path TEXT,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE item_local_covers (
                item_id INTEGER PRIMARY KEY,
                relative_path TEXT NOT NULL,
                detected_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE metadata_derivation_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target TEXT NOT NULL CHECK(target IN ('stem', 'name')),
                pattern TEXT NOT NULL,
                fields_json TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 100,
                enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
                builtin_key TEXT UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_metadata_derivation_rules_order
            ON metadata_derivation_rules(enabled, priority, id)
            """,
        ),
    ),
    Migration(
        version=21,
        name="reading_positions_library_items",
        statements=(
            # Additive only: legacy rows opened through the file picker keep
            # their absolute-path key with item_id NULL. Rows saved from a
            # library item carry both the item id and the book path relative
            # to that item, so a relocated root keeps its reading positions.
            """
            ALTER TABLE reading_positions
            ADD COLUMN item_id INTEGER REFERENCES library_items(id) ON DELETE CASCADE
            """,
            """
            ALTER TABLE reading_positions
            ADD COLUMN relative_path TEXT NOT NULL DEFAULT ''
            """,
            """
            CREATE UNIQUE INDEX idx_reading_positions_item_path
            ON reading_positions(item_id, relative_path)
            WHERE item_id IS NOT NULL
            """,
        ),
    ),
    Migration(
        version=22,
        name="fulltext_text_sources",
        statements=(
            # Rebuildable full-text cache: per-source status (bounded, incremental
            # refresh) plus chunked FTS5 bodies. Both tables stay out of metadata
            # exports and are rebuilt by FullTextIndex when missing or cleared.
            """
            CREATE TABLE text_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
                relative_path TEXT NOT NULL,
                source_kind TEXT NOT NULL CHECK(source_kind IN (
                    'txt', 'epub', 'subtitle', 'lrc', 'nfo'
                )),
                file_size INTEGER NOT NULL DEFAULT 0,
                modified_ns INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL CHECK(status IN (
                    'indexed', 'empty', 'too_large', 'unsupported', 'error'
                )),
                detail TEXT NOT NULL DEFAULT '',
                chunk_count INTEGER NOT NULL DEFAULT 0,
                indexed_at TEXT NOT NULL,
                UNIQUE(item_id, relative_path)
            )
            """,
            "CREATE INDEX idx_text_sources_item ON text_sources(item_id)",
            "CREATE INDEX idx_text_sources_status ON text_sources(status)",
            """
            CREATE VIRTUAL TABLE library_text_search USING fts5(
                source_id UNINDEXED,
                item_id UNINDEXED,
                source_kind UNINDEXED,
                relative_path UNINDEXED,
                chunk_index UNINDEXED,
                text,
                tokenize='trigram'
            )
            """,
        ),
    ),
    Migration(
        version=23,
        name="text_source_chunk_offsets",
        statements=(
            # Character offset of every stored chunk in the normalized source
            # text, so a hit can be mapped back into the reader.  Cache only:
            # rows written before v23 carry an empty value and are re-indexed
            # automatically on the next refresh.
            """
            ALTER TABLE text_sources
            ADD COLUMN chunk_offsets_json TEXT NOT NULL DEFAULT ''
            """,
        ),
    ),
    Migration(
        version=24,
        name="recoverable_library_roots",
        statements=(
            # Removed roots stay in the catalog with removed_at set so ratings,
            # tags, collection memberships, metadata and playback / reading /
            # game history survive until the same folder is added again.
            "ALTER TABLE library_roots ADD COLUMN removed_at TEXT",
            "DROP INDEX IF EXISTS idx_library_roots_identity",
            """
            CREATE UNIQUE INDEX idx_library_roots_identity
            ON library_roots(category, volume_serial, relative_path COLLATE NOCASE)
            WHERE removed_at IS NULL
            """,
        ),
    ),
    Migration(
        version=25,
        name="reading_profiles_lists_game_progress",
        statements=(
            # v1.17.2 single schema step.  N-03 stores per-item or per-series
            # reader overrides; a profile is either an item row (cascades with
            # the library item) or a non-empty series key row, never both.
            """
            CREATE TABLE reader_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER REFERENCES library_items(id) ON DELETE CASCADE,
                series_key TEXT COLLATE NOCASE,
                profile_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK (
                    (item_id IS NOT NULL AND series_key IS NULL)
                    OR (
                        item_id IS NULL
                        AND series_key IS NOT NULL
                        AND length(trim(series_key)) > 0
                    )
                )
            )
            """,
            """
            CREATE UNIQUE INDEX idx_reader_profiles_item
            ON reader_profiles(item_id)
            WHERE item_id IS NOT NULL
            """,
            """
            CREATE UNIQUE INDEX idx_reader_profiles_series
            ON reader_profiles(series_key)
            WHERE item_id IS NULL
            """,
            # N-04 ordered queues: user-named lists with ordered cross-category
            # members; deleting a list or library item cascades its members.
            """
            CREATE TABLE reading_lists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL CHECK(length(trim(name)) > 0),
                name_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE reading_list_items (
                list_id INTEGER NOT NULL REFERENCES reading_lists(id) ON DELETE CASCADE,
                item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
                added_at TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (list_id, item_id)
            )
            """,
            """
            CREATE INDEX idx_reading_list_items_item
            ON reading_list_items(item_id)
            """,
            """
            CREATE INDEX idx_reading_list_items_order
            ON reading_list_items(list_id, sort_order, item_id)
            """,
            # N-12 F2 game completion states (in_progress / cleared / completed
            # / dropped / planned); one row per library item.
            """
            CREATE TABLE game_progress (
                item_id INTEGER PRIMARY KEY REFERENCES library_items(id) ON DELETE CASCADE,
                status TEXT NOT NULL CHECK(status IN (
                    'in_progress', 'cleared', 'completed', 'dropped', 'planned'
                )),
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX idx_game_progress_status
            ON game_progress(status, updated_at)
            """,
            # N-05 smart collections: saved_filters rows keep their existing
            # payload and default to ordinary, non-pinned saved filters.
            "ALTER TABLE saved_filters ADD COLUMN is_smart INTEGER NOT NULL DEFAULT 0 "
            "CHECK(is_smart IN (0, 1))",
            "ALTER TABLE saved_filters ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE saved_filters ADD COLUMN icon TEXT NOT NULL DEFAULT ''",
        ),
    ),
)


_LATEST_SCHEMA_VERSION = max(migration.version for migration in MIGRATIONS)


def escape_like(value: str) -> str:
    """Escape LIKE wildcards for queries using ``ESCAPE '\\'``."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    """Owns the database path; callers receive short-lived migrated connections."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a short-lived connection and always close it (important on Windows)."""
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    def connect(self, *, force_migrate: bool = False) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            # Fast path: read the schema version only. DDL / commit on every
            # short-lived connection was a measurable cost for large catalogs
            # (and made every read take the migration write path). The full
            # migration path still runs on first connection, after upgrades,
            # when the schema is newer than this build, or when initialize()
            # explicitly requests a consistency pass.
            if not force_migrate:
                try:
                    row = connection.execute(
                        "SELECT MAX(version) AS version FROM schema_migrations"
                    ).fetchone()
                except sqlite3.OperationalError:
                    row = None
                current = (
                    int(row["version"]) if row is not None and row["version"] is not None else 0
                )
                if current == _LATEST_SCHEMA_VERSION:
                    # Search helpers register this SQL function once, when the
                    # connection is created. Python 3.12 / SQLite 3.49 rejects
                    # re-registering it after the FTS companion has been used.
                    from .search_index import register_sql_functions

                    register_sql_functions(connection)
                    return connection
            connection.execute("PRAGMA journal_mode = WAL")
            apply_migrations(connection, MIGRATIONS)
            from .search_index import register_sql_functions

            register_sql_functions(connection)
        except Exception:
            connection.close()
            raise
        return connection

    def initialize(self) -> int:
        """Create/migrate the database and return the current schema version."""
        connection = self.connect(force_migrate=True)
        try:
            version = self.schema_version(connection)
        finally:
            connection.close()
        logger.info("SQLite ready at %s (schema v%s)", self.path, version)
        return version

    @staticmethod
    def schema_version(connection: sqlite3.Connection) -> int:
        row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
        return int(row["version"]) if row and row["version"] is not None else 0


def apply_migrations(
    connection: sqlite3.Connection, migrations: Iterable[Migration] = MIGRATIONS
) -> None:
    """Apply pending migrations in order; each migration is one transaction."""
    ordered = tuple(migrations)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    connection.commit()
    applied = {
        int(row["version"])
        for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
    }
    latest_known = max((migration.version for migration in ordered), default=0)
    if applied and max(applied) > latest_known:
        raise SchemaVersionError(
            f"Database schema v{max(applied)} is newer than supported v{latest_known}"
        )
    for migration in ordered:
        if migration.version in applied:
            continue
        try:
            connection.execute("BEGIN IMMEDIATE")
            # Another connection may have applied this migration while this
            # one waited for the write lock; re-check before executing DDL.
            already_applied = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?", (migration.version,)
            ).fetchone()
            if already_applied is not None:
                connection.commit()
                continue
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, _utc_now()),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        logger.info("Applied database migration v%s (%s)", migration.version, migration.name)
