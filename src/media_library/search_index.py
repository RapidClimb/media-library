"""Full-text search index (FTS5 trigram + CJK bigram short terms).

``library_search`` holds rebuildable metadata rows for items, bookmarks,
collections and saved filters.  ``library_text_search`` (schema v22) holds
chunked TXT/EPUB/subtitle/LRC/NFO bodies and is merged into item searches.
Three-character-or-longer tokens use the trigram table; two-character CJK
tokens use the rebuildable ``*_short`` bigram companions, which keeps high
frequency Chinese/Japanese two-character words off the LIKE slow path.  One
and other short tokens still fall back to LIKE, and an unavailable or damaged
FTS table also falls back safely.

An ``app_meta`` index version replaces the per-query full-table COUNT check:
only a missing/outdated version triggers a rebuild, while a completely empty
index is still detected and rebuilt when a query returns no rows.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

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

INDEX_VERSION = "3"
INDEX_VERSION_KEY = "library_search_index_version"
TEXT_SHORT_VERSION = "1"
TEXT_SHORT_VERSION_KEY = "library_text_search_short_version"
SHORT_TABLE = "library_search_short"
TEXT_SHORT_TABLE = "library_text_search_short"
_BIGRAM_SQL_FUNCTION = "ml_search_bigrams"

_CREATE_SHORT_TABLE_SQL = (
    f"CREATE VIRTUAL TABLE IF NOT EXISTS {SHORT_TABLE} USING fts5("
    "entity_type UNINDEXED, entity_id UNINDEXED, tokens, "
    "tokenize='unicode61 remove_diacritics 0')"
)


@dataclass(frozen=True, slots=True)
class SearchPlan:
    """How a query should be routed through the trigram / bigram indexes."""

    trigram: str | None
    short_tokens: tuple[str, ...]


def _is_cjk_char(char: str) -> bool:
    code = ord(char)
    return (
        0x3005 <= code <= 0x3007  # 々 〆 〇
        or 0x3040 <= code <= 0x30FF  # hiragana + katakana
        or 0x3400 <= code <= 0x4DBF  # CJK extension A
        or 0x4E00 <= code <= 0x9FFF  # CJK unified ideographs
        or 0xF900 <= code <= 0xFAFF  # CJK compatibility ideographs
    )


def _is_cjk_bigram(token: str) -> bool:
    return len(token) == 2 and all(_is_cjk_char(char) for char in token)


def bigram_tokens(text: str) -> str:
    """Return space separated overlapping bigrams of CJK runs in *text*."""
    if not text:
        return ""
    tokens: list[str] = []
    run: list[str] = []
    for char in text.casefold():
        if _is_cjk_char(char):
            run.append(char)
            continue
        if len(run) >= 2:
            tokens.extend(run[index] + run[index + 1] for index in range(len(run) - 1))
        run.clear()
    if len(run) >= 2:
        tokens.extend(run[index] + run[index + 1] for index in range(len(run) - 1))
    return " ".join(tokens)


def register_sql_functions(connection: sqlite3.Connection) -> None:
    """Register the bigram SQL helper once per :class:`Database` connection."""
    connection.create_function(_BIGRAM_SQL_FUNCTION, 1, bigram_tokens, deterministic=True)


def _matches(connection: sqlite3.Connection, table: str, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    if row is None:
        return False
    # sqlite_master sees virtual tables under type='table'; verify the
    # companion is actually queryable as an FTS table as well.
    try:
        connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _create_short_table(connection: sqlite3.Connection) -> None:
    connection.execute(_CREATE_SHORT_TABLE_SQL)


def _index_version(connection: sqlite3.Connection, key: str) -> str | None:
    try:
        row = connection.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row is not None and row[0] is not None else None


def _set_index_version(
    connection: sqlite3.Connection, key: str = INDEX_VERSION_KEY, value: str = INDEX_VERSION
) -> None:
    connection.execute(
        "INSERT INTO app_meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _expected_entity_count(connection: sqlite3.Connection) -> int:
    return int(
        connection.execute(
            """
            SELECT (SELECT COUNT(*) FROM library_items)
                 + (SELECT COUNT(*) FROM bookmarks)
                 + (SELECT COUNT(*) FROM collections)
                 + (SELECT COUNT(*) FROM saved_filters)
            """
        ).fetchone()[0]
    )


def _metadata_index_populated(connection: sqlite3.Connection) -> bool:
    """Cheap self-heal probe used only after an empty metadata query result."""
    try:
        if connection.execute(f"SELECT 1 FROM {SHORT_TABLE} LIMIT 1").fetchone() is not None:
            return True
        if connection.execute("SELECT 1 FROM library_search LIMIT 1").fetchone() is not None:
            return True
        return _expected_entity_count(connection) == 0
    except sqlite3.Error:
        return False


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


def _rebuild_short_table(connection: sqlite3.Connection) -> None:
    _create_short_table(connection)
    connection.execute(f"DELETE FROM {SHORT_TABLE}")
    connection.execute(
        f"INSERT INTO {SHORT_TABLE}(entity_type, entity_id, tokens) "
        f"SELECT entity_type, entity_id, {_BIGRAM_SQL_FUNCTION}(text) FROM library_search"
    )


def rebuild(connection: sqlite3.Connection) -> None:
    """Rebuild the whole metadata search index from normalized tables."""
    connection.execute("DELETE FROM library_search")
    connection.execute(_INSERT_ITEM)
    connection.execute(_INSERT_BOOKMARK)
    connection.execute(_INSERT_COLLECTION)
    connection.execute(_INSERT_SAVED_FILTER)
    _rebuild_short_table(connection)
    _set_index_version(connection)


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


def _sync_short_entities(
    connection: sqlite3.Connection,
    entity_type: str,
    entity_ids: list[int],
    *,
    replace: bool = True,
) -> None:
    _create_short_table(connection)
    for chunk in _id_chunks(entity_ids):
        placeholders = ", ".join("?" for _ in chunk)
        ids = [str(item_id) for item_id in chunk]
        if replace:
            connection.execute(
                f"DELETE FROM {SHORT_TABLE} WHERE entity_type = ? "
                f"AND entity_id IN ({placeholders})",
                [entity_type, *ids],
            )
        connection.execute(
            f"INSERT INTO {SHORT_TABLE}(entity_type, entity_id, tokens) "
            f"SELECT entity_type, entity_id, {_BIGRAM_SQL_FUNCTION}(text) "
            f"FROM library_search WHERE entity_type = ? AND entity_id IN ({placeholders})",
            [entity_type, *ids],
        )
    _set_index_version(connection)


def insert_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
    """Bulk-insert search rows for freshly added items (no prior rows exist)."""
    ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
    _insert_items_with(connection, ids, _INSERT_NEW_ITEM)
    _sync_short_entities(connection, "item", ids, replace=False)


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
    _sync_short_entities(connection, "item", ids)


def remove_items(connection: sqlite3.Connection, item_ids: list[int]) -> None:
    """Drop search rows for many removed items in batched FTS deletes."""
    ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        str_ids = [str(item_id) for item_id in chunk]
        connection.execute(
            f"DELETE FROM library_search WHERE entity_type = 'item' "
            f"AND entity_id IN ({placeholders})",
            str_ids,
        )
        try:
            connection.execute(
                f"DELETE FROM {SHORT_TABLE} WHERE entity_type = 'item' "
                f"AND entity_id IN ({placeholders})",
                str_ids,
            )
        except sqlite3.Error:
            logger.warning("Could not prune short search rows during item removal")


def sync_bookmarks(connection: sqlite3.Connection, bookmark_ids: list[int]) -> None:
    """Refresh many bookmark search rows in batched FTS deletes."""
    ids = list(dict.fromkeys(int(bookmark_id) for bookmark_id in bookmark_ids))
    if not ids:
        return
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        connection.execute(
            f"DELETE FROM library_search WHERE entity_type = 'bookmark' "
            f"AND entity_id IN ({placeholders})",
            [str(bookmark_id) for bookmark_id in chunk],
        )
    for chunk in _id_chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        connection.execute(_INSERT_BOOKMARK + f" WHERE b.id IN ({placeholders})", chunk)
    _sync_short_entities(connection, "bookmark", ids)


def sync_bookmark(connection: sqlite3.Connection, bookmark_id: int) -> None:
    """Refresh one bookmark's search row (call inside the writing transaction)."""
    sync_bookmarks(connection, [bookmark_id])


