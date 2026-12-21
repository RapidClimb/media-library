"""Local metadata candidate discovery, confirmation, and cover cache updates.

The service is the bridge between the read-only parsers in ``local_sources``
and the database.  It never writes metadata on its own: ``probe`` only reads
files and refreshes the stored *relative path* of a local cover, while
``apply_candidate`` is called only after the user confirms fields in the UI.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..database import Database
from ..path_identity import natural_key
from ..paths import AppPaths
from ..settings import AppSettings
from .derivation import MetadataRuleService
from .local_sources import (
    AUDIO_EXTENSIONS,
    MAX_TEXT_BYTES,
    MAX_XML_BYTES,
    LocalMetadataCandidate,
    discover_local_cover,
    parse_audio_file,
    parse_comic_archive,
    parse_comic_info,
    parse_epub_file,
    parse_lrc,
    parse_nfo,
    resolve_local_cover_path,
)
from .service import ApplyResult, MetadataService

logger = logging.getLogger(__name__)

SOURCE_ORDER: tuple[str, ...] = ("nfo", "comicinfo", "epub_opf", "audio_tags", "lrc", "regex")


@dataclass(frozen=True, slots=True)
class LocalProbeResult:
    """Everything read for one item without changing its metadata."""

    enabled: bool
    availability: str
    candidates: tuple[LocalMetadataCandidate, ...] = ()
    cover_relative: str | None = None
    cover_path: str | None = None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _extension(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


class LocalMetadataService:
    """Read local sidecars and apply confirmed candidates as ``local`` fields."""

    def __init__(
        self,
        database: Database,
        paths: AppPaths,
        rules: MetadataRuleService,
        metadata: MetadataService,
        settings_supplier: Callable[[], AppSettings] | None = None,
    ) -> None:
        self.database = database
        self.paths = paths
        self.rules = rules
        self.metadata = metadata
        self._settings_supplier = settings_supplier

    def is_enabled(self) -> bool:
        if self._settings_supplier is None:
            return True
        try:
            return bool(self._settings_supplier().local_metadata_enabled)
        except Exception:
            logger.exception("Could not read local metadata setting; keeping it enabled")
            return True

    def probe(self, item) -> LocalProbeResult:  # noqa: ANN001 - LibraryItem-like object
        """Read local metadata and cover candidates for one item (read-only)."""
        if not self.is_enabled():
            return LocalProbeResult(enabled=False, availability="disabled")
        availability = str(getattr(item, "availability", "available"))
        item_path = Path(str(item.full_path))
        is_folder = str(item.kind) == "folder"
        if availability != "available" or not item_path.exists():
            return LocalProbeResult(enabled=True, availability=availability)
        try:
            cover_relative = discover_local_cover(
                item_path, is_folder=is_folder, category=str(item.category)
            )
        except Exception:
            logger.exception("Could not probe local cover for item %s", item.id)
            cover_relative = None
        self._store_local_cover(int(item.id), cover_relative)
        cover_path = (
            str(resolve_local_cover_path(item_path, is_folder=is_folder, relative=cover_relative))
            if cover_relative
            else None
        )
        try:
            candidates = self._collect_candidates(item, item_path, is_folder)
        except Exception:
            logger.exception("Could not probe local metadata for item %s", item.id)
            candidates = []
        return LocalProbeResult(
            enabled=True,
            availability="ok",
            candidates=tuple(candidates),
            cover_relative=cover_relative,
            cover_path=cover_path,
        )

    def _store_local_cover(self, item_id: int, relative: str | None) -> None:
        with self.database.connection() as connection:
            if relative is None:
                connection.execute(
                    "DELETE FROM item_local_covers WHERE item_id = ?", (int(item_id),)
                )
            else:
                connection.execute(
                    """
                    INSERT INTO item_local_covers (item_id, relative_path, detected_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(item_id) DO UPDATE SET
                        relative_path = excluded.relative_path,
                        detected_at = excluded.detected_at
                    """,
                    (int(item_id), relative, _utc_now()),
                )
            connection.commit()

    def local_cover_relative(self, item_id: int) -> str | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT relative_path FROM item_local_covers WHERE item_id = ?", (int(item_id),)
            ).fetchone()
        return str(row["relative_path"]) if row is not None else None

    # ------------------------------------------------------------------ candidate discovery
    @staticmethod
    def _top_level_files(directory: Path) -> list[str]:
        names: list[str] = []
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    try:
                        if entry.is_file():
                            names.append(entry.name)
                    except OSError:
                        continue
        except OSError:
            return []
        return sorted(names, key=natural_key)

    @staticmethod
    def _casefold_map(names: list[str]) -> dict[str, str]:
        return {name.casefold(): name for name in names}

    @staticmethod
    def _read_limited(path: Path, limit: int) -> bytes | None:
        try:
            if not path.is_file() or path.stat().st_size > limit:
                return None
            with path.open("rb") as handle:
                return handle.read(limit)
        except OSError:
            return None

    def _collect_candidates(
        self,
        item,
        item_path: Path,
        is_folder: bool,  # noqa: ANN001
    ) -> list[LocalMetadataCandidate]:
        candidates: list[LocalMetadataCandidate] = []
        parent_path = item_path if is_folder else item_path.parent
        root_files = self._top_level_files(parent_path)
        root_map = self._casefold_map(root_files)
        stem = item.name if is_folder else (item_path.stem or item.name)

        # 1. NFO sidecar(s)
        nfo_name = self._pick_nfo_name(
            item_name=item.name,
            stem=stem,
            is_folder=is_folder,
            root_map=root_map,
            root_files=root_files,
        )
        if nfo_name:
            data = self._read_limited(parent_path / nfo_name, MAX_TEXT_BYTES)
            if data is not None:
                candidate = parse_nfo(data, nfo_name)
                if candidate is not None:
                    candidates.append(candidate)

        # 2. ComicInfo.xml (loose folder file or archive member)
        if is_folder:
            comic_name = root_map.get("comicinfo.xml")
            if comic_name:
                data = self._read_limited(item_path / comic_name, MAX_XML_BYTES)
                if data is not None:
                    candidate = parse_comic_info(data, comic_name)
                    if candidate is not None:
                        candidates.append(candidate)
        elif _extension(item.name) in {"cbz", "zip"}:
            candidate = parse_comic_archive(item_path)
            if candidate is not None:
                candidates.append(candidate)

        # 3. EPUB OPF metadata
        if not is_folder and _extension(item.name) == "epub":
            candidate = parse_epub_file(item_path)
            if candidate is not None:
                candidates.append(candidate)
        elif is_folder:
            epubs = [name for name in root_files if _extension(name) == "epub"]
            if epubs:
                candidate = parse_epub_file(item_path / epubs[0])
                if candidate is not None:
                    candidates.append(candidate)

        # 4. Audio tags from the first audio file (or the item itself)
        audio_lookup_name: str | None = None
        if is_folder:
            audio_files = [name for name in root_files if _extension(name) in AUDIO_EXTENSIONS]
            audio_lookup_name = audio_files[0] if audio_files else None
        elif _extension(item.name) in AUDIO_EXTENSIONS:
            audio_lookup_name = item.name
        if audio_lookup_name:
            audio_path = item_path / audio_lookup_name if is_folder else item_path
            audio_candidate = parse_audio_file(audio_path)
            if audio_candidate is not None:
                candidates.append(audio_candidate)

        # 5. LRC header tags next to the audio file
        lrc_name: str | None = None
        if is_folder:
            if audio_lookup_name:
                lrc_name = root_map.get(f"{Path(audio_lookup_name).stem}.lrc".casefold())
            if not lrc_name:
                lrcs = [name for name in root_files if _extension(name) == "lrc"]
                lrc_name = lrcs[0] if lrcs else None
            lrc_path = item_path / lrc_name if lrc_name else None
        else:
            lrc_name = root_map.get(f"{stem}.lrc".casefold())
            lrc_path = parent_path / lrc_name if lrc_name else None
        if lrc_path is not None and lrc_name is not None:
            data = self._read_limited(lrc_path, 65_536)
            if data is not None:
                lrc_candidate = parse_lrc(data, lrc_name)
                if lrc_candidate is not None:
                    candidates.append(lrc_candidate)

        # 6. Filename / directory regex derivation rules
        candidates.extend(self.rules.matching_candidates(item_name=item.name, item_stem=stem))

        candidates.sort(key=lambda candidate: SOURCE_ORDER.index(candidate.source_id))
        return candidates

    @staticmethod
    def _pick_nfo_name(
        *,
        item_name: str,
        stem: str,
        is_folder: bool,
        root_map: Mapping[str, str],
        root_files: list[str],
    ) -> str | None:
        preferred = [f"{item_name}.nfo"]
        if not is_folder:
            preferred.insert(0, f"{stem}.nfo")
            preferred.append(f"{Path(item_name).stem}.nfo")
        preferred.extend(["movie.nfo", "tvshow.nfo", "game.nfo", "album.nfo"])
        for name in preferred:
            hit = root_map.get(name.casefold())
            if hit:
                return hit
        for name in root_files:
            if name.casefold().endswith(".nfo"):
                return name
        return None

    # ------------------------------------------------------------------ confirmation
    def apply_candidate(
        self,
        item_id: int,
        candidate: LocalMetadataCandidate,
        *,
        fields: Mapping[str, str] | None = None,
        overwrite: bool = False,
    ) -> ApplyResult:
        """Apply a confirmed local candidate, recording its source detail."""
        available = candidate.field_values()
        if fields is None:
            selected = available
        else:
            selected = {
                field_name: available[field_name]
                for field_name in available
                if field_name in fields and fields[field_name] == available[field_name]
            }
        if not selected:
            return ApplyResult(applied_fields=(), preserved_manual_fields=())
        detail = f"{candidate.source_id}: {candidate.source_ref}"
        return self.metadata.apply_local_fields(
            int(item_id), selected, source_detail=detail, overwrite=overwrite
        )

    def local_cover_path(self, item) -> Path | None:  # noqa: ANN001 - LibraryItem-like object
        """Resolve the stored local cover path for an item if it is readable."""
        relative = self.local_cover_relative(int(item.id))
        if relative is None or str(getattr(item, "availability", "available")) != "available":
            return None
        item_path = Path(str(item.full_path))
        candidate = resolve_local_cover_path(
            item_path, is_folder=str(item.kind) == "folder", relative=relative
        )
        return candidate if candidate.is_file() else None


__all__ = ["LocalMetadataService", "LocalProbeResult", "SOURCE_ORDER"]
