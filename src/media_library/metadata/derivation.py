"""Editable filename / directory derivation rules stored in SQLite.

Rules are plain Python regular expressions with ``{1}`` / ``{2}`` group
placeholders in field templates.  They never write to the library on their own:
matching a rule only produces a local metadata candidate that the user reviews
and confirms in the local metadata dialog.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TypedDict

from ..database import Database
from .local_sources import LocalMetadataCandidate, make_candidate
from .models import METADATA_FIELDS, MetadataValidationError

RULE_TARGETS: tuple[str, ...] = ("stem", "name")
MAX_RULE_NAME = 100
MAX_RULE_PATTERN = 500
MAX_RULE_TEMPLATE = 300
MAX_RULE_PRIORITY = 10_000

_PLACEHOLDER = re.compile(r"\{(\d+)\}")
_DATE_VALUE = re.compile(r"^(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})日?$")


class _Preset(TypedDict):
    builtin_key: str
    target: str
    pattern: str
    fields: dict[str, str]
    priority: int
    names: dict[str, str]


_PRESETS: tuple[_Preset, ...] = (
    {
        "builtin_key": "bracket_creator_title",
        "target": "stem",
        "pattern": r"^\[([^\[\]]{1,80})\]\s*(.+)$",
        "fields": {"creator": "{1}", "title": "{2}"},
        "priority": 10,
        "names": {
            "zh_CN": "方括号社团 + 标题",
            "en": "Bracket creator + title",
            "ja": "角かっこサークル + タイトル",
        },
    },
    {
        "builtin_key": "creator_dash_title",
        "target": "stem",
        "pattern": r"^(.{1,80}?)\s+[-–—]\s+(.{1,200})$",
        "fields": {"creator": "{1}", "title": "{2}"},
        "priority": 20,
        "names": {
            "zh_CN": "社团 - 标题",
            "en": "Creator - title",
            "ja": "サークル - タイトル",
        },
    },
    {
        "builtin_key": "date_prefix",
        "target": "stem",
        "pattern": r"^(\d{4})[-._年](\d{1,2})[-._月](\d{1,2})日?[\s_-]+(.+)$",
        "fields": {"release_date": "{1}-{2}-{3}", "title": "{4}"},
        "priority": 30,
        "names": {
            "zh_CN": "日期前缀",
            "en": "Date prefix",
            "ja": "日付プレフィックス",
        },
    },
    {
        "builtin_key": "number_prefix",
        "target": "stem",
        "pattern": r"^(?:第)?(\d{1,3})(?:集|话|話)?[\s._-]+(.+)$",
        "fields": {"title": "{2}"},
        "priority": 40,
        "names": {
            "zh_CN": "序号前缀",
            "en": "Number prefix",
            "ja": "番号プレフィックス",
        },
    },
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _preset_name(preset: Mapping[str, object], language: str) -> str:
    names = preset.get("names")
    if isinstance(names, Mapping):
        value = names.get(language) or names.get("zh_CN") or names.get("en")
        if value:
            return str(value)
    return str(preset["builtin_key"])


def preset_display_name(preset_or_key: Mapping[str, object] | str, language: str) -> str:
    """Return a built-in preset's localized display name.

    Unknown languages fall back to ``zh_CN`` and then ``en``.  Passing an
    unknown key returns the key unchanged.
    """
    if isinstance(preset_or_key, Mapping):
        return _preset_name(preset_or_key, language)
    for preset in _PRESETS:
        if preset["builtin_key"] == preset_or_key:
            return _preset_name(preset, language)
    return str(preset_or_key)


def _date_value(value: str) -> str:
    match = _DATE_VALUE.match(value.strip())
    if not match:
        return value
    year, month, day = match.groups()
    month_number = int(month)
    day_number = int(day)
    if not 1 <= month_number <= 12 or not 1 <= day_number <= 31:
        return value
    return f"{year}-{month_number:02d}-{day_number:02d}"


def normalize_derived_value(field_name: str, value: str) -> str:
    """Normalize a captured field value before candidate validation."""
    text = str(value).strip()
    if field_name == "release_date":
        text = _date_value(text)
    return text


def validate_rule_values(
    *, name: str, target: str, pattern: str, fields: Mapping[str, str], priority: int
) -> tuple[str, str, str, dict[str, str], int]:
    """Validate and normalize one rule definition; return cleaned values."""
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise MetadataValidationError("Rule priority must be an integer.")
    if not 0 <= priority <= MAX_RULE_PRIORITY:
        raise MetadataValidationError(f"Rule priority must be between 0 and {MAX_RULE_PRIORITY}.")
    cleaned_name = str(name).strip()
    if not cleaned_name or len(cleaned_name) > MAX_RULE_NAME:
        raise MetadataValidationError(f"Rule name must be 1 to {MAX_RULE_NAME} characters.")
    if target not in RULE_TARGETS:
        raise MetadataValidationError(f"Unsupported rule target: {target!r}")
    cleaned_pattern = str(pattern).strip()
    if not cleaned_pattern or len(cleaned_pattern) > MAX_RULE_PATTERN:
        raise MetadataValidationError(f"Rule pattern must be 1 to {MAX_RULE_PATTERN} characters.")
    try:
        compiled = re.compile(cleaned_pattern)
    except re.error as exc:
        raise MetadataValidationError(f"Invalid regular expression: {exc}") from exc
    if not isinstance(fields, Mapping) or not fields:
        raise MetadataValidationError("A rule needs at least one field template.")
    cleaned_fields: dict[str, str] = {}
    for field_name in METADATA_FIELDS:
        if field_name not in fields:
            continue
        template = str(fields[field_name]).strip()
        if not template:
            continue
        if len(template) > MAX_RULE_TEMPLATE:
            raise MetadataValidationError(f"Rule template for {field_name!r} is too long.")
        remainder = _PLACEHOLDER.sub("", template)
        if "{" in remainder or "}" in remainder:
            raise MetadataValidationError(
                f"Template for {field_name!r} may only use numeric groups like {{1}}."
            )
        for placeholder in _PLACEHOLDER.findall(template):
            group_number = int(placeholder)
            if group_number > compiled.groups:
                raise MetadataValidationError(
                    f"Template for {field_name!r} references missing group {{{group_number}}}."
                )
        cleaned_fields[field_name] = template
    if not cleaned_fields:
        raise MetadataValidationError("A rule needs at least one non-empty field template.")
    return cleaned_name, target, cleaned_pattern, cleaned_fields, priority


class DerivationRuleError(MetadataValidationError):
    """A stored rule could not be evaluated."""


def _render_template(template: str, match: re.Match[str]) -> str:
    def replace(group: re.Match[str]) -> str:
        index = int(group.group(1))
        try:
            value = match.group(index)
        except IndexError as exc:
            raise DerivationRuleError(f"Rule references missing group {index}.") from exc
        return "" if value is None else value

    return _PLACEHOLDER.sub(replace, template)


def evaluate_rule(rule: DerivationRule, text: str) -> LocalMetadataCandidate | None:
    """Run one rule against one input string and return a local candidate."""
    if not text:
        return None
    input_text = str(text).strip()[:1000]
    if not input_text:
        return None
    try:
        match = re.search(rule.pattern, input_text)
    except re.error as exc:
        raise DerivationRuleError(f"Rule pattern is invalid: {exc}") from exc
    if match is None:
        return None
    raw: dict[str, object] = {}
    for field_name in METADATA_FIELDS:
        template = rule.fields.get(field_name)
        if template is None:
            continue
        raw[field_name] = normalize_derived_value(field_name, _render_template(template, match))
    return make_candidate("regex", rule.name, raw)


class DerivationRule:
    """One filename / directory derivation rule."""

    __slots__ = (
        "id",
        "name",
        "target",
        "pattern",
        "fields",
        "priority",
        "enabled",
        "builtin_key",
        "created_at",
        "updated_at",
    )

    def __init__(
        self,
        *,
        id: int | None,
        name: str,
        target: str,
        pattern: str,
        fields: dict[str, str],
        priority: int,
        enabled: bool,
        builtin_key: str | None = None,
        created_at: str = "",
        updated_at: str = "",
    ) -> None:
        self.id = id
        self.name = name
        self.target = target
        self.pattern = pattern
        self.fields = fields
        self.priority = priority
        self.enabled = enabled
        self.builtin_key = builtin_key
        self.created_at = created_at
        self.updated_at = updated_at

    def input_text(self, *, item_name: str, item_stem: str) -> str:
        return item_stem if self.target == "stem" else item_name

    def preview(self, *, item_name: str, item_stem: str) -> LocalMetadataCandidate | None:
        return evaluate_rule(self, self.input_text(item_name=item_name, item_stem=item_stem))

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"DerivationRule(id={self.id!r}, name={self.name!r}, target={self.target!r}, "
            f"pattern={self.pattern!r}, fields={self.fields!r}, enabled={self.enabled!r})"
        )


class MetadataRuleService:
    """CRUD and evaluation for the ``metadata_derivation_rules`` table."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def _row_to_rule(self, row) -> DerivationRule:
        try:
            fields_raw = json.loads(str(row["fields_json"] or "{}"))
        except (TypeError, ValueError):
            fields_raw = {}
        fields = (
            {str(key): str(value) for key, value in fields_raw.items()}
            if isinstance(fields_raw, Mapping)
            else {}
        )
        return DerivationRule(
            id=int(row["id"]),
            name=str(row["name"]),
            target=str(row["target"]),
            pattern=str(row["pattern"]),
            fields=fields,
            priority=int(row["priority"]),
            enabled=bool(row["enabled"]),
            builtin_key=row["builtin_key"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def localized_name(self, rule: DerivationRule, language: str) -> str:
        """Display name for a rule in the current UI language.

        Built-in presets are stored with a canonical name; as long as the
        stored name matches any preset translation the user has not renamed
        the rule, so the current language's preset name is shown.  Once the
        user saves a custom name it no longer matches and is returned as-is.
        """
        if not rule.builtin_key:
            return rule.name
        for preset in _PRESETS:
            if preset["builtin_key"] != rule.builtin_key:
                continue
            names = preset.get("names")
            if isinstance(names, Mapping):
                known = {str(value) for value in names.values() if value}
                if rule.name in known:
                    return _preset_name(preset, language)
            break
        return rule.name

    def ensure_seeded(self, language: str = "zh_CN") -> None:
        """Insert built-in presets once per database (deletions stay deleted).

        Built-in names are always stored in the canonical ``zh_CN`` form;
        display localization happens in :meth:`localized_name`, so switching
        the UI language never rewrites or locks a stored rule name.
        """
        del language
        with self.database.connection() as connection:
            seeded = connection.execute(
                "SELECT value FROM app_meta WHERE key = ?",
                ("metadata_derivation_rules_seeded",),
            ).fetchone()
            if seeded is not None:
                return
            now = _utc_now()
            for preset in _PRESETS:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO metadata_derivation_rules (
                        name, target, pattern, fields_json, priority, enabled,
                        builtin_key, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        _preset_name(preset, "zh_CN"),
                        str(preset["target"]),
                        str(preset["pattern"]),
                        json.dumps(preset["fields"], ensure_ascii=False),
                        int(preset["priority"]),
                        str(preset["builtin_key"]),
                        now,
                        now,
                    ),
                )
            connection.execute(
                """
                INSERT INTO app_meta(key, value) VALUES(?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("metadata_derivation_rules_seeded", now),
            )
            connection.commit()

    def list_rules(self) -> list[DerivationRule]:
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM metadata_derivation_rules
                ORDER BY priority ASC, id ASC
                """
            ).fetchall()
        return [self._row_to_rule(row) for row in rows]

    def get_rule(self, rule_id: int) -> DerivationRule | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM metadata_derivation_rules WHERE id = ?", (int(rule_id),)
            ).fetchone()
        return self._row_to_rule(row) if row is not None else None

    def create_rule(
        self,
        *,
        name: str,
        target: str = "stem",
        pattern: str,
        fields: Mapping[str, str],
        priority: int = 100,
        enabled: bool = True,
    ) -> DerivationRule:
        cleaned = validate_rule_values(
            name=name, target=target, pattern=pattern, fields=fields, priority=priority
        )
        cleaned_name, cleaned_target, cleaned_pattern, cleaned_fields, cleaned_priority = cleaned
        now = _utc_now()
        with self.database.connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO metadata_derivation_rules (
                    name, target, pattern, fields_json, priority, enabled,
                    builtin_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    cleaned_name,
                    cleaned_target,
                    cleaned_pattern,
                    json.dumps(cleaned_fields, ensure_ascii=False),
                    cleaned_priority,
                    1 if enabled else 0,
                    now,
                    now,
                ),
            )
            connection.commit()
            new_id = cursor.lastrowid
        rule = self.get_rule(int(new_id)) if new_id is not None else None
        if rule is None:  # pragma: no cover - defensive
            raise MetadataValidationError("Could not create derivation rule.")
        return rule

    def update_rule(
        self,
        rule_id: int,
        *,
        name: str,
        target: str,
        pattern: str,
        fields: Mapping[str, str],
        priority: int,
        enabled: bool,
    ) -> DerivationRule:
        cleaned = validate_rule_values(
            name=name, target=target, pattern=pattern, fields=fields, priority=priority
        )
        cleaned_name, cleaned_target, cleaned_pattern, cleaned_fields, cleaned_priority = cleaned
        now = _utc_now()
        with self.database.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE metadata_derivation_rules SET
                    name = ?, target = ?, pattern = ?, fields_json = ?,
                    priority = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    cleaned_name,
                    cleaned_target,
                    cleaned_pattern,
                    json.dumps(cleaned_fields, ensure_ascii=False),
                    cleaned_priority,
                    1 if enabled else 0,
                    now,
                    int(rule_id),
                ),
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise MetadataValidationError("Derivation rule no longer exists.")
        rule = self.get_rule(int(rule_id))
        if rule is None:  # pragma: no cover - defensive
            raise MetadataValidationError("Derivation rule no longer exists.")
        return rule

    def set_enabled(self, rule_id: int, enabled: bool) -> None:
        with self.database.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE metadata_derivation_rules
                SET enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (1 if enabled else 0, _utc_now(), int(rule_id)),
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise MetadataValidationError("Derivation rule no longer exists.")

    def delete_rule(self, rule_id: int) -> bool:
        with self.database.connection() as connection:
            cursor = connection.execute(
                "DELETE FROM metadata_derivation_rules WHERE id = ?", (int(rule_id),)
            )
            connection.commit()
        return cursor.rowcount > 0

    def restore_builtin_rules(self, language: str = "zh_CN") -> None:
        """Re-create or reset every built-in preset without touching custom rules.

        Like :meth:`ensure_seeded`, names are stored canonically in ``zh_CN``;
        display language is resolved on read.
        """
        del language
        now = _utc_now()
        with self.database.connection() as connection:
            for preset in _PRESETS:
                connection.execute(
                    """
                    INSERT INTO metadata_derivation_rules (
                        name, target, pattern, fields_json, priority, enabled,
                        builtin_key, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                    ON CONFLICT(builtin_key) DO UPDATE SET
                        name = excluded.name,
                        target = excluded.target,
                        pattern = excluded.pattern,
                        fields_json = excluded.fields_json,
                        priority = excluded.priority,
                        enabled = 1,
                        updated_at = excluded.updated_at
                    """,
                    (
                        _preset_name(preset, "zh_CN"),
                        str(preset["target"]),
                        str(preset["pattern"]),
                        json.dumps(preset["fields"], ensure_ascii=False),
                        int(preset["priority"]),
                        str(preset["builtin_key"]),
                        now,
                        now,
                    ),
                )
            connection.execute(
                """
                INSERT INTO app_meta(key, value) VALUES(?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("metadata_derivation_rules_seeded", now),
            )
            connection.commit()

    def matching_candidates(
        self, *, item_name: str, item_stem: str
    ) -> list[LocalMetadataCandidate]:
        """Return one candidate per enabled rule that matches the item name."""
        candidates: list[LocalMetadataCandidate] = []
        for rule in self.list_rules():
            if not rule.enabled:
                continue
            try:
                candidate = rule.preview(item_name=item_name, item_stem=item_stem)
            except DerivationRuleError:
                continue
            if candidate is not None:
                candidates.append(candidate)
        return candidates


__all__ = [
    "DerivationRule",
    "DerivationRuleError",
    "MetadataRuleService",
    "RULE_TARGETS",
    "evaluate_rule",
    "normalize_derived_value",
    "preset_display_name",
    "validate_rule_values",
]