def sync_collection(connection: sqlite3.Connection, collection_id: int) -> None:
    """Refresh one collection's name/description search row."""
    collection_id = int(collection_id)
    remove_entity(connection, "collection", collection_id)
    connection.execute(_INSERT_COLLECTION + " WHERE c.id = ?", (collection_id,))
    _sync_short_entities(connection, "collection", [collection_id])


def sync_saved_filter(connection: sqlite3.Connection, saved_filter_id: int) -> None:
    """Refresh one saved filter's name search row."""
    saved_filter_id = int(saved_filter_id)
    remove_entity(connection, "saved_filter", saved_filter_id)
    connection.execute(_INSERT_SAVED_FILTER + " WHERE sf.id = ?", (saved_filter_id,))
    _sync_short_entities(connection, "saved_filter", [saved_filter_id])


def remove_entity(connection: sqlite3.Connection, entity_type: str, entity_id: int) -> None:
    """Drop one search row, e.g. when an entity has been deleted."""
    connection.execute(
        "DELETE FROM library_search WHERE entity_type = ? AND entity_id = ?",
        (entity_type, str(int(entity_id))),
    )
    try:
        connection.execute(
            f"DELETE FROM {SHORT_TABLE} WHERE entity_type = ? AND entity_id = ?",
            (entity_type, str(int(entity_id))),
        )
    except sqlite3.Error:
        logger.warning("Could not prune short search row for %s %s", entity_type, entity_id)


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


