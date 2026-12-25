"""Behavioural mixin extracted from LibraryService (service.py)."""

from __future__ import annotations

from collections.abc import Sequence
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
        if category in (None, "all"):
            category_filter: str | None = None
        elif category in FOLDER_CATEGORIES:
            category_filter = category
        else:
            raise LibraryError(f"Unknown category: {category}")
        if tag_match not in ("any", "all"):
            raise LibraryError(f"Unknown tag match mode: {tag_match}")
        if sort not in LIBRARY_SORTS:
            raise LibraryError(f"Unknown sort mode: {sort}")
        if (
            isinstance(rating_min, bool)
            or not isinstance(rating_min, int)
            or not 0 <= rating_min <= 5
        ):
            raise LibraryError("Rating filter must be an integer from 0 to 5")
        if availability not in ("all", "available", "offline", "missing"):
            raise LibraryError(f"Unknown availability filter: {availability}")
        if completion not in ("all", "finished", "unfinished"):
            raise LibraryError(f"Unknown completion filter: {completion}")
        if game_status not in FILTER_GAME_STATUSES:
            raise LibraryError(f"Unknown game status filter: {game_status}")
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise LibraryError("Query limit must be a non-negative integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise LibraryError("Query offset must be a non-negative integer")
        selected_tag_ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        excluded_ids = list(dict.fromkeys(int(tag_id) for tag_id in excluded_tag_ids))
        roots = {root.id: root for root in self.list_roots()}
        offline_root_ids = tuple(root_id for root_id, root in roots.items() if not root.online)
        clauses: list[str] = []
        parameters: list[object] = []
        if category_filter is not None:
            clauses.append("library_items.category = ?")
            parameters.append(category_filter)
            # Members of mixed collections disappear from their original category
            # but remain visible in "all", search and stats.  Composite views
            # that rebuild their own visibility (for example image collection
            # cards) can ask for the unfiltered category explicitly.
            if not include_mixed_hidden:
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM mixed_nodes AS mixed_hidden "
                    "WHERE mixed_hidden.library_item_id = library_items.id)"
                )
        text = query.strip()
        fts_allowed: set[int] | None = None
        if text:
            pattern = f"%{escape_like(text)}%"
            with self.database.connection() as connection:
                fts_ids = search_entity_ids(connection, text, "item", include_text=include_text)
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
                    fts_allowed = fts_ids
            else:
                # Short queries (trigram needs 3+ characters) and FTS failures
                # keep the original LIKE behavior, extended to metadata/tags.
                metadata_terms = " OR ".join(
                    self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'"
                    for field_name in (
                        "title",
                        "original_title",
                        "creator",
                        "release_date",
                        "description",
                        "artists",
                        "voice_actors",
                    )
                )
                body_clause = ""
                if include_text:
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
                fallback_parameters: list[object] = [
                    pattern,
                    pattern,
                    *(pattern for _ in range(7)),
                    pattern,
                    pattern,
                ]
                if include_text:
                    fallback_parameters.append(pattern)
                parameters.extend(fallback_parameters)
        if selected_tag_ids:
            with self.database.connection() as connection:
                descendant_sets = descendant_tag_sets(connection, selected_tag_ids)
            if tag_match == "all":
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
                all_ids = (
                    sorted(set().union(*(values for values in descendant_sets.values())))
                    if descendant_sets
                    else []
                )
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
            with self.database.connection() as connection:
                excluded_sets = descendant_tag_sets(connection, excluded_ids)
            excluded_all = (
                sorted(set().union(*(values for values in excluded_sets.values())))
                if excluded_sets
                else []
            )
            if excluded_all:
                placeholders = ", ".join("?" for _ in excluded_all)
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM item_tags "
                    "WHERE item_tags.item_id = library_items.id "
                    f"AND item_tags.tag_id IN ({placeholders}))"
                )
                parameters.extend(excluded_all)
        if favorites_only:
            clauses.append("library_items.favorite = 1")
        if rating_min > 0:
            clauses.append("library_items.rating >= ?")
            parameters.append(rating_min)
        for term_text, field_name in (
            (creator, "creator"),
            (artists, "artists"),
            (voice_actors, "voice_actors"),
        ):
            term = term_text.strip()
            if term:
                pattern = f"%{escape_like(term)}%"
                clauses.append(self._effective_field_sql(field_name) + " LIKE ? ESCAPE '\\'")
                parameters.append(pattern)
        release_expr = self._effective_field_sql("release_date")
        if year_from is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) >= ?")
            parameters.append(int(year_from))
        if year_to is not None:
            clauses.append(f"CAST(substr({release_expr}, 1, 4) AS INTEGER) <= ?")
            parameters.append(int(year_to))
        if completion == "finished":
            clauses.append(
                "EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        elif completion == "unfinished":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM playback_completion "
                "WHERE playback_completion.item_id = library_items.id)"
            )
        if game_status == "unset":
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id)"
            )
        elif game_status != "all":
            clauses.append(
                "EXISTS (SELECT 1 FROM game_progress "
                "WHERE game_progress.item_id = library_items.id "
                "AND game_progress.status = ?)"
            )
            parameters.append(game_status)
        if availability != "all":
            online_ids = sorted(root_id for root_id, root in roots.items() if root.online)
            offline_ids = sorted(root_id for root_id, root in roots.items() if not root.online)
            if availability == "offline":
                if offline_ids:
                    placeholders = ", ".join("?" for _ in offline_ids)
                    clauses.append(f"library_items.root_id IN ({placeholders})")
                    parameters.extend(offline_ids)
                else:
                    clauses.append("0")
            else:
                if online_ids:
                    placeholders = ", ".join("?" for _ in online_ids)
                    clauses.append(f"library_items.root_id IN ({placeholders})")
                    parameters.extend(online_ids)
                else:
                    clauses.append("0")
                missing_sql = missing_item_predicate("library_items")
                clauses.append(f"NOT {missing_sql}" if availability == "available" else missing_sql)
        where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
        if count_only:
            with self.database.connection() as connection:
                if fts_allowed is None:
                    row = connection.execute(
                        "SELECT COUNT(*) " + _COUNT_FROM + where_sql, parameters
                    ).fetchone()
                    return int(row[0]) if row is not None else 0
                rows = connection.execute(_ITEM_SELECT + where_sql, parameters).fetchall()
                return sum(1 for row in rows if int(row["id"]) in fts_allowed)
        sql = _ITEM_SELECT + where_sql
        if fts_allowed is None and limit is not None:
            # Bounded pages sort in SQLite so only ``limit`` rows are
            # projected; full listings keep the faster Python sort below.
            with self.database.connection() as connection:
                connection.create_function("CASEFOLD", 1, _casefold_value, deterministic=True)
                sql += f" ORDER BY {order_by_sql(sort, offline_root_ids)} LIMIT ? OFFSET ?"
                parameters.extend((limit, offset))
                rows = connection.execute(sql, parameters).fetchall()
            items: list[LibraryItem] = []
            covers_dir = self.paths.covers_dir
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
        covers_dir = self.paths.covers_dir
        for row in rows:
            item = self._item_from_row(row, roots, covers_dir=covers_dir)
            if item is not None:
                items.append(item)

        def default_key(item: LibraryItem):
            return (
                CATEGORY_ORDER.get(item.category, 99),
                item.effective_title.casefold(),
                item.name.casefold(),
                item.id,
            )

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
            items.sort(key=lambda item: (-item.rating, *default_key(item)))
        elif sort == "rating_asc":
            items.sort(key=lambda item: (0 if item.rating else 1, item.rating, *default_key(item)))
        elif sort in ("status_asc", "status_desc"):
            status_rank = {"available": 0, "offline": 1, "missing": 2}
            sign = 1 if sort == "status_asc" else -1
            items.sort(
                key=lambda item: (sign * status_rank.get(item.availability, 2), *default_key(item))
            )
        elif sort == "game_status":
            items.sort(
                key=lambda item: (
                    item.game_status is None,
                    GAME_PROGRESS_SORT_RANK.get(item.game_status or "", 99),
                    *default_key(item),
                )
            )
        elif sort == "game_recent":
            items.sort(key=default_key)
            items.sort(key=lambda item: item.game_last_started_at or "", reverse=True)
        else:
            items.sort(key=default_key)
            if sort == "recent":
                items.sort(key=lambda item: item.indexed_at, reverse=True)
            elif sort == "modified":
                items.sort(key=lambda item: item.modified_ns or 0, reverse=True)
            elif sort == "modified_asc":
                items.sort(
                    key=lambda item: (
                        item.modified_ns is None,
                        item.modified_ns or 0,
                        *default_key(item),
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
                        *default_key(item),
                    )
                )
            elif sort == "favorite_first":
                items.sort(key=lambda item: 0 if item.is_favorite else 1)
            elif sort == "favorite_last":
                items.sort(key=lambda item: 1 if item.is_favorite else 0)
        if limit is not None:
            return items[offset : offset + limit]
        return items[offset:]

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
