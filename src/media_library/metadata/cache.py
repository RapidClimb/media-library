"""Persistent success/error cache and rate-limit cooldown for DLsite metadata."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..cache_contract import DLSITE_METADATA_CACHE_VERSION
from ..database import Database
from .dlsite_online import DlsiteFetchError, DlsiteWork

logger = logging.getLogger(__name__)

PROVIDER_ID = "dlsite"
DEFAULT_CACHE_TTL_DAYS = 30
DEFAULT_COOLDOWN_SECONDS = 60
_COOLDOWN_UNTIL_KEY = "metadata_cooldown_until"
_COOLDOWN_REASON_KEY = "metadata_cooldown_reason"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


@dataclass(frozen=True, slots=True)
class DlsiteCacheEntry:
    product_id: str
    work: DlsiteWork | None
    fetched_at: datetime | None
    last_error: str | None
    error_code: str | None

    def is_fresh(self, ttl_days: int, *, now: datetime | None = None) -> bool:
        if self.work is None or self.fetched_at is None:
            return False
        current = now or _utc_now()
        return current - self.fetched_at <= timedelta(days=max(1, ttl_days))


@dataclass(frozen=True, slots=True)
class MetadataCacheStats:
    total: int
    cached: int
    failed: int


class DlsiteMetadataCache:
    """Small SQLite-backed cache keyed by ``(dlsite, RJ code)``."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self, product_id: str) -> DlsiteCacheEntry | None:
        code = product_id.strip().upper()
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT provider_item_id, payload_json, fetched_at, last_error, error_code
                FROM metadata_cache
                WHERE provider_id = ? AND provider_item_id = ?
                """,
                (PROVIDER_ID, code),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        work: DlsiteWork | None = None
        raw_payload = row["payload_json"]
        if raw_payload:
            try:
                parsed = json.loads(raw_payload)
                if isinstance(parsed, dict):
                    nested_work = parsed.get("work")
                    if isinstance(nested_work, dict):
                        stored_version = str(parsed.get("cache_version") or "")
                        if stored_version != DLSITE_METADATA_CACHE_VERSION:
                            logger.warning(
                                "Ignoring cached DLsite work with cache version %s",
                                stored_version,
                            )
                        else:
                            work = DlsiteWork.from_payload(nested_work)
                    elif DLSITE_METADATA_CACHE_VERSION == "1":
                        # Backward compatibility: v1 legacy rows stored the work dict directly.
                        work = DlsiteWork.from_payload(parsed)
                    else:
                        logger.warning(
                            "Ignoring legacy cached DLsite work after cache version change"
                        )
                    if work is not None and work.product_id.upper() != code:
                        logger.warning("Ignoring cached DLsite work with mismatched product id")
                        work = None
            except ValueError, TypeError, DlsiteFetchError:
                logger.warning("Ignoring unreadable cached DLsite work for %s", code)
        return DlsiteCacheEntry(
            product_id=code,
            work=work,
            fetched_at=_parse_timestamp(row["fetched_at"]),
            last_error=row["last_error"],
            error_code=row["error_code"],
        )

    def put_success(self, work: DlsiteWork) -> None:
        now_text = _utc_now().isoformat(timespec="seconds")
        payload_text = json.dumps(
            {
                "cache_version": DLSITE_METADATA_CACHE_VERSION,
                "work": work.to_payload(),
            },
            ensure_ascii=False,
        )
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO metadata_cache (
                        provider_id, provider_item_id, payload_json, fetched_at,
                        last_error, error_code
                    ) VALUES (?, ?, ?, ?, NULL, NULL)
                    ON CONFLICT(provider_id, provider_item_id) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        fetched_at = excluded.fetched_at,
                        last_error = NULL,
                        error_code = NULL
                    """,
                    (PROVIDER_ID, work.product_id.upper(), payload_text, now_text),
                )
        finally:
            connection.close()

    def put_error(self, product_id: str, code: str, message: str) -> None:
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO metadata_cache (
                        provider_id, provider_item_id, last_error, error_code
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(provider_id, provider_item_id) DO UPDATE SET
                        last_error = excluded.last_error,
                        error_code = excluded.error_code
                    """,
                    (
                        PROVIDER_ID,
                        product_id.strip().upper(),
                        message[:1000],
                        code[:60],
                    ),
                )
        finally:
            connection.close()

    def stats(self) -> MetadataCacheStats:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN payload_json IS NOT NULL THEN 1 ELSE 0 END) AS cached,
                       SUM(CASE WHEN last_error IS NOT NULL THEN 1 ELSE 0 END) AS failed
                FROM metadata_cache
                WHERE provider_id = ?
                """,
                (PROVIDER_ID,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return MetadataCacheStats(0, 0, 0)
        return MetadataCacheStats(
            total=int(row["total"] or 0),
            cached=int(row["cached"] or 0),
            failed=int(row["failed"] or 0),
        )

    def clear(self) -> int:
        connection = self.database.connect()
        try:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM metadata_cache WHERE provider_id = ?", (PROVIDER_ID,)
                )
                return int(cursor.rowcount)
        finally:
            connection.close()

    # ------------------------------------------------------------------ rate-limit cooldown
    def set_cooldown(self, code: str, seconds: int = DEFAULT_COOLDOWN_SECONDS) -> None:
        until = (_utc_now() + timedelta(seconds=max(1, seconds))).isoformat(timespec="seconds")
        connection = self.database.connect()
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO app_meta(key, value) VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (_COOLDOWN_UNTIL_KEY, until),
                )
                connection.execute(
                    """
                    INSERT INTO app_meta(key, value) VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (_COOLDOWN_REASON_KEY, code),
                )
        finally:
            connection.close()

    def active_cooldown(self) -> tuple[bool, str]:
        """Return ``(active, reason)`` if the persisted cooldown has not expired."""
        connection = self.database.connect()
        try:
            rows = connection.execute(
                "SELECT key, value FROM app_meta WHERE key IN (?, ?)",
                (_COOLDOWN_UNTIL_KEY, _COOLDOWN_REASON_KEY),
            ).fetchall()
        finally:
            connection.close()
        values = {str(row["key"]): str(row["value"]) for row in rows}
        until = _parse_timestamp(values.get(_COOLDOWN_UNTIL_KEY))
        if until is None:
            return False, ""
        if _utc_now() >= until:
            return False, ""
        return True, values.get(_COOLDOWN_REASON_KEY) or "rate_limited"
