"""Apply DLsite product metadata only to newly indexed eligible library items."""

from __future__ import annotations

import io
import logging
import os
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ..database import Database
from ..paths import AppPaths
from ..tagging import TagError, TagService
from .covers import cover_filename
from .dlsite_online import (
    DLSITE_CATEGORIES,
    DlsiteCancelled,
    DlsiteFetchError,
    DlsiteOnlineClient,
    DlsiteRateLimited,
    DlsiteWork,
    extract_item_rj_code,
)
from .service import MetadataService

logger = logging.getLogger(__name__)

DLSITE_TAG_KIND = "dlsite_genres"
DLSITE_TAG_COLOR = "#7fc8ff"
DLSITE_COVER_MAX_DIMENSION = 640


@dataclass(frozen=True, slots=True)
class DlsiteSyncTarget:
    item_id: int
    rj_code: str
    category: str


@dataclass(frozen=True, slots=True)
class DlsiteSyncFailure:
    item_id: int
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class DlsiteSyncReport:
    total: int
    updated: tuple[int, ...] = ()
    failed: tuple[DlsiteSyncFailure, ...] = ()
    skipped: tuple[int, ...] = ()
    stop_reason: str | None = None


class DlsiteMetadataSync:
    """Fetch and persist metadata for a closed set of newly added items.

    Eligibility is intentionally narrow: new item id, category in
    games/anime/voice, exactly one RJ code in the item's own title/name, and no
    existing metadata link. The caller passes only newly indexed ids.
    """

    def __init__(
        self,
        database: Database,
        metadata: MetadataService,
        tags: TagService,
        paths: AppPaths,
        *,
        client: DlsiteOnlineClient | None = None,
        categories: Iterable[str] = DLSITE_CATEGORIES,
    ) -> None:
        self.database = database
        self.metadata = metadata
        self.tags = tags
        self.paths = paths
        if client is None:
            proxy = os.environ.get("MEDIA_LIBRARY_METADATA_PROXY") or None
            client = DlsiteOnlineClient(proxy=proxy)
        self.client = client
        self.categories = frozenset(categories)

    # ------------------------------------------------------------------ eligibility
    def _target_from_row(self, row) -> DlsiteSyncTarget | None:
        rj_code = extract_item_rj_code(str(row["title"]), str(row["name"]))
        if rj_code is None:
            return None
        return DlsiteSyncTarget(
            item_id=int(row["id"]),
            rj_code=rj_code,
            category=str(row["category"]),
        )

    def eligible_targets(self, new_item_ids: Sequence[int]) -> list[DlsiteSyncTarget]:
        ids = list(dict.fromkeys(int(item_id) for item_id in new_item_ids))
        if not ids:
            return []
        placeholders = ", ".join("?" for _ in ids)
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT library_items.id, library_items.category, library_items.name,
                       library_items.title,
                       item_metadata_links.item_id AS metadata_item_id
                FROM library_items
                LEFT JOIN item_metadata_links
                    ON item_metadata_links.item_id = library_items.id
                WHERE library_items.id IN ({placeholders})
                ORDER BY library_items.id
                """,
                ids,
            ).fetchall()
        finally:
            connection.close()
        targets: list[DlsiteSyncTarget] = []
        for row in rows:
            if str(row["category"]) not in self.categories:
                continue
            if row["metadata_item_id"] is not None:
                continue
            rj_code = extract_item_rj_code(str(row["title"]), str(row["name"]))
            if rj_code is None:
                continue
            targets.append(
                DlsiteSyncTarget(
                    item_id=int(row["id"]),
                    rj_code=rj_code,
                    category=str(row["category"]),
                )
            )
        return targets

    def target_for_item(self, item_id: int) -> DlsiteSyncTarget | None:
        """Return this item's target when its category and single RJ code qualify."""
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT id, category, name, title FROM library_items WHERE id = ?",
                (int(item_id),),
            ).fetchone()
        finally:
            connection.close()
        if row is None or str(row["category"]) not in self.categories:
            return None
        return self._target_from_row(row)

    def _all_candidates(self):
        categories = sorted(self.categories)
        placeholders = ", ".join("?" for _ in categories)
        connection = self.database.connect()
        try:
            return connection.execute(
                f"""
                SELECT library_items.id, library_items.category, library_items.name,
                       library_items.title,
                       EXISTS (
                           SELECT 1 FROM item_metadata_fields
                           WHERE item_metadata_fields.item_id = library_items.id
                             AND item_metadata_fields.origin = 'provider'
                       ) AS has_provider_fields,
                       item_metadata_links.item_id AS metadata_item_id
                FROM library_items
                LEFT JOIN item_metadata_links
                    ON item_metadata_links.item_id = library_items.id
                WHERE library_items.category IN ({placeholders})
                ORDER BY library_items.id
                """,
                categories,
            ).fetchall()
        finally:
            connection.close()

    def full_targets(self) -> list[DlsiteSyncTarget]:
        """All qualifying items, whether or not metadata was fetched before."""
        targets: list[DlsiteSyncTarget] = []
        for row in self._all_candidates():
            target = self._target_from_row(row)
            if target is not None:
                targets.append(target)
        return targets

    def new_media_targets(self) -> list[DlsiteSyncTarget]:
        """Qualifying items without fetched provider metadata (new or not yet fetched)."""
        targets: list[DlsiteSyncTarget] = []
        for row in self._all_candidates():
            if row["has_provider_fields"]:
                continue
            target = self._target_from_row(row)
            if target is not None:
                targets.append(target)
        return targets

    def _item_needs_sync(self, item_id: int, *, allow_linked: bool = False) -> bool:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT library_items.id, library_items.category, library_items.name,
                       library_items.title,
                       item_metadata_links.item_id AS metadata_item_id
                FROM library_items
                LEFT JOIN item_metadata_links
                    ON item_metadata_links.item_id = library_items.id
                WHERE library_items.id = ?
                """,
                (int(item_id),),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return False
        if row["metadata_item_id"] is not None and not allow_linked:
            return False
        if str(row["category"]) not in self.categories:
            return False
        return extract_item_rj_code(str(row["title"]), str(row["name"])) is not None

    # ------------------------------------------------------------------ persistence
    def _ensure_genre_tags(self, genres: Sequence[str]) -> list[int]:
        existing = {tag.name.casefold(): tag for tag in self.tags.list_tags()}
        ids: list[int] = []
        for raw in genres:
            cleaned = " ".join(str(raw).split())
            if not cleaned:
                continue
            key = cleaned.casefold()
            tag = existing.get(key)
            if tag is None:
                try:
                    tag = self.tags.create_tag(cleaned, DLSITE_TAG_KIND, DLSITE_TAG_COLOR)
                except TagError as exc:
                    logger.warning("Skipping DLsite genre %r: %s", cleaned, exc)
                    continue
                existing[key] = tag
            if tag.id not in ids:
                ids.append(tag.id)
        return ids

    def _save_cover(self, work: DlsiteWork, *, cancel_event: threading.Event | None) -> Path | None:
        if not work.cover_url:
            return None
        target = self.paths.covers_dir / cover_filename("dlsite", work.product_id)
        if target.is_file():
            return target
        data = self.client.download_cover(work.cover_url, cancel_event=cancel_event)
        temp_path = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                converted = image.convert("RGB")
                converted.thumbnail(
                    (DLSITE_COVER_MAX_DIMENSION, DLSITE_COVER_MAX_DIMENSION),
                    Image.Resampling.LANCZOS,
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                converted.save(temp_path, "JPEG", quality=88)
            os.replace(temp_path, target)
        except (UnidentifiedImageError, OSError, ValueError):
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return target

    def _apply_work(
        self,
        item_id: int,
        work: DlsiteWork,
        *,
        cancel_event: threading.Event | None,
    ) -> None:
        self.metadata.apply_candidate(item_id, work.to_candidate())
        try:
            tag_ids = self._ensure_genre_tags(work.genres)
            self.tags.set_metadata_tags(item_id, tag_ids)
        except Exception:
            logger.exception("Could not store DLsite genres for item %s", item_id)
        try:
            self._save_cover(work, cancel_event=cancel_event)
        except DlsiteCancelled:
            logger.info("Cover download cancelled for item %s", item_id)
        except Exception:
            logger.exception("Could not store DLsite cover for item %s", item_id)

    # ------------------------------------------------------------------ worker body
    def sync(
        self,
        targets: Sequence[DlsiteSyncTarget],
        *,
        force: bool = False,
        cancel_event: threading.Event | None = None,
        on_updated: Callable[[int], None] | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        on_started: Callable[[DlsiteSyncTarget], None] | None = None,
    ) -> DlsiteSyncReport:
        """Fetch targets sequentially; stop at the first 403/429/cancellation."""
        items = list(targets)
        total = len(items)
        updated: list[int] = []
        failed: list[DlsiteSyncFailure] = []
        skipped: list[int] = []
        stop_reason: str | None = None
        processed = 0
        for index, target in enumerate(items):
            if cancel_event is not None and cancel_event.is_set():
                stop_reason = "cancelled"
                skipped.extend(item.item_id for item in items[index:])
                break
            if not self._item_needs_sync(target.item_id, allow_linked=force):
                skipped.append(target.item_id)
                processed += 1
                if on_progress is not None:
                    on_progress(processed, total)
                continue
            if on_started is not None:
                on_started(target)
            try:
                work = self.client.fetch_work(target.rj_code, cancel_event=cancel_event)
                if work.product_id.upper() != target.rj_code.upper():
                    raise DlsiteFetchError("DLsite product id did not match the RJ code")
            except DlsiteCancelled as exc:
                stop_reason = "cancelled"
                skipped.extend(item.item_id for item in items[index:])
                logger.info("DLsite metadata lookup cancelled: %s", exc)
                break
            except DlsiteRateLimited as exc:
                failed.append(DlsiteSyncFailure(target.item_id, exc.code, str(exc)))
                stop_reason = exc.code
                skipped.extend(item.item_id for item in items[index + 1 :])
                logger.warning("DLsite metadata lookup stopped for %s: %s", target.rj_code, exc)
                break
            except DlsiteFetchError as exc:
                failed.append(DlsiteSyncFailure(target.item_id, exc.code, str(exc)))
                logger.warning("DLsite metadata failed for %s: %s", target.rj_code, exc)
                processed += 1
                if on_progress is not None:
                    on_progress(processed, total)
                continue
            except Exception as exc:  # keep one malformed answer from stopping the queue
                logger.exception("Unexpected DLsite metadata error for %s", target.rj_code)
                failed.append(DlsiteSyncFailure(target.item_id, "error", str(exc)))
                processed += 1
                if on_progress is not None:
                    on_progress(processed, total)
                continue
            try:
                self._apply_work(target.item_id, work, cancel_event=cancel_event)
            except Exception as exc:
                logger.exception("Could not apply DLsite metadata for item %s", target.item_id)
                failed.append(DlsiteSyncFailure(target.item_id, "apply_error", str(exc)))
                processed += 1
                if on_progress is not None:
                    on_progress(processed, total)
                continue
            updated.append(target.item_id)
            processed += 1
            logger.info(
                "DLsite metadata applied: item=%s rj=%s genres=%s cover=%s",
                target.item_id,
                target.rj_code,
                len(work.genres),
                bool(work.cover_url),
            )
            if on_updated is not None:
                on_updated(target.item_id)
            if on_progress is not None:
                on_progress(processed, total)
        return DlsiteSyncReport(
            total=total,
            updated=tuple(updated),
            failed=tuple(failed),
            skipped=tuple(skipped),
            stop_reason=stop_reason,
        )
