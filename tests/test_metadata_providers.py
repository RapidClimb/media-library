from __future__ import annotations

import pytest

from media_library.metadata import (
    DlsiteProvider,
    MetadataCandidate,
    MetadataMatcher,
    MetadataProviderRegistry,
    MetadataQuery,
    PlaceholderProvider,
    default_registry,
    dlsite_product_url,
    extract_rj_codes,
)


def test_extract_rj_codes_from_titles_text_and_urls() -> None:
    assert extract_rj_codes("作品 RJ01234567") == ["RJ01234567"]
    assert extract_rj_codes("rj123456 与 RJ654321") == ["RJ123456", "RJ654321"]
    assert extract_rj_codes("RJ01234567 and RJ01234567 again") == ["RJ01234567"]
    assert extract_rj_codes("https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html") == [
        "RJ01234567"
    ]
    assert extract_rj_codes("RJ012345678") == []
    assert extract_rj_codes("RJ01234") == []
    assert extract_rj_codes("abcRJ01234567") == []
    assert extract_rj_codes("") == []
    assert dlsite_product_url("rj01234567") == (
        "https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html"
    )


def test_dlsite_provider_only_identifies_rj_numbers_and_links() -> None:
    provider = DlsiteProvider()
    assert provider.configured is True
    assert provider.identify_only is True
    assert provider.online_lookup_enabled is False

    candidates = provider.find_candidates(MetadataQuery(item_title="【RJ01234567】作品"))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.provider_id == "dlsite"
    assert candidate.provider_item_id == "RJ01234567"
    assert candidate.confidence == 95
    assert candidate.reason == "rj_in_title"
    assert candidate.source_url == (
        "https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html"
    )
    assert candidate.field_values() == {}
    assert candidate.title is None

    from_query = provider.find_candidates(
        MetadataQuery(
            item_title="【RJ01234567】作品",
            text=" https://www.dlsite.com/maniax/work/=/product_id/rj02345678.html ",
        )
    )
    assert len(from_query) == 1
    assert from_query[0].provider_item_id == "RJ02345678"
    assert from_query[0].confidence == 100
    assert from_query[0].reason == "rj_from_query"
    assert provider.find_candidates(MetadataQuery(item_title="没有编号")) == []
    assert (
        provider.find_candidates(MetadataQuery(item_title="", item_name="RJ000123"))[0].confidence
        == 95
    )

    status = default_registry().get("dlsite")
    assert status is not None
    assert status.display_name == "DLsite"


class FakeProvider:
    online_lookup_enabled = True
    identify_only = False
    configured = True

    def __init__(
        self, provider_id: str, candidates: list[MetadataCandidate], *, fail: bool = False
    ) -> None:
        self.provider_id = provider_id
        self.display_name = provider_id.upper()
        self.candidates = candidates
        self.fail = fail
        self.queries: list[MetadataQuery] = []

    def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]:
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("synthetic provider failure")
        return list(self.candidates)


def test_registry_and_matcher_sort_dedupe_and_skip_unavailable() -> None:
    registry = default_registry()
    assert [provider.provider_id for provider in registry.providers()] == [
        "dlsite",
        "igdb",
        "steam",
        "bangumi",
        "tmdb",
    ]
    statuses = {status.provider_id: status.state for status in registry.statuses()}
    assert statuses["dlsite"] == "identify_only"
    assert all(statuses[key] == "unconfigured" for key in ("igdb", "steam", "bangumi", "tmdb"))
    assert [provider.provider_id for provider in registry.active_providers()] == ["dlsite"]
    with pytest.raises(ValueError):
        registry.register(DlsiteProvider())

    placeholder = PlaceholderProvider("custom", "Custom")
    assert placeholder.find_candidates(MetadataQuery()) == []
    assert placeholder.configured is False

    first = MetadataCandidate(
        "fake_a", "A1", 80, "r", title="A1", source_url="https://example.test/a1"
    )
    second = MetadataCandidate("fake_a", "A2", 40, "r", title="A2")
    lower_duplicate = MetadataCandidate("fake_a", "A1", 60, "r", title="A1 lower")
    other = MetadataCandidate("fake_b", "B1", 70, "r", title="B1")
    wrong_provider = MetadataCandidate("somebody_else", "X1", 99, "r", title="X1")
    fake_a = FakeProvider("fake_a", [first, second, wrong_provider, lower_duplicate])
    fake_b = FakeProvider("fake_b", [other])
    broken = FakeProvider("broken", [], fail=True)
    registry = MetadataProviderRegistry(
        [PlaceholderProvider("reserved", "Reserved"), fake_a, fake_b, broken]
    )
    query = MetadataQuery(item_title="Title", text="lookup")
    result = MetadataMatcher(registry).search(query)
    assert [candidate.provider_item_id for candidate in result] == ["A1", "B1", "A2"]
    assert [candidate.title for candidate in result] == ["A1", "B1", "A2"]
    assert [candidate.confidence for candidate in result] == [80, 70, 40]
    assert fake_a.queries == [query]
    assert fake_b.queries == [query]
    assert broken.queries == [query]

    dlsite_only = MetadataMatcher(default_registry()).search(
        MetadataQuery(item_title="x", text="rj01234567")
    )
    assert len(dlsite_only) == 1
    assert dlsite_only[0].provider_id == "dlsite"
    assert dlsite_only[0].confidence == 100
