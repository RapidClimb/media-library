"""Explicit contracts for rebuildable caches (B6).

Each persistent or shared cache is declared once in :data:`CACHE_SPECS` with
its namespace, version, key inputs, invalidation events, capacity, storage,
owner/cleanup entry, concurrency and failure semantics.  This is deliberately
a small declarative contract plus a key helper, not a generic cache framework.
The human-readable inventory lives in ``docs/architecture/CACHING.md``.
"""

from __future__ import annotations

from dataclasses import dataclass

FULLTEXT_INDEX_CACHE_VERSION = "1"
METADATA_SEARCH_CACHE_VERSION = "3"
METADATA_SEARCH_SHORT_CACHE_VERSION = "1"
THUMBNAIL_CACHE_VERSION = "1"
COVER_FILE_CACHE_VERSION = "1"
COVER_ART_MEMORY_CACHE_VERSION = "1"
ONLINE_SEARCH_CACHE_VERSION = "1"
ONLINE_SESSION_CACHE_VERSION = "1"
DLSITE_METADATA_CACHE_VERSION = "1"


@dataclass(frozen=True, slots=True)
class CacheSpec:
    """One cache's explicit, testable contract."""

    id: str
    namespace: str
    version: str
    key_inputs: tuple[str, ...]
    invalidated_by: tuple[str, ...]
    capacity: str
    persistence: str
    cleanup_owner: str
    cleanup_entry: tuple[str, ...]
    concurrency: str
    failure_semantics: str
    rebuildable: bool = True

    def make_key(self, *parts: str) -> str:
        """Compose a versioned key using this spec's namespace and version."""
        return cache_key(self.namespace, self.version, *parts)


def cache_key(namespace: str, version: str, *parts: str) -> str:
    """Compose the canonical ``namespace|v<version>|part...`` cache key."""
    name = str(namespace).strip()
    ver = str(version).strip()
    if not name or not ver or "|" in name or "|" in ver:
        raise ValueError("cache namespace and version must be non-empty and contain no '|'")
    if not parts or any(not isinstance(part, str) or part == "" for part in parts):
        raise ValueError("cache key parts must be non-empty strings")
    if any("|" in part for part in parts):
        raise ValueError("cache key parts must not contain '|'")
    return f"{name}|v{ver}|" + "|".join(parts)


