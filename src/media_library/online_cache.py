"""Persistent cache for online metadata candidate searches.

Separate from the DLsite work cache, which has its own 30-day TTL, retry,
cooldown and settings statistics. Cache failures are always non-fatal.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from .cache_contract import ONLINE_SEARCH_CACHE_VERSION, cache_key
from .database import Database
from .metadata.models import MetadataCandidate

logger = logging.getLogger(__name__)
ONLINE_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
ONLINE_CACHE_VERSION = ONLINE_SEARCH_CACHE_VERSION


@dataclass(frozen=True, slots=True)
class OnlineCacheStats:
    total: int
    fresh: int


class OnlineSearchCache:
    """Store candidate lists keyed by provider, normalized term, category, language."""

    def __init__(
        self,
        database: Database,
        *,
        ttl_seconds: float = ONLINE_CACHE_TTL_SECONDS,
    ) -> None:
        self.database = database
        self.ttl_seconds = max(0.0, float(ttl_seconds))

    @staticmethod
    def make_key(provider_id: str, term: str, category: str, language: str) -> str:
        normalized = " ".join(str(term).split()).casefold()
        return cache_key(
            "online.search",
            ONLINE_CACHE_VERSION,
            str(provider_id),
            normalized,
            str(category),
            str(language),
        )

    def get(self, cache_key: str) -> list[MetadataCandidate] | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT candidates_json, fetched_at FROM online_metadata_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        except sqlite3.Error:
            logger.exception("Could not read the online metadata cache")
            return None
        finally:
            connection.close()
        if row is None:
            return None
        try:
            fetched = datetime.fromisoformat(str(row["fetched_at"]))
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=UTC)
            age = (datetime.now(UTC) - fetched).total_seconds()
        except TypeError, ValueError:
            age = self.ttl_seconds + 1
        if age > self.ttl_seconds:
            return None
        try:
            payload = json.loads(str(row["candidates_json"]))
            if not isinstance(payload, list):
                return None
            candidates: list[MetadataCandidate] = []
            for item in payload:
                if not isinstance(item, dict):
                    continue
                candidates.append(
                    MetadataCandidate(
                        provider_id=str(item["provider_id"]),
                        provider_item_id=str(item["provider_item_id"]),
                        confidence=int(item.get("confidence", 0)),
                        reason=str(item.get("reason", "")),
                        title=item.get("title"),
                        original_title=item.get("original_title"),
                        creator=item.get("creator"),
                        release_date=item.get("release_date"),
                        description=item.get("description"),
                        source_url=item.get("source_url"),
                        artists=item.get("artists"),
                        voice_actors=item.get("voice_actors"),
                        cover_url=item.get("cover_url"),
                    )
                )
            return candidates
        except KeyError, TypeError, ValueError, OverflowError:
            logger.warning("Ignoring malformed online metadata cache entry %s", cache_key)
            return None

    def put(
        self,
        cache_key: str,
        *,
        provider_id: str,
        query_text: str,
        category: str,
        language: str,
        candidates: Sequence[MetadataCandidate],
    ) -> None:
        try:
            payload = json.dumps(
                [asdict(candidate) for candidate in candidates],
                ensure_ascii=False,
            )
            fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
            connection = self.database.connect()
            try:
                connection.execute(
                    """
                    INSERT INTO online_metadata_cache
                        (cache_key, provider_id, query_text, category, language,
                         candidates_json, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        provider_id = excluded.provider_id,
                        query_text = excluded.query_text,
                        category = excluded.category,
                        language = excluded.language,
                        candidates_json = excluded.candidates_json,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        cache_key,
                        provider_id,
                        query_text[:300],
                        category,
                        language,
                        payload,
                        fetched_at,
                    ),
                )
                connection.commit()
            finally:
                connection.close()
        except sqlite3.Error, TypeError, ValueError:
            logger.exception("Could not persist the online metadata cache")

    def clear(self) -> int:
        connection = self.database.connect()
        try:
            cursor = connection.execute("DELETE FROM online_metadata_cache")
            connection.commit()
            return int(cursor.rowcount)
        finally:
            connection.close()

    def stats(self) -> OnlineCacheStats:
        connection = self.database.connect()
        try:
            rows = connection.execute("SELECT fetched_at FROM online_metadata_cache").fetchall()
        except sqlite3.Error:
            logger.exception("Could not count the online metadata cache")
            return OnlineCacheStats(total=0, fresh=0)
        finally:
            connection.close()
        now = datetime.now(UTC)
        cutoff = now - timedelta(seconds=self.ttl_seconds)
        fresh = 0
        for row in rows:
            try:
                fetched = datetime.fromisoformat(str(row["fetched_at"]))
                if fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=UTC)
                if fetched >= cutoff:
                    fresh += 1
            except TypeError, ValueError:
                continue
        return OnlineCacheStats(total=len(rows), fresh=fresh)
