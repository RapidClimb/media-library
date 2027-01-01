"""Behavioural mixin extracted from LibraryService (service.py)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, overload

from ..database import escape_like
from ..game_progress import FILTER_GAME_STATUSES, GAME_PROGRESS_SORT_RANK
from ..search_index import search_entity_ids
from ..tagging import descendant_tag_sets
from .models import (
    CATEGORY_ORDER,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryItem,
    missing_item_predicate,
)
from .service_common import (
    _COUNT_FROM,
    _ITEM_SELECT,
    LIBRARY_SORTS,
    CatalogPage,
    _casefold_value,
    order_by_sql,
)

_QUERY_FIELDS = (
    "title",
    "original_title",
    "creator",
    "release_date",
    "description",
    "artists",
    "voice_actors",
)


@dataclass(frozen=True, slots=True)
class _ListQuery:
    """Normalized keyword payload for :meth:`LibraryQueryMixin.list_items`."""

    category: str | None
    query: str
    tag_ids: Sequence[int]
    excluded_tag_ids: Sequence[int]
    tag_match: str
    favorites_only: bool
    sort: str
    rating_min: int
    year_from: int | None
    year_to: int | None
    creator: str
    artists: str
    voice_actors: str
    availability: str
    completion: str
    game_status: str
    include_mixed_hidden: bool
    include_text: bool
    limit: int | None
    offset: int
    count_only: bool


def _default_sort_key(item: LibraryItem) -> tuple[object, ...]:
    return (
        CATEGORY_ORDER.get(item.category, 99),
        item.effective_title.casefold(),
        item.name.casefold(),
        item.id,
    )


def _sort_items(items: list[LibraryItem], sort: str) -> None:
    if sort == "title":
        items.sort(
            key=lambda item: (item.effective_title.casefold(), item.name.casefold(), item.id)
        )
    elif sort == "title_desc":
        items.sort(
            key=lambda item: (item.effective_title.casefold(), item.name.casefold(), item.id),
            reverse=True,
        )
    elif sort == "category_desc":
        items.sort(
            key=lambda item: (
                -CATEGORY_ORDER.get(item.category, 99),
                item.effective_title.casefold(),
                item.name.casefold(),
                item.id,
            )
        )
    elif sort == "rating_desc":
        items.sort(key=lambda item: (-item.rating, *_default_sort_key(item)))
    elif sort == "rating_asc":
        items.sort(
            key=lambda item: (0 if item.rating else 1, item.rating, *_default_sort_key(item))
        )
    elif sort in ("status_asc", "status_desc"):
        status_rank = {"available": 0, "offline": 1, "missing": 2}
        sign = 1 if sort == "status_asc" else -1
        items.sort(
            key=lambda item: (
                sign * status_rank.get(item.availability, 2),
                *_default_sort_key(item),
            )
        )
    elif sort == "game_status":
        items.sort(
            key=lambda item: (
                item.game_status is None,
                GAME_PROGRESS_SORT_RANK.get(item.game_status or "", 99),
                *_default_sort_key(item),
            )
        )
    elif sort == "game_recent":
        items.sort(key=_default_sort_key)
        items.sort(key=lambda item: item.game_last_started_at or "", reverse=True)
    else:
        items.sort(key=_default_sort_key)
        if sort == "recent":
            items.sort(key=lambda item: item.indexed_at, reverse=True)
        elif sort == "modified":
            items.sort(key=lambda item: item.modified_ns or 0, reverse=True)
        elif sort == "modified_asc":
            items.sort(
                key=lambda item: (
                    item.modified_ns is None,
                    item.modified_ns or 0,
                    *_default_sort_key(item),
                )
            )
        elif sort == "size":
            items.sort(
                key=lambda item: item.size_bytes if item.size_bytes is not None else -1,
                reverse=True,
            )
        elif sort == "size_asc":
            items.sort(
                key=lambda item: (
                    item.size_bytes is None,
                    item.size_bytes or 0,
                    *_default_sort_key(item),
                )
            )
        elif sort == "favorite_first":
            items.sort(key=lambda item: 0 if item.is_favorite else 1)
        elif sort == "favorite_last":
            items.sort(key=lambda item: 1 if item.is_favorite else 0)


class LibraryQueryMixin:
    """Methods of LibraryService moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _effective_field_sql: Any
        _item_from_row: Any
        database: Any
        list_roots: Any
        paths: Any

    @overload
    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: Literal[False] = False,
    ) -> list[LibraryItem]: ...

    @overload
    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: Literal[True] = ...,
    ) -> int: ...

    def list_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int | None = None,
        offset: int = 0,
        count_only: bool = False,
    ) -> list[LibraryItem] | int:
        """Return catalog items filtered by category, text, tags and metadata.

        ``completion`` filters on the playback finished state stored in
        ``playback_completion``: ``all``, ``finished`` (watched to the end or
        marked manually), or ``unfinished`` (never finished).

        ``game_status`` filters games by ``game_progress.status``: ``all``,
        ``unset`` (no row), or one of the five stored statuses.

        ``include_text`` merges chunk hits from the rebuildable full-text cache
        (TXT/EPUB bodies, subtitles, LRC, NFO).  Callers that respect the
        "full-text search" setting pass ``False`` when it is switched off.

        Category listings omit items assigned to a mixed collection by default.
        ``include_mixed_hidden=True`` keeps them so composite views can apply
        their own visibility rules (for example built-in image collection cards).
        """
        if category == "bookmarks":
            return 0 if count_only else []
        return self._run_list_query(
            _ListQuery(
                category=category,
                query=query,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
                tag_match=tag_match,
                favorites_only=favorites_only,
                sort=sort,
                rating_min=rating_min,
                year_from=year_from,
                year_to=year_to,
                creator=creator,
                artists=artists,
                voice_actors=voice_actors,
                availability=availability,
                completion=completion,
                game_status=game_status,
                include_mixed_hidden=include_mixed_hidden,
                include_text=include_text,
                limit=limit,
                offset=offset,
                count_only=count_only,
            )
        )

    # ------------------------------------------------------------------ query helpers
    def _run_list_query(self, spec: _ListQuery) -> list[LibraryItem] | int:
        if spec.category in (None, "all"):
            category_filter: str | None = None
        elif spec.category in FOLDER_CATEGORIES:
            category_filter = spec.category
        else:
            raise LibraryError(f"Unknown category: {spec.category}")
        if spec.tag_match not in ("any", "all"):
            raise LibraryError(f"Unknown tag match mode: {spec.tag_match}")
        if spec.sort not in LIBRARY_SORTS:
            raise LibraryError(f"Unknown sort mode: {spec.sort}")
        if (
            isinstance(spec.rating_min, bool)
            or not isinstance(spec.rating_min, int)
            or not 0 <= spec.rating_min <= 5
        ):
            raise LibraryError("Rating filter must be an integer from 0 to 5")
        if spec.availability not in ("all", "available", "offline", "missing"):
            raise LibraryError(f"Unknown availability filter: {spec.availability}")
        if spec.completion not in ("all", "finished", "unfinished"):
            raise LibraryError(f"Unknown completion filter: {spec.completion}")
        if spec.game_status not in FILTER_GAME_STATUSES:
            raise LibraryError(f"Unknown game status filter: {spec.game_status}")
        if spec.limit is not None and (
            isinstance(spec.limit, bool) or not isinstance(spec.limit, int) or spec.limit < 0
        ):
            raise LibraryError("Query limit must be a non-negative integer")
        if isinstance(spec.offset, bool) or not isinstance(spec.offset, int) or spec.offset < 0:
            raise LibraryError("Query offset must be a non-negative integer")
        selected_tag_ids = list(dict.fromkeys(int(tag_id) for tag_id in spec.tag_ids))
        excluded_ids = list(dict.fromkeys(int(tag_id) for tag_id in spec.excluded_tag_ids))
        roots = {root.id: root for root in self.list_roots()}
        offline_root_ids = tuple(root_id for root_id, root in roots.items() if not root.online)
        clauses, parameters, fts_allowed = self._build_query_clauses(
            spec, category_filter, roots, selected_tag_ids, excluded_ids
        )
        where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
        if spec.count_only:
            return self._count_list_query(where_sql, parameters, fts_allowed)
        return self._fetch_list_items(
            spec, roots, offline_root_ids, where_sql, parameters, fts_allowed
        )

    def _build_query_clauses(
        self,
        spec: _ListQuery,
        category_filter: str | None,
        roots: dict[int, Any],
        selected_tag_ids: list[int],
        excluded_ids: list[int],
    ) -> tuple[list[str], list[object], set[int] | None]:
        clauses: list[str] = ["library_items.is_ignored = 0"]
        parameters: list[object] = []
        if category_filter is not None:
            clauses.append("library_items.category = ?")
            parameters.append(category_filter)
            # Members of mixed collections disappear from their original category
            # but remain visible in "all", search and stats.  Composite views
            # that rebuild their own visibility (for example image collection
            # cards) can ask for the unfiltered category explicitly.
            if not spec.include_mixed_hidden:
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM mixed_nodes AS mixed_hidden "
                    "WHERE mixed_hidden.library_item_id = library_items.id)"
                )
        fts_allowed = self._append_text_filter(spec, clauses, parameters)
        self._append_tag_filters(spec, selected_tag_ids, excluded_ids, clauses, parameters)
        if spec.favorites_only:
            clauses.append("library_items.favorite = 1")
        if spec.rating_min > 0:
            clauses.append("library_items.rating >= ?")
            parameters.append(spec.rating_min)
        self._append_field_filters(spec, clauses, parameters)
        self._append_state_filters(spec, roots, clauses, parameters)
        return clauses, parameters, fts_allowed

    def _append_text_filter(
        self, spec: _ListQuery, clauses: list[str], parameters: list[object]
    ) -> set[int] | None:
        text = spec.query.strip()
        if not text:
            return None
        pattern = f"%{escape_like(text)}%"
        with self.database.connection() as connection:
            fts_ids = search_entity_ids(connection, text, "item", include_text=spec.include_text)
        if fts_ids is not None:
            if not fts_ids:
                clauses.append("0")
            elif len(fts_ids) <= 500:
                placeholders = ", ".join("?" for _ in fts_ids)
                clauses.append(f"library_items.id IN ({placeholders})")
                parameters.extend(sorted(fts_ids))
            else:
                # Very common search terms can match more rows than SQLite's
                # bound-variable limit; filter the candidate rows in Python.
                return fts_ids
            return None
        # Short queries (trigram needs 3+ characters) and FTS failures keep the
        # original LIKE behavior, extended to metadata/tags.
        metadata_terms = " OR ".join(
            self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'"
            for field_name in _QUERY_FIELDS
        )
        body_clause = ""
        if spec.include_text:
            body_clause = (
                " OR EXISTS (SELECT 1 FROM library_text_search AS chunk "
                "JOIN text_sources AS src "
                "ON src.id = chunk.source_id "
                "WHERE chunk.item_id = library_items.id "
                "AND src.status = 'indexed' "
                "AND chunk.text LIKE ? ESCAPE '\\')"
            )
        clauses.append(
            "(library_items.title LIKE ? ESCAPE '\\' "
            "OR library_items.name LIKE ? ESCAPE '\\' "
            f"OR {metadata_terms} "
            "OR EXISTS (SELECT 1 FROM item_tags JOIN tags "
            "ON tags.id = item_tags.tag_id WHERE item_tags.item_id = library_items.id "
            "AND tags.name LIKE ? ESCAPE '\\') "
            "OR EXISTS (SELECT 1 FROM item_tags JOIN tag_aliases "
            "ON tag_aliases.tag_id = item_tags.tag_id "
            "WHERE item_tags.item_id = library_items.id "
            "AND tag_aliases.alias LIKE ? ESCAPE '\\')"
            f"{body_clause})"
        )
        parameters.extend([pattern] * (11 + (1 if spec.include_text else 0)))
        return None

    def _descendant_union(self, tag_ids: list[int]) -> list[int]:
        with self.database.connection() as connection:
            descendant_sets = descendant_tag_sets(connection, tag_ids)
        if not descendant_sets:
            return []
        return sorted(set().union(*(values for values in descendant_sets.values())))

    def _append_tag_filters(
        self,
        spec: _ListQuery,
        selected_tag_ids: list[int],
        excluded_ids: list[int],
        clauses: list[str],
        parameters: list[object],
    ) -> None:
        if selected_tag_ids:
            if spec.tag_match == "all":
                with self.database.connection() as connection:
                    descendant_sets = descendant_tag_sets(connection, selected_tag_ids)
                # Every selected tag must be matched by at least one tag in
                # its own subtree (the selected tag itself or a descendant).
                for root in selected_tag_ids:
                    subtree = sorted(descendant_sets.get(root, {root}))
                    placeholders = ", ".join("?" for _ in subtree)
                    clauses.append(
                        "EXISTS (SELECT 1 FROM item_tags "
                        "WHERE item_tags.item_id = library_items.id "
                        f"AND item_tags.tag_id IN ({placeholders}))"
                    )
                    parameters.extend(subtree)
            else:
                all_ids = self._descendant_union(selected_tag_ids)
                if all_ids:
                    placeholders = ", ".join("?" for _ in all_ids)
                    clauses.append(
                        "EXISTS (SELECT 1 FROM item_tags "
                        "WHERE item_tags.item_id = library_items.id "
                        f"AND item_tags.tag_id IN ({placeholders}))"
                    )
                    parameters.extend(all_ids)
                else:
                    clauses.append("0")
        if excluded_ids:
            excluded_all = self._descendant_union(excluded_ids)
            if excluded_all:
                placeholders = ", ".join("?" for _ in excluded_all)
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM item_tags "
                    "WHERE item_tags.item_id = library_items.id "
                    f"AND item_tags.tag_id IN ({placeholders}))"
                )
                parameters.extend(excluded_all)

    def _append_field_filters(
        self, spec: _ListQuery, clauses: list[str], parameters: list[object]
    ) -> None:
        for term_text, field_name in (
            (spec.creator, "creator"),
            (spec.artists, "artists"),
            (spec.voice_actors, "voice_actors"),
        ):
            term = term_text.strip()
            if term:
                pattern = f"%{escape_like(term)}%"
                clauses.append(self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'")
                parameters.append(pattern)
        release_expr = self._effective_field_sql("release_date")
        if spec.year_from is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) >= ?")
            parameters.append(int(spec.year_from))
        if spec.year_to is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) <= ?")
            parameters.append(int(spec.year_to))

    def _append_state_filters(
        self,
        spec: _ListQuery,
        roots: dict[int, Any],
        clauses: list[str],
        parameters: list[object],
    ) -> None:
        if spec.completion == "finished":
            clauses.append(
                "EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        elif spec.completion == "unfinished":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        if spec.game_status == "unset":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id)"
            )
        elif spec.game_status != "all":
            clauses.append(
                "EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id "
                "AND game_progress.status = ?)"
            )
            parameters.append(spec.game_status)
        if spec.availability == "all":
            return
        online_ids = sorted(root_id for root_id, root in roots.items() if root.online)
        offline_ids = sorted(root_id for root_id, root in roots.items() if not root.online)
        if spec.availability == "offline":
            if offline_ids:
                placeholders = ", ".join("?" for _ in offline_ids)
                clauses.append(f"library_items.root_id IN ({placeholders})")
                parameters.extend(offline_ids)
            else:
                clauses.append("0")
            return
        if online_ids:
            placeholders = ", ".join("?" for _ in online_ids)
            clauses.append(f"library_items.root_id IN ({placeholders})")
            parameters.extend(online_ids)
        else:
            clauses.append("0")
        missing_sql = missing_item_predicate("library_items")
        clauses.append(f"NOT {missing_sql}" if spec.availability == "available" else missing_sql)

    def _count_list_query(
        self, where_sql: str, parameters: list[object], fts_allowed: set[int] | None
    ) -> int:
        with self.database.connection() as connection:
            if fts_allowed is None:
                row = connection.execute(
                    "SELECT COUNT(*) " + _COUNT_FROM + where_sql, parameters
                ).fetchone()
                return int(row[0]) if row is not None else 0
            rows = connection.execute(_ITEM_SELECT + where_sql, parameters).fetchall()
        return sum(1 for row in rows if int(row["id"]) in fts_allowed)

    def _fetch_list_items(
        self,
        spec: _ListQuery,
        roots: dict[int, Any],
        offline_root_ids: tuple[int, ...],
        where_sql: str,
        parameters: list[object],
        fts_allowed: set[int] | None,
    ) -> list[LibraryItem]:
        sql = _ITEM_SELECT + where_sql
        covers_dir = self.paths.covers_dir
        if fts_allowed is None and spec.limit is not None:
            # Bounded pages sort in SQLite so only ``limit`` rows are
            # projected; full listings keep the faster Python sort below.
            with self.database.connection() as connection:
                connection.create_function("CASEFOLD", 1, _casefold_value, deterministic=True)
                sql += f" ORDER BY {order_by_sql(spec.sort, offline_root_ids)} LIMIT ? OFFSET ?"
                parameters.extend((spec.limit, spec.offset))
                rows = connection.execute(sql, parameters).fetchall()
            items: list[LibraryItem] = []
            for row in rows:
                item = self._item_from_row(row, roots, covers_dir=covers_dir)
                if item is not None:
                    items.append(item)
            return items
        with self.database.connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        if fts_allowed is not None:
            rows = [row for row in rows if int(row["id"]) in fts_allowed]
        items = []
        for row in rows:
            item = self._item_from_row(row, roots, covers_dir=covers_dir)
            if item is not None:
                items.append(item)
        _sort_items(items, spec.sort)
        if spec.limit is not None:
            return items[spec.offset : spec.offset + spec.limit]
        return items[spec.offset :]

    def query_items_page(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int = 500,
        offset: int = 0,
    ) -> CatalogPage:
        """Return one page plus the full matching total (SQL-side count)."""
        if category == "bookmarks":
            return CatalogPage([], 0)
        if sort not in LIBRARY_SORTS:
            raise LibraryError(f"Unknown sort mode: {sort}")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise LibraryError("Query limit must be a non-negative integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise LibraryError("Query offset must be a non-negative integer")
        items = self.list_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            sort=sort,
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
            limit=limit,
            offset=offset,
        )
        total = self.count_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
        )
        return CatalogPage(items, total)

    def count_items(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
    ) -> int:
        """Count matching items with one SQL count (or filtered rows for rare FTS terms)."""
        return self.list_items(
            category,
            query,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            tag_match=tag_match,
            favorites_only=favorites_only,
            sort="default",
            rating_min=rating_min,
            year_from=year_from,
            year_to=year_to,
            creator=creator,
            artists=artists,
            voice_actors=voice_actors,
            availability=availability,
            completion=completion,
            game_status=game_status,
            include_mixed_hidden=include_mixed_hidden,
            include_text=include_text,
            count_only=True,
        )
