"""Typed, validated per-root scan rules persisted in ``root_scan_rules``.

Rules are additive filters on top of the built-in ignored names: a library scan
skips top-level entries whose name or extension matches the root's rules.  The
same JSON object carries an ``import`` block written by the import wizard so a
root remembers how it was onboarded (category and container depth).  Unknown
keys are preserved so later versions can add fields without losing data.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

RULES_VERSION = 1
_MAX_ITEMS = 500
_MAX_TEXT = 120


class ScanRulesError(ValueError):
    """A persisted or submitted rules document is malformed."""


def _clean_names(values: object, *, label: str) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, set, frozenset)):
        raise ScanRulesError(f"{label} must be a list of names.")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise ScanRulesError(f"{label} entries must be strings.")
        text = raw.strip()
        if not text or "/" in text or "\\" in text or text in {".", ".."}:
            raise ScanRulesError(f"Invalid {label} entry: {raw!r}")
        if len(text) > _MAX_TEXT:
            raise ScanRulesError(f"{label} entry is too long: {raw!r}")
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    if len(cleaned) > _MAX_ITEMS:
        raise ScanRulesError(f"{label} has too many entries.")
    cleaned.sort(key=str.casefold)
    return tuple(cleaned)


def _clean_extensions(values: object) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, set, frozenset)):
        raise ScanRulesError("ignore_extensions must be a list of extensions.")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise ScanRulesError("ignore_extensions entries must be strings.")
        text = raw.strip().casefold().lstrip(".")
        if not text or any(char in text for char in "/\\") or len(text) > 32:
            raise ScanRulesError(f"Invalid ignore_extensions entry: {raw!r}")
        if text not in seen:
            seen.add(text)
            cleaned.append(text)
    if len(cleaned) > _MAX_ITEMS:
        raise ScanRulesError("ignore_extensions has too many entries.")
    cleaned.sort()
    return tuple(cleaned)


@dataclass(frozen=True, slots=True)
class ScanRules:
    """Validated scan rules for one library root."""

    ignore_names: tuple[str, ...] = ()
    ignore_extensions: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ignores_anything(self) -> bool:
        return bool(self.ignore_names or self.ignore_extensions)

    def ignores(self, name: str) -> bool:
        """Return True when a top-level entry name matches an extra rule."""
        if not self.ignores_anything:
            return False
        folded = name.casefold()
        if folded in {item.casefold() for item in self.ignore_names}:
            return True
        if "." in folded:
            extension = folded.rsplit(".", 1)[1]
            if extension in self.ignore_extensions:
                return True
        return False

    def to_mapping(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": RULES_VERSION,
            "ignore_names": list(self.ignore_names),
            "ignore_extensions": list(self.ignore_extensions),
        }
        payload.update(
            {
                key: value
                for key, value in self.extra.items()
                if key not in {"version", "ignore_names", "ignore_extensions"}
            }
        )
        return payload

    def to_json(self) -> str:
        return json.dumps(
            self.to_mapping(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> ScanRules:
        if data is None:
            return cls()
        if not isinstance(data, Mapping):
            raise ScanRulesError("Scan rules must be a JSON object.")
        version = data.get("version", RULES_VERSION)
        if isinstance(version, bool) or not isinstance(version, int) or version != RULES_VERSION:
            raise ScanRulesError(f"Unsupported scan rules version: {version!r}")
        ignore_names = _clean_names(data.get("ignore_names"), label="ignore_names")
        ignore_extensions = _clean_extensions(data.get("ignore_extensions"))
        extra = {
            str(key): value
            for key, value in data.items()
            if key not in {"version", "ignore_names", "ignore_extensions"}
        }
        return cls(ignore_names=ignore_names, ignore_extensions=ignore_extensions, extra=extra)

    @classmethod
    def from_json(cls, text: str | None) -> ScanRules:
        if text is None or not str(text).strip():
            return cls()
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise ScanRulesError(f"Scan rules are not valid JSON: {exc}") from exc
        if not isinstance(parsed, Mapping):
            raise ScanRulesError("Scan rules must be a JSON object.")
        return cls.from_mapping(parsed)


__all__ = ["RULES_VERSION", "ScanRules", "ScanRulesError"]
