"""Website bookmarks: local metadata only, no page fetching or archiving."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from PIL import Image, UnidentifiedImageError

from .database import Database, escape_like
from .filters import FILTER_SORTS
from .image_decode import ImageTooLargeError, open_image_bounded
from .image_plugins import register_image_plugins
from .paths import AppPaths
from .search_index import remove_entity, search_entity_ids, sync_bookmark
from .tagging import ItemTag, TagError, TagService, descendant_tag_sets
from .user_data import user_data_spec

logger = logging.getLogger(__name__)

BOOKMARK_TITLE_MAX_LENGTH = 200
BOOKMARK_DESCRIPTION_MAX_LENGTH = 4000
BOOKMARK_URL_MAX_LENGTH = 2000
BOOKMARK_ICON_MAX_SOURCE_BYTES = 4 * 1024 * 1024
BOOKMARK_ICON_SIZE = 96
_BOOKMARK_SORT_KEYS: frozenset[str] = frozenset(
    {
        "default",
        "title",
        "title_desc",
        "recent",
        "modified",
        "modified_asc",
        "favorite_first",
        "favorite_last",
    }
)
BOOKMARK_SORTS: tuple[str, ...] = tuple(key for key in FILTER_SORTS if key in _BOOKMARK_SORT_KEYS)
_DANGEROUS_SCHEME_RE = re.compile(
    r"^(?:javascript|data|file|mailto|ftp|about|vbscript|blob):", re.IGNORECASE
)
_SCHEME_PREFIX_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")
_WHITESPACE_RE = re.compile(r"\s")


class BookmarkError(ValueError):
    """Invalid bookmark data or operation, with a translatable code."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Bookmark:
    id: int
    url: str
    title: str
    description: str
    icon_filename: str | None
    favorite: bool
    created_at: str
    updated_at: str
    tags: tuple[ItemTag, ...] = ()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def normalize_bookmark_url(raw: str) -> str:
    if not isinstance(raw, str):
        raise BookmarkError("网址必须是文字。", code="bookmark.error.url_invalid")
    text = raw.strip()
    if not text:
        raise BookmarkError("网址不能为空。", code="bookmark.error.url_empty")
    if len(text) > BOOKMARK_URL_MAX_LENGTH:
        raise BookmarkError(
            f"网址不能超过 {BOOKMARK_URL_MAX_LENGTH} 个字符。",
            code="bookmark.error.url_too_long",
        )
    if _WHITESPACE_RE.search(text) or any(ord(character) < 32 for character in text):
        raise BookmarkError("网址不能包含空格或控制字符。", code="bookmark.error.url_invalid")
    if _DANGEROUS_SCHEME_RE.match(text):
        raise BookmarkError("只支持 http 或 https 网址。", code="bookmark.error.scheme")
    scheme_match = _SCHEME_PREFIX_RE.match(text)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        after_scheme = text[scheme_match.end() :]
        if after_scheme.startswith("//"):
            if scheme not in ("http", "https"):
                raise BookmarkError("只支持 http 或 https 网址。", code="bookmark.error.scheme")
        elif scheme in ("http", "https"):
            # Accept "https:example.com" and "https:/example.com" as the usual form.
            text = scheme + "://" + after_scheme.lstrip("/")
        elif scheme == "localhost" or "." in scheme:
            # A scheme-looking prefix is actually host:port (example.com:8080).
            text = "https://" + text
        else:
            raise BookmarkError("只支持 http 或 https 网址。", code="bookmark.error.scheme")
    else:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        hostname = parts.hostname
    except ValueError as exc:
        raise BookmarkError("网址格式无效。", code="bookmark.error.url_invalid") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise BookmarkError("只支持 http 或 https 网址。", code="bookmark.error.scheme")
    if not hostname:
        raise BookmarkError("网址格式无效。", code="bookmark.error.url_invalid")
    return text


def _validate_title(raw: str, url: str) -> str:
    if not isinstance(raw, str):
        raise BookmarkError("标题必须是文字。", code="bookmark.error.title_invalid")
    title = " ".join(raw.split())
    if not title:
        try:
            title = urlsplit(url).hostname or url
        except ValueError:
            title = url
    if len(title) > BOOKMARK_TITLE_MAX_LENGTH:
        raise BookmarkError(
            f"标题不能超过 {BOOKMARK_TITLE_MAX_LENGTH} 个字符。",
            code="bookmark.error.title_too_long",
        )
    return title


