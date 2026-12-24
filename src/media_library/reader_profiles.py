"""Per-series / per-item comic reader memory (N-03).

Each library item (a library entry) and each derived series key can carry a
sparse override of the five comic reading preferences (``direction``,
``layout``, ``fit``, ``webtoon``, ``immersive``).  Only fields the reader
changed by hand are stored in ``reader_profiles.profile_json``; everything else
keeps following the next layer, so the effective profile is merged per field:
item override > series override > global defaults (``AppSettings``).

Write-back rules (decided 2026-12-24, see ROADMAP N-03):

* changing a field that already has an item override updates that item row;
* otherwise the change joins the series row when a series key exists;
* ``item_only`` or a missing series key writes the item row instead;
* a dialog without a library item (``item_id is None``) is session-only.

Series keys are derived from the library item's title (falling back to its
name) by stripping trailing volume / episode markers and normalizing with
NFKC + casefold, so sibling volumes such as "某作品 第1卷" and "某作品 第2话"
share one series row.  Series rows have no foreign-key owner and are kept
when a single item is deleted; the reader clears them through the explicit
menu entries only.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import unicodedata
from collections.abc import Mapping
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from .comic_layout import (
    COMIC_DIRECTIONS,
    COMIC_FITS,
    COMIC_LAYOUTS,
    DEFAULT_COMIC_DIRECTION,
    DEFAULT_COMIC_FIT,
    DEFAULT_COMIC_LAYOUT,
)
from .database import Database

logger = logging.getLogger(__name__)

READER_PROFILE_FIELDS: tuple[str, ...] = (
    "direction",
    "layout",
    "fit",
    "webtoon",
    "immersive",
)
SCOPE_NONE = ""
SCOPE_SESSION = "session"
SCOPE_ITEM = "item"
SCOPE_SERIES = "series"

_FALLBACK_DEFAULTS: dict[str, Any] = {
    "direction": DEFAULT_COMIC_DIRECTION,
    "layout": DEFAULT_COMIC_LAYOUT,
    "fit": DEFAULT_COMIC_FIT,
    "webtoon": False,
    "immersive": True,
}

_TRAILING_SEPARATORS = re.compile(r"[\s\-–—_:：·、,，.]+$")
_VOLUME_SUFFIXES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"第\s*[0-9０-９一二三四五六七八九十百千零〇两]+\s*"
        r"(?:巻|卷|冊|册|話|话|回|集|部|篇|季|期)$"
    ),
    re.compile(r"(?:vol(?:ume)?\.?|v)\s*[0-9０-９]+$", re.IGNORECASE),
    re.compile(r"[#＃]\s*[0-9０-９]+$"),
    re.compile(r"[\(（\[【]\s*[0-9０-９]+\s*[\)）\]】]$"),
    re.compile(r"[\s\-–—_.·]\s*[0-9０-９]{1,3}$"),
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _normalize_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip()


def _strip_trailing_markers(text: str) -> str:
    """Remove trailing volume / episode markers without emptying the title."""
    base = text.strip()
    for _ in range(4):
        candidate = _TRAILING_SEPARATORS.sub("", base)
        for pattern in _VOLUME_SUFFIXES:
            match = pattern.search(candidate)
            if match is not None and match.start() > 0:
                candidate = candidate[: match.start()]
                break
        candidate = candidate.strip()
        if not candidate or candidate == base:
            break
        base = candidate
    return base


def series_key_for_title(title: object) -> str | None:
    """Derive the normalized series key for a library item title, if any."""
    if not isinstance(title, str):
        return None
    text = _normalize_text(title)
    if not text:
        return None
    base = _strip_trailing_markers(text)
    key = " ".join(base.split())
    if not key:
        return None
    return key.casefold()


def _lookup_key(series_key: object) -> str:
    if not isinstance(series_key, str):
        return ""
    text = _normalize_text(series_key)
    return " ".join(text.split()).casefold() if text else ""


def _normalize_value(field: str, value: object) -> tuple[bool, Any]:
    """Validate one preference value; returns ``(ok, normalized)``."""
    if field == "direction":
        if isinstance(value, str) and value in COMIC_DIRECTIONS:
            return True, value
        return False, None
    if field == "layout":
        if isinstance(value, str) and value in COMIC_LAYOUTS:
            return True, value
        return False, None
    if field == "fit":
        if isinstance(value, str) and value in COMIC_FITS:
            return True, value
        return False, None
    if field in ("webtoon", "immersive"):
        if isinstance(value, bool):
            return True, value
        return False, None
    return False, None


def parse_profile_json(raw: object) -> dict[str, Any]:
    """Parse one stored profile defensively into a sparse, validated dict."""
    if not isinstance(raw, str) or not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    profile: dict[str, Any] = {}
    for field in READER_PROFILE_FIELDS:
        if field not in data:
            continue
        ok, normalized = _normalize_value(field, data[field])
        if ok:
            profile[field] = normalized
    return profile


def _dump_profile(profile: Mapping[str, Any]) -> str:
    return json.dumps(dict(profile), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class ReaderProfileService:
    """Read / write sparse reader overrides stored in ``reader_profiles``."""

    def __init__(self, database: Database) -> None:
        self.database = database

    # ------------------------------------------------------------------ reads

    def series_key_for_item(self, item_id: object) -> str | None:
        """Series key derived from a library item's title (falling back to name)."""
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return None
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT title, name FROM library_items WHERE id = ?", (item_id,)
            ).fetchone()
        if row is None:
            return None
        title = str(row["title"] or "").strip()
        if not title:
            title = str(row["name"] or "")
        return series_key_for_title(title)

    def get_item_profile(self, item_id: object) -> dict[str, Any]:
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return {}
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT profile_json FROM reader_profiles WHERE item_id = ?", (item_id,)
            ).fetchone()
        return {} if row is None else parse_profile_json(row["profile_json"])

    def get_series_profile(self, series_key: object) -> dict[str, Any]:
        key = _lookup_key(series_key)
        if not key:
            return {}
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT profile_json FROM reader_profiles WHERE item_id IS NULL AND series_key = ?",
                (key,),
            ).fetchone()
        return {} if row is None else parse_profile_json(row["profile_json"])

    def has_item_profile(self, item_id: object) -> bool:
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return False
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM reader_profiles WHERE item_id = ? LIMIT 1", (item_id,)
            ).fetchone()
        return row is not None

    def has_series_profile(self, series_key: object) -> bool:
        key = _lookup_key(series_key)
        if not key:
            return False
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM reader_profiles WHERE item_id IS NULL AND series_key = ? LIMIT 1",
                (key,),
            ).fetchone()
        return row is not None

    def effective_profile(
        self,
        defaults: Mapping[str, Any],
        *,
        item_id: int | None = None,
        series_key: str | None = None,
    ) -> dict[str, Any]:
        """Merge item override > series override > defaults, field by field."""
        merged: dict[str, Any] = {}
        for field in READER_PROFILE_FIELDS:
            ok, normalized = _normalize_value(field, defaults.get(field))
            merged[field] = normalized if ok else _FALLBACK_DEFAULTS[field]
        key = _lookup_key(series_key)
        with self.database.connection() as connection:
            if key:
                row = connection.execute(
                    "SELECT profile_json FROM reader_profiles "
                    "WHERE item_id IS NULL AND series_key = ?",
                    (key,),
                ).fetchone()
                if row is not None:
                    merged.update(parse_profile_json(row["profile_json"]))
            if isinstance(item_id, int) and not isinstance(item_id, bool):
                row = connection.execute(
                    "SELECT profile_json FROM reader_profiles WHERE item_id = ?", (item_id,)
                ).fetchone()
                if row is not None:
                    merged.update(parse_profile_json(row["profile_json"]))
        return merged

    # ------------------------------------------------------------------ writes

    def write_preference(
        self,
        *,
        item_id: int | None,
        series_key: str | None,
        field: str,
        value: object,
        item_only: bool = False,
    ) -> str:
        """Apply one manual change using the N-03 write-back rules.

        Returns the scope written (``"item"``, ``"series"``), ``"session"`` for
        a dialog without a library item, or ``""`` when the field / value is
        invalid and nothing was written.
        """
        if field not in READER_PROFILE_FIELDS:
            return SCOPE_NONE
        ok, normalized = _normalize_value(field, value)
        if not ok:
            return SCOPE_NONE
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return SCOPE_SESSION
        key = _lookup_key(series_key)
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT profile_json FROM reader_profiles WHERE item_id = ?", (item_id,)
            ).fetchone()
            item_profile = {} if row is None else parse_profile_json(row["profile_json"])
            if field in item_profile or item_only or not key:
                scope = SCOPE_ITEM
                item_profile[field] = normalized
                self._store(connection, item_id=item_id, series_key=None, profile=item_profile)
            else:
                scope = SCOPE_SERIES
                series_row = connection.execute(
                    "SELECT profile_json FROM reader_profiles "
                    "WHERE item_id IS NULL AND series_key = ?",
                    (key,),
                ).fetchone()
                series_profile = (
                    {} if series_row is None else parse_profile_json(series_row["profile_json"])
                )
                series_profile[field] = normalized
                self._store(connection, item_id=None, series_key=key, profile=series_profile)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return scope

    @staticmethod
    def _store(
        connection: sqlite3.Connection,
        *,
        item_id: int | None,
        series_key: str | None,
        profile: Mapping[str, Any],
    ) -> None:
        payload = _dump_profile(profile)
        now = _utc_now()
        if item_id is not None:
            cursor = connection.execute(
                "UPDATE reader_profiles SET profile_json = ?, updated_at = ? WHERE item_id = ?",
                (payload, now, item_id),
            )
            if cursor.rowcount == 0:
                connection.execute(
                    "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
                    "VALUES (?, NULL, ?, ?)",
                    (item_id, payload, now),
                )
            return
        cursor = connection.execute(
            "UPDATE reader_profiles SET profile_json = ?, updated_at = ? "
            "WHERE item_id IS NULL AND series_key = ?",
            (payload, now, series_key),
        )
        if cursor.rowcount == 0:
            connection.execute(
                "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
                "VALUES (NULL, ?, ?, ?)",
                (series_key, payload, now),
            )

    def clear_item_profile(self, item_id: object) -> bool:
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            return False
        with closing(self.database.connect()) as connection:
            try:
                cursor = connection.execute(
                    "DELETE FROM reader_profiles WHERE item_id = ?", (item_id,)
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return cursor.rowcount > 0

    def clear_series_profile(self, series_key: object) -> bool:
        key = _lookup_key(series_key)
        if not key:
            return False
        with closing(self.database.connect()) as connection:
            try:
                cursor = connection.execute(
                    "DELETE FROM reader_profiles WHERE item_id IS NULL AND series_key = ?",
                    (key,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return cursor.rowcount > 0
