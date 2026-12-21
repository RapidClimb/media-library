"""Full-text search index (FTS5 trigram) for catalog entities and text sources.

``library_search`` holds rebuildable metadata rows for items, bookmarks,
collections and saved filters.  ``library_text_search`` (schema v22) holds
chunked TXT/EPUB/subtitle/LRC/NFO bodies and is merged into item searches.
Queries shorter than three characters fall back to LIKE in the calling
service; an unavailable or damaged FTS table also falls back safely.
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
            AND field = 'title' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'title' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'original_title' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'original_title' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'original_title' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'creator' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'creator' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'creator' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'release_date' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'release_date' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'release_date' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'description' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'description' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'description' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'artists' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'artists' AND origin = 'local'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'artists' AND origin = 'provider'), '') || ' ' ||
    COALESCE(
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'voice_actors' AND origin = 'manual'),
        (SELECT value FROM item_metadata_fields WHERE item_id = li.id
            AND field = 'voice_actors' AND origin = 'local'),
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

_COLLECTION_TEXT = """
    COALESCE(c.name, '') || ' ' || COALESCE(c.description, '')
"""

_SAVED_FILTER_TEXT = """
    COALESCE(sf.name, '')
"""

_INSERT_ITEM = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'item', CAST(li.id AS TEXT), " + _ITEM_TEXT + " FROM library_items li"
)
# Freshly scanned rows have no metadata fields, tags or aliases yet, so the
# bulk import path only needs the library title and name.
_INSERT_NEW_ITEM = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'item', CAST(li.id AS TEXT), "
    "COALESCE(li.title, '') || ' ' || COALESCE(li.name, '') "
    "FROM library_items li"
)
_INSERT_BOOKMARK = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'bookmark', CAST(b.id AS TEXT), " + _BOOKMARK_TEXT + " FROM bookmarks b"
)
_INSERT_COLLECTION = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'collection', CAST(c.id AS TEXT), " + _COLLECTION_TEXT + " FROM collections c"
)
_INSERT_SAVED_FILTER = (
    "INSERT INTO library_search(entity_type, entity_id, text) "
    "SELECT 'saved_filter', CAST(sf.id AS TEXT), " + _SAVED_FILTER_TEXT + " FROM saved_filters sf"
)
ENTITY_TYPES = frozenset({"item", "bookmark", "collection", "saved_filter"})


def _delete_item(connection: sqlite3.Connection, item_id: int) -> None:
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = 'item' AND entity_id = ?",
        (str(int(item_id)),),
    )


def _id_chunks(item_ids: list[int], size: int = 400) -> list[list[int]]:
    return [item_ids[offset : offset + size] for offset in range(0, len(item_ids), size)]


def _delete_bookmark(connection: sqlite3.Connection, bookmark_id: int) -> None:
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = 'bookmark' AND entity_id = ?",
        (str(int(bookmark_id)),),
    )


def rebuild(connection: sqlite3.Connection) -> None:
    """Rebuild the whole metadata search index from normalized tables."""
    connection.execute("DELETE FROM library_search")
    connection.execute(_INSERT_ITEM)
    connection.execute(_INSERT_BOOKMARK)
    connection.execute(_INSERT_COLLECTION)
    connection.execute(_INSERT_SAVED_FILTER)


def sync_item(connection: sqlite3.Connection, item_id: int) -> None:
    """Refresh one media item's search row (call inside the writing transaction)."""
    sync_items(connection, [item_id])


def _insert_items_with(connection: sqlite3.Connection, ids: list[int], statement: str) -> None:
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        connection.execute(
            statement + f" WHERE li.id IN ({placeholders})",
            chunk,
        )


def insert_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
    """Bulk-insert search rows for freshly added items (no prior rows exist)."""
    ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
    _insert_items_with(connection, ids, _INSERT_NEW_ITEM)


def sync_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
    """Refresh many item search rows with one FTS scan per chunk.

    FTS5 ``UNINDEXED`` columns cannot use an index, so deleting one row at a
    time scans the whole virtual table.  Batching the deletes keeps mass
    updates (for example a rename) linear instead of quadratic.
    """
    ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        connection.execute(
            f"DELETE FROM library_search WHERE entity_type = 'item' "
            f"AND entity_id IN ({placeholders})",
            [str(item_id) for item_id in chunk],
        )
    # Existing rows may carry metadata and tags, so refreshes use the full
    # projection rather than the lean fresh-import projection.
    _insert_items_with(connection, ids, _INSERT_ITEM)


def remove_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
    """Drop search rows for many removed items in batched FTS deletes."""
    ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        connection.execute(
            f"DELETE FROM library_search WHERE entity_type = 'item' "
            f"AND entity_id IN ({placeholders})",
            [str(item_id) for item_id in chunk],
        )


def sync_bookmark(connection: sqlite3.Connection, bookmark_id: int) -> None:
    """Refresh one bookmark's search row (call inside the writing transaction)."""
    bookmark_id = int(bookmark_id)
    _delete_bookmark(connection, bookmark_id)
    connection.execute(_INSERT_BOOKMARK + " WHERE b.id = ?", (bookmark_id,))


def sync_collection(connection: sqlite3.Connection, collection_id: int) -> None:
    """Refresh one collection's name/description search row."""
    collection_id = int(collection_id)
    remove_entity(connection, "collection", collection_id)
    connection.execute(_INSERT_COLLECTION + " WHERE c.id = ?", (collection_id,))


def sync_saved_filter(connection: sqlite3.Connection, saved_filter_id: int) -> None:
    """Refresh one saved filter's name search row."""
    saved_filter_id = int(saved_filter_id)
    remove_entity(connection, "saved_filter", saved_filter_id)
    connection.execute(_INSERT_SAVED_FILTER + " WHERE sf.id = ?", (saved_filter_id,))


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
    """Ensure the index exists and has one row per indexed entity."""
    try:
        indexed = int(connection.execute("SELECT COUNT(*) FROM library_search").fetchone()[0])
        expected = int(
            connection.execute(
                """
                SELECT (SELECT COUNT(*) FROM library_items)
                     + (SELECT COUNT(*) FROM bookmarks)
                     + (SELECT COUNT(*) FROM collections)
                     + (SELECT COUNT(*) FROM saved_filters)
                """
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
    connection: sqlite3.Connection,
    text: str,
    entity_type: str,
    *,
    include_text: bool = True,
) -> set[int] | None:
    """Return matching entity ids, or None when callers should use LIKE.

    ``include_text`` merges chunk hits from ``library_text_search`` for items
    so the main catalog list can find TXT/EPUB/subtitle/LRC/NFO bodies too.
    """
    match = match_query(text)
    if match is None:
        return None
    if entity_type not in ENTITY_TYPES:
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
    if entity_type == "item" and include_text:
        try:
            chunk_rows = connection.execute(
                """
                SELECT DISTINCT CAST(library_text_search.item_id AS INTEGER) AS item_id
                FROM library_text_search
                JOIN text_sources AS source ON source.id = library_text_search.source_id
                WHERE library_text_search MATCH ? AND source.status = 'indexed'
                """,
                (match,),
            ).fetchall()
            for row in chunk_rows:
                try:
                    ids.add(int(row[0]))
                except (TypeError, ValueError):
                    continue
        except sqlite3.Error:
            logger.exception("Text chunk query failed; keeping metadata hits only")
    return ids