def _validate_description(raw: str) -> str:
    if not isinstance(raw, str):
        raise BookmarkError("简介必须是文字。", code="bookmark.error.description_invalid")
    text = raw.strip()
    if len(text) > BOOKMARK_DESCRIPTION_MAX_LENGTH:
        raise BookmarkError(
            f"简介不能超过 {BOOKMARK_DESCRIPTION_MAX_LENGTH} 个字符。",
            code="bookmark.error.description_too_long",
        )
    return text


class BookmarkService:
    """Stores URLs, titles, icons, descriptions, favorites, and tags locally."""

    def __init__(self, database: Database, paths: AppPaths, tag_service: TagService) -> None:
        self.database = database
        self.paths = paths
        self.tags = tag_service

    # ------------------------------------------------------------------ icons
    def _icon_directory(self) -> Path:
        directory = user_data_spec("bookmark-icons").path_for(self.paths)
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def icon_path(self, filename: str | None) -> Path | None:
        if not filename:
            return None
        if Path(filename).name != filename:
            return None
        return self._icon_directory() / filename

    def import_icon(self, source_path: Path | str) -> str:
        source = Path(source_path)
        if not source.is_file():
            raise BookmarkError("找不到选择的图标文件。", code="bookmark.error.icon_missing")
        try:
            if source.stat().st_size > BOOKMARK_ICON_MAX_SOURCE_BYTES:
                raise BookmarkError("图标文件不能超过 4 MB。", code="bookmark.error.icon_too_large")
        except OSError as exc:
            raise BookmarkError(
                "无法读取选择的图标文件。", code="bookmark.error.icon_invalid"
            ) from exc
        try:
            register_image_plugins()
            with open_image_bounded(source) as image:
                image.verify()
            with open_image_bounded(source) as source_image:
                converted = source_image.convert("RGBA")
                converted.thumbnail(
                    (BOOKMARK_ICON_SIZE, BOOKMARK_ICON_SIZE), Image.Resampling.LANCZOS
                )
                filename = f"{uuid.uuid4().hex}.png"
                target = self._icon_directory() / filename
                converted.save(target, "PNG")
        except (
            ImageTooLargeError,
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
            ValueError,
        ) as exc:
            raise BookmarkError(
                "图标必须是可读取的图片文件。", code="bookmark.error.icon_invalid"
            ) from exc
        return filename

    def _validate_icon_filename(self, filename: str | None) -> str | None:
        if filename is None:
            return None
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise BookmarkError("图标文件无效。", code="bookmark.error.icon_invalid")
        path = self._icon_directory() / filename
        if not path.is_file():
            raise BookmarkError("图标文件已经不存在。", code="bookmark.error.icon_missing")
        return filename

    def _delete_icon_file(self, filename: str | None) -> None:
        if not filename:
            return
        path = self.icon_path(filename)
        if path is None:
            return
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            logger.warning("Could not remove bookmark icon %s", path, exc_info=True)

    def discard_icon(self, filename: str | None) -> None:
        """Delete an imported icon that was never attached to a bookmark."""
        self._delete_icon_file(filename)

    # ------------------------------------------------------------------ CRUD
    def _tags_for(self, bookmark_id: int) -> tuple[ItemTag, ...]:
        return tuple(self.tags.tags_for_bookmark(bookmark_id))

    def _validated_tag_ids(self, connection, tag_ids: Iterable[int]) -> list[int]:
        ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        if not ids:
            return []
        placeholders = ", ".join("?" for _ in ids)
        rows = connection.execute(
            f"SELECT id FROM tags WHERE id IN ({placeholders})", ids
        ).fetchall()
        if len(rows) != len(ids):
            raise TagError(
                "一个或多个标签已经不存在，请重新打开标签列表。",
                code="tag.error.tag_missing",
            )
        return ids

    def _row_to_bookmark(self, row, tags: tuple[ItemTag, ...] | None = None) -> Bookmark:
        bookmark_id = int(row["id"])
        return Bookmark(
            id=bookmark_id,
            url=str(row["url"]),
            title=str(row["title"]),
            description=str(row["description"]),
            icon_filename=(str(row["icon_filename"]) if row["icon_filename"] else None),
            favorite=bool(row["favorite"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            tags=self._tags_for(bookmark_id) if tags is None else tags,
        )

    _SELECT = """
        SELECT id, url, title, description, icon_filename, favorite,
               created_at, updated_at
        FROM bookmarks
    """

    def get_bookmark(self, bookmark_id: int) -> Bookmark:
        with self.database.connection() as connection:
            row = connection.execute(self._SELECT + " WHERE id = ?", (int(bookmark_id),)).fetchone()
        if row is None:
            raise BookmarkError("这个书签已经不存在。", code="bookmark.error.missing")
        return self._row_to_bookmark(row)

    def create_bookmark(
        self,
        url: str,
        title: str = "",
        description: str = "",
        *,
        icon_filename: str | None = None,
        favorite: bool = False,
        tag_ids: Iterable[int] | None = None,
    ) -> Bookmark:
        normalized_url = normalize_bookmark_url(url)
        cleaned_title = _validate_title(title, normalized_url)
        cleaned_description = _validate_description(description)
        icon_filename = self._validate_icon_filename(icon_filename)
        now = _utc_now()
        with self.database.connection() as connection:
            tag_values = (
                self._validated_tag_ids(connection, tag_ids) if tag_ids is not None else None
            )
            cursor = connection.execute(
                """
                INSERT INTO bookmarks
                    (url, title, description, icon_filename, favorite,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized_url,
                    cleaned_title,
                    cleaned_description,
                    icon_filename,
                    int(bool(favorite)),
                    now,
                    now,
                ),
            )
            bookmark_id = int(cast(int, cursor.lastrowid))
            if tag_values is not None:
                for tag_id in tag_values:
                    connection.execute(
                        """
                        INSERT INTO bookmark_tags (bookmark_id, tag_id, created_at)
                        VALUES (?, ?, ?)
                        """,
                        (bookmark_id, tag_id, now),
                    )
            sync_bookmark(connection, bookmark_id)
            connection.commit()
        return self.get_bookmark(bookmark_id)

    def update_bookmark(
        self,
        bookmark_id: int,
        *,
        url: str,
        title: str,
        description: str,
        icon_filename: str | None,
        favorite: bool | None = None,
        tag_ids: Iterable[int] | None = None,
    ) -> Bookmark:
        current = self.get_bookmark(bookmark_id)
        normalized_url = normalize_bookmark_url(url)
        cleaned_title = _validate_title(title, normalized_url)
        cleaned_description = _validate_description(description)
        icon_filename = self._validate_icon_filename(icon_filename)
        now = _utc_now()
        with self.database.connection() as connection:
            try:
                tag_values = (
                    self._validated_tag_ids(connection, tag_ids) if tag_ids is not None else None
                )
                connection.execute(
                    """
                    UPDATE bookmarks
                    SET url = ?, title = ?, description = ?, icon_filename = ?,
                        favorite = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        normalized_url,
                        cleaned_title,
                        cleaned_description,
                        icon_filename,
                        int(current.favorite if favorite is None else bool(favorite)),
                        now,
                        current.id,
                    ),
                )
                if tag_values is not None:
                    connection.execute(
                        "DELETE FROM bookmark_tags WHERE bookmark_id = ?",
                        (current.id,),
                    )
                    for tag_id in tag_values:
                        connection.execute(
                            """
                            INSERT INTO bookmark_tags (bookmark_id, tag_id, created_at)
                            VALUES (?, ?, ?)
                            """,
                            (current.id, tag_id, now),
                        )
                sync_bookmark(connection, current.id)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        if current.icon_filename and current.icon_filename != icon_filename:
            self._delete_icon_file(current.icon_filename)
        return self.get_bookmark(current.id)

    def delete_bookmark(self, bookmark_id: int) -> None:
        current = self.get_bookmark(bookmark_id)
        with self.database.connection() as connection:
            connection.execute("DELETE FROM bookmarks WHERE id = ?", (current.id,))
            remove_entity(connection, "bookmark", current.id)
            connection.commit()
        self._delete_icon_file(current.icon_filename)

    def set_favorite(self, bookmark_id: int, favorite: bool) -> None:
        current = self.get_bookmark(bookmark_id)
        with self.database.connection() as connection:
            connection.execute(
                "UPDATE bookmarks SET favorite = ?, updated_at = ? WHERE id = ?",
                (int(bool(favorite)), _utc_now(), current.id),
            )
            connection.commit()

    # ------------------------------------------------------------------ queries
    def count_bookmarks(self) -> int:
        """Return the total number of saved bookmarks (no tag hydration)."""
        with self.database.connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM bookmarks").fetchone()
        return int(row["count"]) if row is not None else 0

    def list_bookmarks(
        self,
        query: str = "",
        *,
        tag_ids: Iterable[int] = (),
        tag_match: str = "any",
        excluded_tag_ids: Iterable[int] = (),
        favorites_only: bool = False,
        sort: str = "default",
    ) -> list[Bookmark]:
        if tag_match not in ("any", "all"):
            raise BookmarkError("标签匹配方式无效。", code="bookmark.error.tag_match")
        if sort not in BOOKMARK_SORTS:
            raise BookmarkError("排序方式无效。", code="bookmark.error.sort")
        selected_tag_ids = list(dict.fromkeys(int(tag_id) for tag_id in tag_ids))
        excluded_ids = list(dict.fromkeys(int(tag_id) for tag_id in excluded_tag_ids))
        clauses: list[str] = []
        parameters: list[object] = []
        text = query.strip()
        with self.database.connection() as connection:
            if text:
                fts_ids = search_entity_ids(connection, text, "bookmark")
                if fts_ids is not None:
                    if fts_ids:
                        placeholders = ", ".join("?" for _ in fts_ids)
                        clauses.append(f"bookmarks.id IN ({placeholders})")
                        parameters.extend(sorted(fts_ids))
                    else:
                        clauses.append("0")
                else:
                    pattern = f"%{escape_like(text)}%"
                    clauses.append(
                        "(bookmarks.title LIKE ? ESCAPE '\\' OR bookmarks.url LIKE ? ESCAPE '\\' "
                        "OR bookmarks.description LIKE ? ESCAPE '\\' "
                        "OR EXISTS (SELECT 1 FROM bookmark_tags JOIN tags "
                        "ON tags.id = bookmark_tags.tag_id "
                        "WHERE bookmark_tags.bookmark_id = bookmarks.id "
                        "AND tags.name LIKE ? ESCAPE '\\') "
                        "OR EXISTS (SELECT 1 FROM bookmark_tags JOIN tag_aliases "
                        "ON tag_aliases.tag_id = bookmark_tags.tag_id "
                        "WHERE bookmark_tags.bookmark_id = bookmarks.id "
                        "AND tag_aliases.alias LIKE ? ESCAPE '\\'))"
                    )
                    parameters.extend((pattern, pattern, pattern, pattern, pattern))
            if favorites_only:
                clauses.append("bookmarks.favorite = 1")
            if selected_tag_ids:
                descendant_sets = descendant_tag_sets(connection, selected_tag_ids)
                if tag_match == "all":
                    for root in selected_tag_ids:
                        subtree = sorted(descendant_sets.get(root, {root}))
                        placeholders = ", ".join("?" for _ in subtree)
                        clauses.append(
                            "EXISTS (SELECT 1 FROM bookmark_tags "
                            "WHERE bookmark_tags.bookmark_id = bookmarks.id "
                            f"AND bookmark_tags.tag_id IN ({placeholders}))"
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
                            "EXISTS (SELECT 1 FROM bookmark_tags "
                            "WHERE bookmark_tags.bookmark_id = bookmarks.id "
                            f"AND bookmark_tags.tag_id IN ({placeholders}))"
                        )
                        parameters.extend(all_ids)
                    else:
                        clauses.append("0")
            if excluded_ids:
                excluded_sets = descendant_tag_sets(connection, excluded_ids)
                excluded_all = (
                    sorted(set().union(*(values for values in excluded_sets.values())))
                    if excluded_sets
                    else []
                )
                if excluded_all:
                    placeholders = ", ".join("?" for _ in excluded_all)
                    clauses.append(
                        "NOT EXISTS (SELECT 1 FROM bookmark_tags "
                        "WHERE bookmark_tags.bookmark_id = bookmarks.id "
                        f"AND bookmark_tags.tag_id IN ({placeholders}))"
                    )
                    parameters.extend(excluded_all)
            sql = self._SELECT
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            rows = connection.execute(sql, parameters).fetchall()
        tags_by_bookmark = self.tags.tags_for_bookmarks([int(row["id"]) for row in rows])
        bookmarks = [
            self._row_to_bookmark(row, tags_by_bookmark.get(int(row["id"]), ())) for row in rows
        ]
        if sort in ("default", "recent"):
            bookmarks.sort(key=lambda bookmark: (bookmark.created_at, bookmark.id), reverse=True)
        elif sort == "modified":
            bookmarks.sort(key=lambda bookmark: (bookmark.updated_at, bookmark.id), reverse=True)
        elif sort == "modified_asc":
            bookmarks.sort(key=lambda bookmark: (bookmark.updated_at, bookmark.id))
        elif sort == "title":
            bookmarks.sort(key=lambda bookmark: (bookmark.title.casefold(), bookmark.id))
        elif sort == "title_desc":
            bookmarks.sort(
                key=lambda bookmark: (bookmark.title.casefold(), bookmark.id), reverse=True
            )
        elif sort == "favorite_last":
            bookmarks.sort(
                key=lambda bookmark: (
                    1 if bookmark.favorite else 0,
                    bookmark.title.casefold(),
                    bookmark.id,
                )
            )
        else:  # favorite_first
            bookmarks.sort(
                key=lambda bookmark: (
                    0 if bookmark.favorite else 1,
                    bookmark.title.casefold(),
                    bookmark.id,
                )
            )
        return bookmarks