_CREATE_TEXT_SHORT_TABLE_SQL = (
    f"CREATE VIRTUAL TABLE IF NOT EXISTS {TEXT_SHORT_TABLE} USING fts5("
    "source_id UNINDEXED, item_id UNINDEXED, chunk_rowid UNINDEXED, tokens, "
    "tokenize='unicode61 remove_diacritics 0')"
)


def create_text_short_table(connection: sqlite3.Connection) -> None:
    connection.execute(_CREATE_TEXT_SHORT_TABLE_SQL)


def mark_text_short_index_ready(connection: sqlite3.Connection) -> None:
    _set_index_version(connection, TEXT_SHORT_VERSION_KEY, TEXT_SHORT_VERSION)


def rebuild_text_short_index(connection: sqlite3.Connection) -> None:
    """Derive the chunk bigram table from the existing trigram chunk rows."""
    create_text_short_table(connection)
    connection.execute(f"DELETE FROM {TEXT_SHORT_TABLE}")
    connection.execute(
        f"INSERT INTO {TEXT_SHORT_TABLE}(source_id, item_id, chunk_rowid, tokens) "
        f"SELECT source_id, item_id, rowid, {_BIGRAM_SQL_FUNCTION}(text) "
        f"FROM library_text_search"
    )
    mark_text_short_index_ready(connection)


def _table_queryable(connection: sqlite3.Connection, table: str) -> bool:
    try:
        connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
        return True
    except sqlite3.Error:
        return False


def ensure_text_short_index(connection: sqlite3.Connection) -> bool:
    """Create or refresh the optional body bigram table; False on SQLite errors."""
    try:
        if _index_version(connection, TEXT_SHORT_VERSION_KEY) == TEXT_SHORT_VERSION and (
            _table_queryable(connection, TEXT_SHORT_TABLE)
        ):
            return True
        rebuild_text_short_index(connection)
        connection.commit()
        return True
    except sqlite3.Error:
        logger.exception("Could not prepare the short full-text index")
        try:
            connection.rollback()
        except sqlite3.Error:
            pass
        return False


def ensure(connection: sqlite3.Connection) -> bool:
    """Ensure the index version matches this build, rebuilding once if not."""
    try:
        if _index_version(connection, INDEX_VERSION_KEY) == INDEX_VERSION:
            return True
        rebuild(connection)
        connection.commit()
        return True
    except sqlite3.Error:
        logger.exception("Full-text index unavailable; falling back to LIKE search")
        return False


def match_query(text: str) -> str | None:
    """Return a trigram FTS5 MATCH expression, or None when LIKE is required.

    The trigram tokenizer only indexes 3+ character sequences, so any shorter
    whitespace token returns None.  :func:`query_plan` additionally routes
    two-character CJK tokens through the bigram companions.
    """
    tokens = text.split()
    if not tokens or any(len(token) < 3 for token in tokens):
        return None
    return " ".join('"' + token.replace('"', '""') + '"' for token in tokens)


def query_plan(text: str) -> SearchPlan | None:
    """Route a query to trigram and/or CJK bigram indexes, else None for LIKE."""
    tokens = text.split()
    if not tokens:
        return None
    long_tokens: list[str] = []
    short_tokens: list[str] = []
    for token in tokens:
        if len(token) >= 3:
            long_tokens.append(token)
        elif _is_cjk_bigram(token):
            short_tokens.append(token.casefold())
        else:
            return None
    trigram = (
        " ".join('"' + token.replace('"', '""') + '"' for token in long_tokens)
        if long_tokens
        else None
    )
    return SearchPlan(trigram=trigram, short_tokens=tuple(short_tokens))


