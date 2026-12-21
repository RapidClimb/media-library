"""Persist manual metadata, bound candidates, and effective (merged) metadata."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from ..database import Database
from ..search_index import sync_item as sync_search_item
from .models import (
    METADATA_FIELD_MAX_LENGTHS,
    METADATA_FIELDS,
    EffectiveMetadata,
    MetadataCandidate,
    MetadataLink,
    MetadataValidationError,
)

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _validate_length(field_name: str, value: str) -> None:
    maximum = METADATA_FIELD_MAX_LENGTHS[field_name]
    if len(value) > maximum:
        raise MetadataValidationError(
            f"Metadata field {field_name!r} must be at most {maximum} characters."
        )


@dataclass(frozen=True, slots=True)
class ApplyResult:
    applied_fields: tuple[str, ...]
    preserved_manual_fields: tuple[str, ...]
    preserved_local_fields: tuple[str, ...] = ()
    skipped_fields: tuple[str, ...] = ()


class MetadataService:
    """Fields are stored per origin so provider data never overwrites manual values."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def effective(self, item_id: int) -> EffectiveMetadata:
        return self.effective_many([item_id]).get(int(item_id), EffectiveMetadata())

    def effective_many(self, item_ids: Iterable[int]) -> dict[int, EffectiveMetadata]:
        ids = list(dict.fromkeys(int(item_id) for item_id in item_ids))
        if not ids:
            return {}
        with self.database.connection() as connection:
            field_rows: list[sqlite3.Row] = []
            link_rows: list[sqlite3.Row] = []
            for offset in range(0, len(ids), 500):
                chunk = ids[offset : offset + 500]
                chunk_placeholders = ",".join("?" for _ in chunk)
                field_rows.extend(
                    connection.execute(
                        f"""
                        SELECT item_id, field, origin, value, provider_id, source_detail
                        FROM item_metadata_fields
                        WHERE item_id IN ({chunk_placeholders})
                        """,
                        chunk,
                    ).fetchall()
                )
                link_rows.extend(
                    connection.execute(
                        f"""
                        SELECT item_id, provider_id, provider_item_id, source_url,
                               confidence, reason, bound_at, updated_at
                        FROM item_metadata_links
                        WHERE item_id IN ({chunk_placeholders})
                        """,
                        chunk,
                    ).fetchall()
                )
        provider_values: dict[int, dict[str, str]] = {item_id: {} for item_id in ids}
        manual_values: dict[int, dict[str, str]] = {item_id: {} for item_id in ids}
        local_values: dict[int, dict[str, str]] = {item_id: {} for item_id in ids}
        details: dict[int, dict[str, dict[str, str]]] = {item_id: {} for item_id in ids}
        for row in field_rows:
            item_id = int(row["item_id"])
            origin = str(row["origin"])
            field_name = str(row["field"])
            if origin == "manual":
                manual_values[item_id][field_name] = str(row["value"])
                detail = ""
            elif origin == "local":
                local_values[item_id][field_name] = str(row["value"])
                detail = str(row["source_detail"] or "")
            else:
                provider_values[item_id][field_name] = str(row["value"])
                detail = str(row["source_detail"] or row["provider_id"] or "")
            details[item_id].setdefault(field_name, {})[origin] = detail
        links: dict[int, MetadataLink] = {}
        for row in link_rows:
            links[int(row["item_id"])] = MetadataLink(
                provider_id=str(row["provider_id"]),
                provider_item_id=str(row["provider_item_id"]),
                source_url=row["source_url"],
                confidence=int(row["confidence"]),
                reason=row["reason"],
                bound_at=str(row["bound_at"]),
                updated_at=str(row["updated_at"]),
            )
        result: dict[int, EffectiveMetadata] = {}
        for item_id in ids:
            provider = provider_values.get(item_id, {})
            local = local_values.get(item_id, {})
            manual = manual_values.get(item_id, {})
            item_details = details.get(item_id, {})
            merged: dict[str, str] = {}
            origins: dict[str, str] = {}
            source_details: dict[str, str] = {}
            for field_name in METADATA_FIELDS:
                chosen_origin: str | None = None
                if field_name in manual:
                    merged[field_name] = manual[field_name]
                    chosen_origin = "manual"
                elif field_name in local:
                    merged[field_name] = local[field_name]
                    chosen_origin = "local"
                elif field_name in provider:
                    merged[field_name] = provider[field_name]
                    chosen_origin = "provider"
                if chosen_origin is not None:
                    origins[field_name] = chosen_origin
                    source_details[field_name] = item_details.get(field_name, {}).get(
                        chosen_origin, ""
                    )
            result[item_id] = EffectiveMetadata(
                fields=merged,
                origins=origins,
                link=links.get(item_id),
                source_details=source_details,
            )
        return result

    def manual_fields(self, item_id: int) -> dict[str, str]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT field, value FROM item_metadata_fields
                WHERE item_id = ? AND origin = 'manual'
                """,
                (item_id,),
            ).fetchall()
        values = {str(row["field"]): str(row["value"]) for row in rows}
        return {
            field_name: values[field_name] for field_name in METADATA_FIELDS if field_name in values
        }

    def local_fields(self, item_id: int) -> dict[str, str]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT field, value FROM item_metadata_fields
                WHERE item_id = ? AND origin = 'local'
                """,
                (item_id,),
            ).fetchall()
        values = {str(row["field"]): str(row["value"]) for row in rows}
        return {
            field_name: values[field_name] for field_name in METADATA_FIELDS if field_name in values
        }

    def field_values_by_origin(self, item_id: int) -> dict[str, dict[str, str]]:
        """Return ``{field: {origin: value}}`` for conflict comparison views."""
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT field, origin, value FROM item_metadata_fields
                WHERE item_id = ?
                """,
                (int(item_id),),
            ).fetchall()
        result: dict[str, dict[str, str]] = {}
        for field_name in METADATA_FIELDS:
            bucket = {
                str(row["origin"]): str(row["value"])
                for row in rows
                if str(row["field"]) == field_name
            }
            if bucket:
                result[field_name] = bucket
        return result

    def set_manual_fields(self, item_id: int, values: Mapping[str, str | None]) -> dict[str, str]:
        """Upsert non-empty manual fields; empty/None values remove that override.

        Fields absent from ``values`` are left untouched. Provider fields and the
        bound candidate/link are never changed by this method.
        """
        unknown = set(values) - set(METADATA_FIELDS)
        if unknown:
            raise MetadataValidationError(f"Unknown metadata fields: {sorted(unknown)!r}")
        now = _utc_now()
        saved: dict[str, str] = {}
        with self.database.connection() as connection:
            for field_name in METADATA_FIELDS:
                if field_name not in values:
                    continue
                raw = values[field_name]
                text = "" if raw is None else str(raw).strip()
                if text:
                    _validate_length(field_name, text)
                    connection.execute(
                        """
                        INSERT INTO item_metadata_fields (
                            item_id, field, origin, value, provider_id, updated_at
                        ) VALUES (?, ?, 'manual', ?, NULL, ?)
                        ON CONFLICT(item_id, field, origin) DO UPDATE SET
                            value = excluded.value,
                            provider_id = NULL,
                            source_detail = NULL,
                            updated_at = excluded.updated_at
                        """,
                        (item_id, field_name, text, now),
                    )
                    saved[field_name] = text
                else:
                    connection.execute(
                        """
                        DELETE FROM item_metadata_fields
                        WHERE item_id = ? AND field = ? AND origin = 'manual'
                        """,
                        (item_id, field_name),
                    )
            sync_search_item(connection, item_id)
            connection.commit()
        return saved

    def apply_candidate(self, item_id: int, candidate: MetadataCandidate) -> ApplyResult:
        """Bind the candidate and replace provider fields, preserving all manual fields."""
        values = candidate.field_values()
        for field_name, value in values.items():
            _validate_length(field_name, value)
        now = _utc_now()
        with self.database.connection() as connection:
            existing_link = connection.execute(
                "SELECT provider_id, provider_item_id FROM item_metadata_links WHERE item_id = ?",
                (item_id,),
            ).fetchone()
            manual_rows = connection.execute(
                """
                SELECT field FROM item_metadata_fields
                WHERE item_id = ? AND origin = 'manual'
                """,
                (item_id,),
            ).fetchall()
            manual_fields = {str(row["field"]) for row in manual_rows}
            local_rows = connection.execute(
                """
                SELECT field FROM item_metadata_fields
                WHERE item_id = ? AND origin = 'local'
                """,
                (item_id,),
            ).fetchall()
            local_fields = {str(row["field"]) for row in local_rows}
            # Binding the same work again without new provider fields (for example the
            # local identifier-only candidate) must not wipe data fetched online.
            preserving_provider_fields = (
                not values
                and existing_link is not None
                and str(existing_link["provider_id"]) == candidate.provider_id
                and str(existing_link["provider_item_id"]).casefold()
                == candidate.provider_item_id.casefold()
            )
            if not preserving_provider_fields:
                connection.execute(
                    """
                    DELETE FROM item_metadata_fields
                    WHERE item_id = ? AND origin = 'provider'
                    """,
                    (item_id,),
                )
                for field_name, value in values.items():
                    connection.execute(
                        """
                        INSERT INTO item_metadata_fields (
                            item_id, field, origin, value, provider_id, updated_at
                        ) VALUES (?, ?, 'provider', ?, ?, ?)
                        """,
                        (item_id, field_name, value, candidate.provider_id, now),
                    )
            connection.execute(
                """
                INSERT INTO item_metadata_links (
                    item_id, provider_id, provider_item_id, source_url,
                    confidence, reason, bound_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    provider_id = excluded.provider_id,
                    provider_item_id = excluded.provider_item_id,
                    source_url = excluded.source_url,
                    confidence = excluded.confidence,
                    reason = excluded.reason,
                    bound_at = excluded.bound_at,
                    updated_at = excluded.updated_at
                """,
                (
                    item_id,
                    candidate.provider_id,
                    candidate.provider_item_id,
                    candidate.source_url,
                    candidate.confidence,
                    candidate.reason,
                    now,
                    now,
                ),
            )
            sync_search_item(connection, item_id)
            connection.commit()
        logger.info(
            "Metadata candidate applied: item=%s provider=%s id=%s fields=%s",
            item_id,
            candidate.provider_id,
            candidate.provider_item_id,
            sorted(values),
        )
        return ApplyResult(
            applied_fields=tuple(values.keys()),
            preserved_manual_fields=tuple(
                field_name
                for field_name in METADATA_FIELDS
                if field_name in values and field_name in manual_fields
            ),
            preserved_local_fields=tuple(
                field_name
                for field_name in METADATA_FIELDS
                if field_name in values and field_name in local_fields
            ),
        )

    def apply_local_fields(
        self,
        item_id: int,
        values: Mapping[str, str],
        *,
        source_detail: str,
        overwrite: bool = False,
    ) -> ApplyResult:
        """Write confirmed local fields; never touch manual or provider rows.

        With ``overwrite=False`` only fields without an existing local value are
        filled.  With ``overwrite=True`` an existing local row for a field in
        ``values`` is replaced.  Manual values always stay effective because
        the merge order is manual > local > provider.
        """
        unknown = set(values) - set(METADATA_FIELDS)
        if unknown:
            raise MetadataValidationError(f"Unknown metadata fields: {sorted(unknown)!r}")
        cleaned: dict[str, str] = {}
        for field_name in METADATA_FIELDS:
            if field_name not in values:
                continue
            text = str(values[field_name]).strip()
            if not text:
                continue
            _validate_length(field_name, text)
            cleaned[field_name] = text
        if not cleaned:
            return ApplyResult(applied_fields=(), preserved_manual_fields=())
        detail = str(source_detail or "").strip()[:300]
        now = _utc_now()
        applied: list[str] = []
        skipped: list[str] = []
        preserved_manual: list[str] = []
        with self.database.connection() as connection:
            manual_fields = {
                str(row["field"])
                for row in connection.execute(
                    "SELECT field FROM item_metadata_fields "
                    "WHERE item_id = ? AND origin = 'manual'",
                    (item_id,),
                ).fetchall()
            }
            existing_local = {
                str(row["field"])
                for row in connection.execute(
                    "SELECT field FROM item_metadata_fields WHERE item_id = ? AND origin = 'local'",
                    (item_id,),
                ).fetchall()
            }
            for field_name, value in cleaned.items():
                if field_name in existing_local and not overwrite:
                    skipped.append(field_name)
                    continue
                if field_name in manual_fields:
                    preserved_manual.append(field_name)
                connection.execute(
                    """
                    INSERT INTO item_metadata_fields (
                        item_id, field, origin, value, provider_id, source_detail, updated_at
                    ) VALUES (?, ?, 'local', ?, NULL, ?, ?)
                    ON CONFLICT(item_id, field, origin) DO UPDATE SET
                        value = excluded.value,
                        provider_id = NULL,
                        source_detail = excluded.source_detail,
                        updated_at = excluded.updated_at
                    """,
                    (item_id, field_name, value, detail, now),
                )
                applied.append(field_name)
            sync_search_item(connection, item_id)
            connection.commit()
        logger.info(
            "Local metadata fields applied: item=%s source=%s fields=%s skipped=%s",
            item_id,
            detail,
            applied,
            skipped,
        )
        return ApplyResult(
            applied_fields=tuple(applied),
            preserved_manual_fields=tuple(preserved_manual),
            skipped_fields=tuple(skipped),
        )

    def clear_local_fields(self, item_id: int, fields: Iterable[str] | None = None) -> None:
        """Remove local-origin fields (all fields when ``fields`` is omitted)."""
        selected = list(dict.fromkeys(fields)) if fields is not None else None
        if selected is not None:
            unknown = set(selected) - set(METADATA_FIELDS)
            if unknown:
                raise MetadataValidationError(f"Unknown metadata fields: {sorted(unknown)!r}")
        with self.database.connection() as connection:
            if selected is None:
                connection.execute(
                    "DELETE FROM item_metadata_fields WHERE item_id = ? AND origin = 'local'",
                    (item_id,),
                )
            elif selected:
                placeholders = ",".join("?" for _ in selected)
                connection.execute(
                    f"""
                    DELETE FROM item_metadata_fields
                    WHERE item_id = ? AND origin = 'local' AND field IN ({placeholders})
                    """,
                    (item_id, *selected),
                )
            sync_search_item(connection, item_id)
            connection.commit()

    def clear_binding(self, item_id: int) -> None:
        """Remove the provider link and its fields; manual fields are kept."""
        with self.database.connection() as connection:
            connection.execute(
                "DELETE FROM item_metadata_fields WHERE item_id = ? AND origin = 'provider'",
                (item_id,),
            )
            connection.execute("DELETE FROM item_metadata_links WHERE item_id = ?", (item_id,))
            sync_search_item(connection, item_id)
            connection.commit()

    def clear_manual_fields(self, item_id: int) -> None:
        with self.database.connection() as connection:
            connection.execute(
                "DELETE FROM item_metadata_fields WHERE item_id = ? AND origin = 'manual'",
                (item_id,),
            )
            sync_search_item(connection, item_id)
            connection.commit()
