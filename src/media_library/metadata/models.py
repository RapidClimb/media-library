"""Value objects shared by metadata providers and the metadata service."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from .url_safety import UrlSafetyError, validate_candidate_cover_url

METADATA_FIELDS: tuple[str, ...] = (
    "title",
    "original_title",
    "creator",
    "release_date",
    "description",
    "artists",
    "voice_actors",
)
METADATA_FIELD_MAX_LENGTHS: dict[str, int] = {
    "title": 300,
    "original_title": 300,
    "creator": 300,
    "release_date": 100,
    "description": 6000,
    "artists": 300,
    "voice_actors": 300,
}


class MetadataError(RuntimeError):
    """A metadata or provider boundary problem."""


class MetadataValidationError(MetadataError, ValueError):
    """A metadata value failed validation."""


@dataclass(frozen=True, slots=True)
class MetadataQuery:
    """What a provider may inspect while looking for candidates."""

    item_title: str = ""
    item_name: str = ""
    text: str = ""
    category: str = ""
    language: str = ""


@dataclass(frozen=True, slots=True)
class MetadataCandidate:
    """One provider result, with a confidence from 0 to 100."""

    provider_id: str
    provider_item_id: str
    confidence: int
    reason: str
    title: str | None = None
    original_title: str | None = None
    creator: str | None = None
    release_date: str | None = None
    description: str | None = None
    source_url: str | None = None
    artists: str | None = None
    voice_actors: str | None = None
    cover_url: str | None = None

    def __post_init__(self) -> None:
        if not self.provider_id or not self.provider_item_id:
            raise ValueError("A candidate needs both a provider and provider item id.")
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, int):
            raise ValueError("Candidate confidence must be an integer from 0 to 100.")
        if not 0 <= self.confidence <= 100:
            raise ValueError("Candidate confidence must be between 0 and 100.")
        if self.source_url and not self.source_url.casefold().startswith(("http://", "https://")):
            raise ValueError("Candidate source_url must be an http(s) URL.")
        if self.cover_url:
            try:
                validate_candidate_cover_url(self.provider_id, self.cover_url)
            except UrlSafetyError as exc:
                raise ValueError(f"Candidate cover_url is not allowed: {exc}") from None

    def field_values(self) -> dict[str, str]:
        """Return the non-empty metadata fields carried by this candidate."""
        values: dict[str, str] = {}
        for field_name in METADATA_FIELDS:
            value = getattr(self, field_name)
            if value is not None and str(value).strip():
                values[field_name] = str(value).strip()
        return values


@dataclass(frozen=True, slots=True)
class MetadataLink:
    provider_id: str
    provider_item_id: str
    source_url: str | None
    confidence: int
    reason: str | None
    bound_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class EffectiveMetadata:
    """Effective values after ``manual > local > provider`` field merging.

    ``origins`` records which layer supplied each effective field; when that
    layer is ``local`` the matching ``source_details`` entry names the sidecar
    file or derivation rule that supplied the value.
    """

    fields: Mapping[str, str] = field(default_factory=dict)
    origins: Mapping[str, str] = field(default_factory=dict)
    link: MetadataLink | None = None
    source_details: Mapping[str, str] = field(default_factory=dict)

    @property
    def has_any(self) -> bool:
        return bool(self.fields) or self.link is not None

    @property
    def title(self) -> str | None:
        return self.fields.get("title")
