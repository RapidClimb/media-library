"""Constants and pure helpers shared by the mixed-collection service and its mixins."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from ..media_files import CATEGORY_MEDIA_EXTENSIONS, MEDIA_EXTENSION_CATEGORIES
from ..path_identity import extension_key, normalize_relative_key
from .models import MixedValidationError

_WINDOWS_BAD_CHARS = frozenset('<>:"/\\|?*')

_WINDOWS_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

_CATEGORY_EXTENSIONS = {**CATEGORY_MEDIA_EXTENSIONS, "games": frozenset({"exe"})}

_EXTENSION_CATEGORIES = {**MEDIA_EXTENSION_CATEGORIES, "exe": "games"}

_INSERT_MANAGED_NODE_SQL = """
    INSERT INTO mixed_nodes (
        collection_id, parent_id, source_kind, relative_path, path_key,
        name, category, kind, size_bytes, modified_ns,
        sort_order, added_at, updated_at
    ) VALUES (?, ?, 'managed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UPDATE_MANAGED_NODE_SQL = """
    UPDATE mixed_nodes SET
        parent_id = ?, relative_path = ?, name = ?, category = ?,
        kind = ?, size_bytes = ?, modified_ns = ?, updated_at = ?
    WHERE id = ?
"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _file_category(name: str) -> str | None:
    return _EXTENSION_CATEGORIES.get(extension_key(name))


def _normalize_member_category(category: str) -> str:
    if category == "anime":
        return "videos"
    if category in _CATEGORY_EXTENSIONS:
        return category
    return "mixed"


def _validate_collection_name(name: object) -> str:
    if not isinstance(name, str):
        raise MixedValidationError("Mixed collection name must be text.")
    cleaned = name.strip()
    if not cleaned:
        raise MixedValidationError("Mixed collection name cannot be empty.")
    if cleaned in {".", ".."} or cleaned.endswith((".", " ")):
        raise MixedValidationError("Mixed collection name is not a valid folder name.")
    if any(char in _WINDOWS_BAD_CHARS or ord(char) < 32 for char in cleaned):
        raise MixedValidationError("Mixed collection name contains invalid characters.")
    if cleaned.casefold() in _WINDOWS_RESERVED:
        raise MixedValidationError("Mixed collection name is reserved by Windows.")
    if cleaned.startswith("."):
        raise MixedValidationError("Mixed collection name cannot start with a dot.")
    return cleaned


def _coerce_id(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MixedValidationError(f"{label} must be an integer.")
    return value


def _normalize_ids(values: Iterable[int], label: str) -> list[int]:
    if isinstance(values, (str, bytes)):
        raise MixedValidationError(f"{label} must be an iterable of integers.")
    result: list[int] = []
    seen: set[int] = set()
    for value in values:
        item_id = _coerce_id(value, label)
        if item_id not in seen:
            seen.add(item_id)
            result.append(item_id)
    return result


def _source_key(relative_path: str) -> str:
    return normalize_relative_key(relative_path).casefold()


def _choose_directory_category(categories: set[str]) -> str:
    if not categories:
        return "mixed"
    if len(categories) == 1:
        return next(iter(categories))
    if "games" in categories:
        return "games"
    if "videos" in categories:
        return "videos"
    return "mixed"
