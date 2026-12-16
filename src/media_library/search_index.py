"""Full-text search index (FTS5 trigram) for media items and bookmarks.

The virtual table is a rebuildable cache: real data stays in the normalized
tables. Queries shorter than three characters fall back to LIKE in the
calling service; an unavailable or damaged FTS table also falls back safely.
"""

from __future__ import annotations

import logging
import sqlite3

from .database import Database

logger = logging.getLogger(__name__)

_ITEM_TEXT = """
    COALESCE(li.title, '') || ' ' || COALESCE(li.name, '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'title' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'title' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'original_title' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'original_title' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'creator' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'creator' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'release_date' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'release_date' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'description' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'description' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'artists' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'artists' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'voice_actors' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'voice_actors' AND origin = 'provider'), '') || ' ' ||
    COALESCE((
        SELECT group_concat(t.name, ' ') FROM item_tags it
        JOIN tags t ON t.id = it.tag_id WHERE it.item_id = li.id
    ), '') || ' ' ||
    COALESCE((
        SELECT group_concat(a.alias, ' ') FROM item_tags it
        JOIN tag_aliases a ON a.tag_id = it.tag_id WHERE it.item_id = li.id
    ), '')
"""

_BOOKMARK_TEXT = """
    COALESCE(b.title, '') || ' ' || COALESCE(b.url, '') || ' ' ||
    COALESCE(b.description, '') || ' ' ||
    COALESCE((
        SELECT group_concat(t.name, ' ') FROM bookmark_tags bt
        JOIN tags t ON t.id = bt.tag_id WHERE bt.bookmark_id = b.id
    ), '') || ' ' ||
    COALESCE((
        SELECT group_concat(a.alias, ' ') FROM bookmark_tags bt
        JOIN tag_aliases a ON a.tag_id = bt.tag_id WHERE bt.bookmark_id = b.id
    ), '')
"""

_INSERT_ITEM = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'item', CAST(li.id AS TEXT), " + _ITEM_TEXT + " FROM library_items li"
)
_INSERT_BOOKMARK = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'bookmark', CAST(b.id AS TEXT), " + _BOOKMARK_TEXT + " FROM bookmarks b"
)


def _delete_item(connection: sqlite3.Connection, item_id: int) -> None:
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = 'item' AND entity_id = ?",
        (str(int(item_id)),),
    )


def _delete_bookmark(connection: sqlite3.Connection, bookmark_id: int) -> None:
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = 'bookmark' AND entity_id = ?",
        (str(int(bookmark_id)),),
    )


def rebuild(connection: sqlite3.Connection) -> None:
    """Rebuild the whole search index from normalized tables."""
    connection.execute("DELETE FROM library_search")
    connection.execute(_INSERT_ITEM)
    connection.execute(_INSERT_BOOKMARK)


def sync_item(connection: sqlite3.Connection, item_id: int) -> None:
    """Refresh one media item's search row (call inside the writing transaction)."""
    item_id = int(item_id)
    _delete_item(connection, item_id)
    connection.execute(_INSERT_ITEM + " WHERE li.id = ?", (item_id,))


def sync_bookmark(connection: sqlite3.Connection, bookmark_id: int) -> None:
    """Refresh one bookmark's search row (call inside the writing transaction)."""
    bookmark_id = int(bookmark_id)
    _delete_bookmark(connection, bookmark_id)
    connection.execute(_INSERT_BOOKMARK + " WHERE b.id = ?", (bookmark_id,))


def remove_entity(connection: sqlite3.Connection, entity_type: str, entity_id: int) -> None:
    """Drop one search row, e.g. when an entity has been deleted."""
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = ? AND entity_id = ?",
        (entity_type, str(int(entity_id))),
    )


def rebuild_database_index(database: Database) -> None:
    """Rebuild the index on a short-lived connection; errors are logged only."""
    connection = database.connect()
    try:
        rebuild(connection)
        connection.commit()
    except sqlite3.Error:
        logger.exception("Could not rebuild the full-text search index")
    finally:
        connection.close()


def ensure(connection: sqlite3.Connection) -> bool:
    """Ensure the index exists and has one row per item/bookmark."""
    try:
        indexed = int(connection.execute("SELECT COUNT(*) FROM library_search").fetchone()[0])
        expected = int(
            connection.execute(
                "SELECT (SELECT COUNT(*) FROM library_items) + (SELECT COUNT(*) FROM bookmarks)"
            ).fetchone()[0]
        )
        if indexed != expected:
            rebuild(connection)
            connection.commit()
        return True
    except sqlite3.Error:
        logger.exception("Full-text index unavailable; falling back to LIKE search")
        return False


def match_query(text: str) -> str | None:
    """Return an FTS5 MATCH expression, or None when LIKE fallback is required.

    The trigram tokenizer only indexes 3+ character sequences, so any shorter
    whitespace token falls back to the existing LIKE behavior. Longer tokens
    are combined with implicit AND, preserving the current space-separated
    search semantics.
    """
    tokens = text.split()
    if not tokens or any(len(token) < 3 for token in tokens):
        return None
    return " ".join('"' + token.replace('"', '""') + '"' for token in tokens)


def search_entity_ids(
    connection: sqlite3.Connection, text: str, entity_type: str
) -> set[int] | None:
    """Return matching entity ids, or None when callers should use LIKE."""
    match = match_query(text)
    if match is None:
        return None
    if entity_type not in {"item", "bookmark"}:
        raise ValueError(f"Unknown search entity type: {entity_type}")
    if not ensure(connection):
        return None
    try:
        rows = connection.execute(
            "SELECT entity_id FROM library_search WHERE library_search MATCH ? AND entity_type = ?",
            (match, entity_type),
        ).fetchall()
    except sqlite3.Error:
        logger.exception("Full-text query failed; falling back to LIKE search")
        return None
    ids: set[int] = set()
    for row in rows:
        try:
            ids.add(int(row[0]))
        except (TypeError, ValueError):
            continue
    return ids
