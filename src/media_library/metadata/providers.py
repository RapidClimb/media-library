"""Provider interface, registry, candidate matching, and the DLsite boundary."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .models import MetadataCandidate, MetadataQuery

logger = logging.getLogger(__name__)

# RJ work numbers: older codes use six digits, current DLsite codes use eight.
_RJ_CODE_RE = re.compile(r"(?i)(?<![A-Z0-9])RJ(\d{6,8})(?![0-9])")
_DLsite_WORK_URL = "https://www.dlsite.com/maniax/work/=/product_id/{code}.html"


def extract_rj_codes(text_text: str) -> list[str]:
    """Extract unique uppercase RJ work numbers from titles, text, or URLs."""
    codes: list[str] = []
    for match in _RJ_CODE_RE.finditer(text_text or ""):
        code = f"RJ{match.group(1)}"
        if code not in codes:
            codes.append(code)
    return codes


def dlsite_product_url(code: str) -> str:
    return _DLsite_WORK_URL.format(code=code.upper())


@runtime_checkable
class MetadataProvider(Protocol):
    """Interface every metadata source implements.

    Providers return candidates only; they never write database or media files.
    ``configured`` is False for reserved interfaces without credentials/API.
    """

    provider_id: str
    display_name: str
    configured: bool
    online_lookup_enabled: bool
    identify_only: bool

    def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]: ...


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    provider_id: str
    display_name: str
    configured: bool
    online_lookup_enabled: bool
    identify_only: bool
    enabled: bool = True

    @property
    def state(self) -> str:
        if not self.enabled:
            return "disabled"
        if not self.configured:
            return "unconfigured"
        if self.identify_only and not self.online_lookup_enabled:
            return "identify_only"
        if self.online_lookup_enabled:
            return "online"
        return "configured"


def provider_available(provider: MetadataProvider) -> bool:
    """True when a provider is both configured and switched on in settings."""
    return bool(provider.configured and getattr(provider, "source_enabled", True))


class DlsiteProvider:
    """DLsite boundary: recognise RJ numbers and links; no page scraping is enabled.

    Public-page accessibility and terms could not be verified for this stage, and
    DLsite product pages may require age or login confirmation. The provider is
    therefore intentionally limited to identifier recognition and a canonical
    source link; the user confirms binding and supplies metadata manually.
    """

    provider_id = "dlsite"
    display_name = "DLsite"
    configured = True
    online_lookup_enabled = False
    identify_only = True

    def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]:
        query_codes = extract_rj_codes(query.text)
        if query_codes:
            codes, confidence, reason = query_codes, 100, "rj_from_query"
        else:
            codes = extract_rj_codes(f"{query.item_title}\n{query.item_name}")
            confidence, reason = 95, "rj_in_title"
        return [
            MetadataCandidate(
                provider_id=self.provider_id,
                provider_item_id=code,
                confidence=confidence,
                reason=reason,
                source_url=dlsite_product_url(code),
            )
            for code in codes
        ]


class PlaceholderProvider:
    """Reserved provider slot for a source whose API/credentials are not set up."""

    configured = False
    online_lookup_enabled = False
    identify_only = False

    def __init__(self, provider_id: str, display_name: str) -> None:
        self.provider_id = provider_id
        self.display_name = display_name

    def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]:
        del query
        return []


class MetadataProviderRegistry:
    def __init__(self, providers: Iterable[MetadataProvider] = ()) -> None:
        self._providers: dict[str, MetadataProvider] = {}
        for provider in providers:
            self.register(provider)

    def register(self, provider: MetadataProvider) -> None:
        if provider.provider_id in self._providers:
            raise ValueError(f"Metadata provider already registered: {provider.provider_id}")
        self._providers[provider.provider_id] = provider

    def get(self, provider_id: str) -> MetadataProvider | None:
        return self._providers.get(provider_id)

    def providers(self) -> tuple[MetadataProvider, ...]:
        return tuple(self._providers.values())

    def active_providers(self) -> tuple[MetadataProvider, ...]:
        return tuple(
            provider for provider in self._providers.values() if provider_available(provider)
        )

    def statuses(self) -> tuple[ProviderStatus, ...]:
        return tuple(
            ProviderStatus(
                provider_id=provider.provider_id,
                display_name=provider.display_name,
                configured=provider.configured,
                online_lookup_enabled=provider.online_lookup_enabled,
                identify_only=provider.identify_only,
                enabled=bool(getattr(provider, "source_enabled", True)),
            )
            for provider in self._providers.values()
        )


def default_registry() -> MetadataProviderRegistry:
    """DLsite is the only active source; other slots stay explicitly unconfigured."""
    return MetadataProviderRegistry(
        [
            DlsiteProvider(),
            PlaceholderProvider("igdb", "IGDB"),
            PlaceholderProvider("steam", "Steam"),
            PlaceholderProvider("bangumi", "Bangumi"),
            PlaceholderProvider("tmdb", "TMDB"),
        ]
    )


class MetadataMatcher:
    """Ask active providers for candidates, then sort and deduplicate them."""

    def __init__(self, registry: MetadataProviderRegistry) -> None:
        self.registry = registry

    def search(
        self,
        query: MetadataQuery,
        *,
        provider_ids: Iterable[str] | None = None,
        strict: bool = False,
    ) -> list[MetadataCandidate]:
        if provider_ids is None:
            providers = self.registry.active_providers()
        else:
            requested = set(provider_ids)
            providers = [
                provider
                for provider in self.registry.providers()
                if provider.provider_id in requested and provider_available(provider)
            ]
        best: dict[tuple[str, str], MetadataCandidate] = {}
        for provider in providers:
            try:
                found = provider.find_candidates(query)
            except Exception:
                logger.exception("Metadata provider %s failed", provider.provider_id)
                if strict:
                    raise
                continue
            for candidate in found:
                if candidate.provider_id != provider.provider_id:
                    logger.warning(
                        "Provider %s returned candidate for %s; ignoring",
                        provider.provider_id,
                        candidate.provider_id,
                    )
                    continue
                key = (candidate.provider_id, candidate.provider_item_id)
                previous = best.get(key)
                if previous is None or candidate.confidence > previous.confidence:
                    best[key] = candidate
        return sorted(
            best.values(),
            key=lambda candidate: (
                -candidate.confidence,
                candidate.provider_id.casefold(),
                candidate.provider_item_id,
            ),
        )

    def search_partial(
        self, query: MetadataQuery, *, provider_ids: Iterable[str] | None = None
    ) -> tuple[list[MetadataCandidate], dict[str, str]]:
        """Search all requested providers, returning candidates and per-source errors.

        Used by "all online" searches so a total outage is distinguishable from
        a genuine no-result answer. Never raises provider exceptions.
        """
        if provider_ids is None:
            providers = self.registry.active_providers()
        else:
            requested = set(provider_ids)
            providers = [
                provider
                for provider in self.registry.providers()
                if provider.provider_id in requested and provider_available(provider)
            ]
        best: dict[tuple[str, str], MetadataCandidate] = {}
        errors: dict[str, str] = {}
        for provider in providers:
            try:
                found = provider.find_candidates(query)
            except Exception as exc:
                logger.exception("Metadata provider %s failed", provider.provider_id)
                errors[provider.provider_id] = f"{type(exc).__name__}: {exc}"
                continue
            for candidate in found:
                if candidate.provider_id != provider.provider_id:
                    logger.warning(
                        "Provider %s returned candidate for %s; ignoring",
                        provider.provider_id,
                        candidate.provider_id,
                    )
                    continue
                key = (candidate.provider_id, candidate.provider_item_id)
                previous = best.get(key)
                if previous is None or candidate.confidence > previous.confidence:
                    best[key] = candidate
        ordered = sorted(
            best.values(),
            key=lambda candidate: (
                -candidate.confidence,
                candidate.provider_id.casefold(),
                candidate.provider_item_id,
            ),
        )
        return ordered, errors