def query_is_indexed(text: str) -> bool:
    """Whether the query is served by an FTS index rather than a LIKE scan."""
    return query_plan(text) is not None


def _ids_from_rows(rows: list[sqlite3.Row] | list[tuple]) -> set[int]:
    ids: set[int] = set()
    for row in rows:
        try:
            ids.add(int(row[0]))
        except (TypeError, ValueError):
            continue
    return ids


def _query_trigram_ids(
    connection: sqlite3.Connection,
    match: str,
    entity_type: str,
    *,
    include_text: bool,
) -> set[int]:
    rows = connection.execute(
        "SELECT entity_id FROM library_search WHERE library_search MATCH ? AND entity_type = ?",
        (match, entity_type),
    ).fetchall()
    ids = _ids_from_rows(rows)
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
            ids |= _ids_from_rows(chunk_rows)
        except sqlite3.Error:
            logger.exception("Text chunk query failed; keeping metadata hits only")
    return ids


def _query_short_ids(
    connection: sqlite3.Connection,
    short_tokens: tuple[str, ...],
    entity_type: str,
    *,
    include_text: bool,
) -> set[int]:
    expression = " ".join('"' + token.replace('"', '""') + '"' for token in short_tokens)
    rows = connection.execute(
        f"SELECT entity_id FROM {SHORT_TABLE} WHERE {SHORT_TABLE} MATCH ? AND entity_type = ?",
        (expression, entity_type),
    ).fetchall()
    ids = _ids_from_rows(rows)
    if entity_type == "item" and include_text and ensure_text_short_index(connection):
        try:
            chunk_rows = connection.execute(
                f"""
                SELECT DISTINCT CAST({TEXT_SHORT_TABLE}.item_id AS INTEGER) AS item_id
                FROM {TEXT_SHORT_TABLE}
                JOIN text_sources AS source ON source.id = {TEXT_SHORT_TABLE}.source_id
                WHERE {TEXT_SHORT_TABLE} MATCH ? AND source.status = 'indexed'
                """,
                (expression,),
            ).fetchall()
            ids |= _ids_from_rows(chunk_rows)
        except sqlite3.Error:
            logger.exception("Short text chunk query failed; keeping metadata hits only")
    return ids


def _metadata_index_needs_rebuild(connection: sqlite3.Connection) -> bool:
    """Only called after an empty result: detect a wiped or missing index."""
    try:
        expected = _expected_entity_count(connection)
        if expected == 0:
            return False
        if connection.execute("SELECT 1 FROM library_search LIMIT 1").fetchone() is None:
            return True
        return connection.execute(f"SELECT 1 FROM {SHORT_TABLE} LIMIT 1").fetchone() is None
    except sqlite3.Error:
        return True


def _run_plan(
    connection: sqlite3.Connection,
    plan: SearchPlan,
    entity_type: str,
    *,
    include_text: bool,
) -> set[int]:
    ids: set[int] | None = None
    if plan.trigram is not None:
        ids = _query_trigram_ids(connection, plan.trigram, entity_type, include_text=include_text)
    if plan.short_tokens:
        short_ids = _query_short_ids(
            connection, plan.short_tokens, entity_type, include_text=include_text
        )
        ids = short_ids if ids is None else ids & short_ids
    return ids or set()


def search_entity_ids(
    connection: sqlite3.Connection,
    text: str,
    entity_type: str,
    *,
    include_text: bool = True,
) -> set[int] | None:
    """Return matching entity ids, or None when callers should use LIKE.

    ``include_text`` merges chunk hits from ``library_text_search`` and its
    CJK bigram companion for items so the main catalog list can find
    TXT/EPUB/subtitle/LRC/NFO bodies too.
    """
    plan = query_plan(text)
    if plan is None:
        return None
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"Unknown search entity type: {entity_type}")
    if not ensure(connection):
        return None
    try:
        ids = _run_plan(connection, plan, entity_type, include_text=include_text)
        if ids:
            return ids
        if _metadata_index_needs_rebuild(connection):
            rebuild(connection)
            connection.commit()
            return _run_plan(connection, plan, entity_type, include_text=include_text)
        return ids
    except sqlite3.Error:
        # A dropped short companion or damaged FTS table is rebuilt once when
        # detectable; if that still fails the caller safely falls back to LIKE.
        try:
            if _metadata_index_needs_rebuild(connection):
                rebuild(connection)
                connection.commit()
                return _run_plan(connection, plan, entity_type, include_text=include_text)
        except sqlite3.Error:
            pass
        logger.exception("Full-text query failed; falling back to LIKE search")
        return None