CACHE_SPECS: tuple[CacheSpec, ...] = (
    CacheSpec(
        id="fulltext-index",
        namespace="fulltext.index",
        version=FULLTEXT_INDEX_CACHE_VERSION,
        key_inputs=(
            "item_id",
            "relative_path",
            "source_kind",
            "file_size",
            "modified_ns",
            "terminal_status",
        ),
        invalidated_by=(
            "source file size, mtime, kind or terminal status changed",
            "source removed or renamed (every refresh re-walks the item folder tree; "
            "root directory mtime is not a validity signal)",
            "FullTextIndex.clear()",
            "forced rebuild (force=True)",
            "index cache version mismatch",
            "short-index version mismatch or missing short table",
        ),
        capacity=(
            "MAX_SOURCES_PER_ITEM sources per item, chunk count bounded by source size limits; "
            "stored as SQLite rows in library.db"
        ),
        persistence=(
            "data/library.db: text_sources, library_text_search, library_text_search_short"
        ),
        cleanup_owner="fulltext-index",
        cleanup_entry=(
            "FullTextIndex.clear()",
            "Settings > Sources & search > Clear index",
        ),
        concurrency=(
            "single writer in 25-source batches with per-source commits; cooperative cancel "
            "keeps committed batches; short index ensured on the same connection"
        ),
        failure_semantics=(
            "extraction/parse failures isolated per source with SAVEPOINT and stored as "
            "status=error; cancelled refresh keeps committed rows and resumes next refresh; "
            "query SQLite errors fall back to LIKE; missing short table rebuilt"
        ),
    ),
    CacheSpec(
        id="metadata-search-index",
        namespace="search.metadata",
        version=METADATA_SEARCH_CACHE_VERSION,
        key_inputs=("entity_type", "entity_id", "normalized searchable metadata text"),
        invalidated_by=(
            "item/bookmark/collection/saved-filter add, edit, remove or tag change",
            "INDEX_VERSION mismatch (auto rebuild via search_index.ensure)",
            "TEXT_SHORT_VERSION mismatch or missing short table",
            "search_index.rebuild(connection)",
        ),
        capacity="SQLite FTS rows in library.db; synced in batches of 400 entity ids",
        persistence="data/library.db: library_search, library_search_short, app_meta versions",
        cleanup_owner="metadata-search-index",
        cleanup_entry=(
            "search_index.rebuild(connection)",
            "search_index.rebuild_database_index(database)",
        ),
        concurrency="synchronous writers on the shared SQLite connection, version checked O(1)",
        failure_semantics=(
            "SQLite errors log and fall back to LIKE search; short-table errors fall back to "
            "trigram/ LIKE without failing the query"
        ),
    ),
    CacheSpec(
        id="thumbnails",
        namespace="thumbnails.files",
        version=THUMBNAIL_CACHE_VERSION,
        key_inputs=(
            "resolved_source_path",
            "source mtime_ns",
            "source size",
            "max_width",
            "max_height",
            "thumbnail version",
        ),
        invalidated_by=(
            "source mtime or size change (new key)",
            "thumbnail version bump",
            "ThumbnailCache.clear()",
            "corrupt cached JPEG detected and rebuilt",
        ),
        capacity=(
            "no automatic byte/count eviction; each entry is one JPEG bounded by the requested "
            "max_width x max_height; manual clear"
        ),
        persistence="data/thumbs/<sha256(key)[:32]>.jpg",
        cleanup_owner="thumbnails",
        cleanup_entry=("ThumbnailCache.clear()",),
        concurrency=(
            "single-flight per target path; waiters wait up to 30s; temp file + os.replace"
        ),
        failure_semantics=(
            "decode, validation or IO failures log a warning, delete the temp file and leave "
            "no target; returns None; corrupt existing entries are discarded and rebuilt"
        ),
    ),
    CacheSpec(
        id="covers-manual",
        namespace="covers.manual",
        version=COVER_FILE_CACHE_VERSION,
        key_inputs=("item_id", "manual_cover_filename(item_id)"),
        invalidated_by=(
            "CoverService.set_manual_cover(item_id) replaces the normalized JPEG",
            "CoverService.clear_manual_cover(item_id) removes file and DB row",
        ),
        capacity="one <=640px JPEG per item; input line limit 64 MiB; user asset in backups",
        persistence="data/covers/manual_<item_id>.jpg + item_manual_covers row",
        cleanup_owner="metadata-covers",
        cleanup_entry=("CoverService.clear_manual_cover(item_id)",),
        concurrency="atomic temp file + os.replace; SQLite upsert/delete",
        failure_semantics=(
            "invalid bytes/size/errors return False or raise CoverError; temp cleaned; "
            "existing target unchanged"
        ),
        rebuildable=False,
    ),
    CacheSpec(
        id="covers-provider",
        namespace="covers.provider",
        version=COVER_FILE_CACHE_VERSION,
        key_inputs=("provider_id", "provider_item_id"),
        invalidated_by=(
            "metadata provider refetch overwrites normalized JPEG",
            "CoverService.clear_provider_covers()",
        ),
        capacity="one <=640px JPEG per bound provider work; remote input limit 4 MiB",
        persistence="data/covers/<provider>_<item>.jpg (included in full backups)",
        cleanup_owner="metadata-covers",
        cleanup_entry=("CoverService.clear_provider_covers()",),
        concurrency="atomic temp file + os.replace",
        failure_semantics=(
            "invalid bytes/size/errors return False and clean temp; existing target unchanged; "
            "provider covers can be re-fetched"
        ),
    ),
    CacheSpec(
        id="cover-art-memory",
        namespace="cover_art.memory",
        version=COVER_ART_MEMORY_CACHE_VERSION,
        key_inputs=(
            "normalized source path",
            "physical width",
            "physical height",
            "fit",
            "use_thumbnail",
            "device_pixel_ratio",
            "version",
        ),
        invalidated_by=(
            "source mtime_ns/size signature revalidation (default every 2s in worker)",
            "invalidate(source) or invalidate()",
            "shutdown()",
            "thumbnails setter changes source",
            "cover-art memory version bump",
        ),
        capacity="COVER_CACHE_LIMIT=64 scaled QPixmap entries, LRU eviction",
        persistence="process memory only (GUI process)",
        cleanup_owner="cover-art",
        cleanup_entry=("CoverArtLoader.invalidate()", "CoverArtLoader.shutdown()"),
        concurrency=(
            "JobManager job group cover_art limited to 2; workers decode, GUI thread mutates "
            "the cache"
        ),
        failure_semantics=(
            "decode errors store an empty pixmap for the measured signature; failed/cancelled "
            "jobs never invent a (0,0) signature and keep the last valid entry"
        ),
    ),
    CacheSpec(
        id="online-search",
        namespace="online.search",
        version=ONLINE_SEARCH_CACHE_VERSION,
        key_inputs=(
            "provider_id",
            "normalized term (whitespace collapsed, casefolded)",
            "category",
            "language",
            "version",
        ),
        invalidated_by=(
            "TTL expiry (ONLINE_CACHE_TTL_SECONDS=7 days)",
            "OnlineSearchCache.clear()",
            "key version bump",
        ),
        capacity="SQLite rows, no automatic byte quota; TTL checked on read/stats; manual clear",
        persistence="data/library.db: online_metadata_cache",
        cleanup_owner="online-search",
        cleanup_entry=(
            "OnlineSearchCache.clear()",
            "Settings > Metadata & network > Clear online candidate cache",
        ),
        concurrency="short-lived SQLite connection per get/put/clear; upsert on cache_key",
        failure_semantics=(
            "corrupt timestamp/JSON or malformed candidate rows are ignored and return None; "
            "SQLite errors are logged and non-fatal"
        ),
    ),
    CacheSpec(
        id="dlsite-metadata",
        namespace="metadata.dlsite",
        version=DLSITE_METADATA_CACHE_VERSION,
        key_inputs=("provider_id=dlsite", "normalized upper-case RJ product code"),
        invalidated_by=(
            "TTL expiry (settings metadata_cache_ttl_days, default 30 days)",
            "DlsiteMetadataCache.clear()",
            "payload cache version bump",
            "payload product id mismatch or unreadable payload",
            "cooldown kept separately in app_meta by clear()",
        ),
        capacity="SQLite rows, no automatic byte quota; manual clear preserves cooldown",
        persistence="data/library.db: metadata_cache (provider dlsite) + app_meta cooldown",
        cleanup_owner="dlsite-metadata",
        cleanup_entry=(
            "DlsiteMetadataCache.clear()",
            "Settings > Metadata & network > Clear metadata cache",
        ),
        concurrency="short-lived SQLite connection per get/put/clear; upsert",
        failure_semantics=(
            "unreadable/version-mismatched payload logs a warning and yields work=None while "
            "error fields remain; SQLite errors propagate for per-item sync failure handling"
        ),
    ),
    CacheSpec(
        id="online-session-memory",
        namespace="online.session",
        version=ONLINE_SESSION_CACHE_VERSION,
        key_inputs=(
            "provider_id",
            "normalized term",
            "category",
            "language",
            "version",
        ),
        invalidated_by=(
            "provider cache_ttl_seconds expiry",
            "128-entry capacity clear-all",
            "new provider instance / process exit",
            "version bump",
        ),
        capacity="at most 128 entries; adding the 129th clears the dict",
        persistence="process memory only (provider instances)",
        cleanup_owner="online-sources",
        cleanup_entry=("process exit", "128-entry clear-all"),
        concurrency="guarded by provider threading.Lock",
        failure_semantics=(
            "expired entries are ignored; persistent store read/write exceptions are logged and "
            "treated as cache misses while live search continues"
        ),
    ),
)

_BY_ID = {spec.id: spec for spec in CACHE_SPECS}


def cache_spec(spec_id: str) -> CacheSpec:
    """Return one cache contract by id; raise ``KeyError`` when unknown."""
    return _BY_ID[spec_id]


__all__ = [
    "CACHE_SPECS",
    "COVER_ART_MEMORY_CACHE_VERSION",
    "COVER_FILE_CACHE_VERSION",
    "DLSITE_METADATA_CACHE_VERSION",
    "FULLTEXT_INDEX_CACHE_VERSION",
    "METADATA_SEARCH_CACHE_VERSION",
    "METADATA_SEARCH_SHORT_CACHE_VERSION",
    "ONLINE_SEARCH_CACHE_VERSION",
    "ONLINE_SESSION_CACHE_VERSION",
    "THUMBNAIL_CACHE_VERSION",
    "CacheSpec",
    "cache_key",
    "cache_spec",
]
