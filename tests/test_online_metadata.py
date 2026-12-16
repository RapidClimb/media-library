from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.metadata import (
    BangumiProvider,
    MetadataCandidate,
    MetadataMatcher,
    MetadataQuery,
    SourceFetchError,
    SteamProvider,
    TmdbProvider,
    VndbProvider,
    online_registry,
)
from media_library.settings import AppSettings, SettingsStore
from media_library.ui.metadata_dialog import MetadataDialog


class FakeHttp:
    def __init__(self, routes: dict[str, list[object]]) -> None:
        self.routes = {
            key: (list(value) if isinstance(value, list) else [value])
            for key, value in routes.items()
        }
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        for fragment, responses in self.routes.items():
            if fragment in url:
                response = responses.pop(0) if len(responses) > 1 else responses[0]
                if isinstance(response, tuple):
                    return response
                return 200, json.dumps(response, ensure_ascii=False).encode("utf-8")
        return 404, b"{}"


def test_steam_provider_matches_name_and_maps_store_details() -> None:
    fake = FakeHttp(
        {
            "storesearch": {
                "items": [
                    {"id": 10, "name": "Portal 2"},
                    {"id": 20, "name": "Portal Stories"},
                ]
            },
            "appids=10": {
                "10": {
                    "success": True,
                    "data": {
                        "name": "Portal 2",
                        "developers": ["Valve"],
                        "publishers": ["Valve"],
                        "release_date": {"date": "19 Apr, 2011"},
                        "about_the_game": "<p>Now includes <b>co-op</b>.</p>",
                    },
                }
            },
            "appids=20": {"20": {"success": True, "data": {"name": "Portal Stories"}}},
        }
    )
    provider = SteamProvider(http_request=fake, min_interval=0)
    query = MetadataQuery(item_title="Portal 2", language="zh_CN")
    candidates = provider.find_candidates(query)
    assert [item.provider_item_id for item in candidates] == ["10", "20"]
    first = candidates[0]
    assert first.provider_id == "steam"
    assert first.title == "Portal 2"
    assert first.creator == "Valve"
    assert first.release_date == "19 Apr, 2011"
    assert first.description == "Now includes co-op."
    assert first.confidence == 92
    assert first.reason == "steam_name_match"
    assert first.source_url == "https://store.steampowered.com/app/10/"
    _, search_url, headers, _ = fake.calls[0]
    assert "term=Portal+2" in search_url
    assert "l=schinese" in search_url
    assert "MediaLibrary/" in headers["User-Agent"]


def test_online_provider_cache_avoids_duplicate_requests() -> None:
    fake = FakeHttp({"storesearch": {"items": [{"id": 10, "name": "Portal 2"}]}})
    fake.routes["appids=10"] = [{"10": {"success": True, "data": {"name": "Portal 2"}}}]
    provider = SteamProvider(http_request=fake, min_interval=0, cache_ttl_seconds=60)
    query = MetadataQuery(item_title="Portal 2")
    assert len(provider.find_candidates(query)) == 1
    calls = len(fake.calls)
    assert len(provider.find_candidates(query)) == 1
    assert len(fake.calls) == calls
    assert provider.find_candidates(MetadataQuery(item_title="Portal 2", language="en"))[
        0
    ].title == ("Portal 2")


def test_bangumi_provider_uses_subject_type_and_infobox_creator() -> None:
    fake = FakeHttp(
        {
            "api.bgm.tv/search/subject/": {
                "list": [{"id": 42, "name": "Steins;Gate", "name_cn": "命运石之门"}]
            },
            "api.bgm.tv/v0/subjects/42": {
                "name": "Steins;Gate",
                "name_cn": "命运石之门",
                "date": "2011-04-05",
                "summary": "A story about time travel.",
                "infobox": [
                    {"key": "动画制作", "value": "White Fox"},
                    {"key": "原作", "value": "5pb."},
                ],
            },
        }
    )
    provider = BangumiProvider(http_request=fake, min_interval=0)
    candidates = provider.find_candidates(MetadataQuery(item_title="命运石之门", category="anime"))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.provider_id == "bangumi"
    assert candidate.provider_item_id == "42"
    assert candidate.title == "命运石之门"
    assert candidate.original_title == "Steins;Gate"
    assert candidate.creator == "White Fox / 5pb."
    assert candidate.release_date == "2011-04-05"
    assert candidate.source_url == "https://bgm.tv/subject/42"
    assert "type=2" in fake.calls[0][1]
    assert candidate.confidence >= 80


def test_vndb_provider_posts_search_and_maps_developers() -> None:
    fake = FakeHttp(
        {
            "api.vndb.org/kana/vn": {
                "results": [
                    {
                        "id": "v17",
                        "title": "Everlasting Summer",
                        "alttitle": "Бесконечное лето",
                        "released": "2013-12-27",
                        "description": "A visual novel.",
                        "developers": [{"name": "Soviet Games"}],
                    }
                ]
            }
        }
    )
    provider = VndbProvider(http_request=fake, min_interval=0)
    candidates = provider.find_candidates(MetadataQuery(item_title="Everlasting Summer"))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.provider_id == "vndb"
    assert candidate.provider_item_id == "v17"
    assert candidate.original_title == "Бесконечное лето"
    assert candidate.creator == "Soviet Games"
    assert candidate.source_url == "https://vndb.org/v17"
    method, _url, headers, body = fake.calls[0]
    assert method == "POST"
    assert headers["Content-Type"].startswith("application/json")
    assert json.loads(body or b"{}")["filters"] == ["search", "=", "Everlasting Summer"]


def test_tmdb_provider_is_optional_until_environment_key_is_present(monkeypatch) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_API_KEY", raising=False)
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", raising=False)
    fake = FakeHttp({})
    provider = TmdbProvider(http_request=fake, min_interval=0)
    assert provider.configured is False
    assert provider.find_candidates(MetadataQuery(item_title="Matrix")) == []
    assert fake.calls == []

    monkeypatch.setenv("MEDIA_LIBRARY_TMDB_API_KEY", "test-key")
    provider = TmdbProvider(http_request=fake, min_interval=0)
    fake.routes["search/multi"] = [
        {
            "results": [
                {
                    "media_type": "movie",
                    "id": 603,
                    "title": "The Matrix",
                    "original_title": "The Matrix",
                    "overview": "A hacker learns the truth.",
                    "release_date": "1999-03-30",
                },
                {"media_type": "person", "id": 1, "name": "Someone"},
            ]
        }
    ]
    candidates = provider.find_candidates(MetadataQuery(item_title="The Matrix"))
    assert provider.configured is True
    assert len(candidates) == 1
    assert candidates[0].provider_item_id == "movie-603"
    assert candidates[0].provider_id == "tmdb"
    assert candidates[0].source_url == "https://www.themoviedb.org/movie/603"
    params = parse_qs(urlparse(fake.calls[0][1]).query)
    assert params["api_key"] == ["test-key"]


def test_online_registry_exposes_sources_and_selected_matcher(monkeypatch) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_API_KEY", raising=False)
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", raising=False)
    registry = online_registry()
    assert [provider.provider_id for provider in registry.providers()] == [
        "dlsite",
        "steam",
        "bangumi",
        "vndb",
        "tmdb",
        "igdb",
    ]
    states = {status.provider_id: status.state for status in registry.statuses()}
    assert states["dlsite"] == "identify_only"
    assert states["steam"] == states["bangumi"] == states["vndb"] == "online"
    assert states["tmdb"] == states["igdb"] == "unconfigured"


def test_http_error_becomes_source_fetch_error_and_strict_matcher_raises() -> None:
    fake = FakeHttp({"storesearch": [(503, b"service unavailable")]})
    provider = SteamProvider(http_request=fake, min_interval=0)
    with pytest.raises(SourceFetchError, match="HTTP 503"):
        provider.find_candidates(MetadataQuery(item_title="Portal 2"))
    registry = online_registry(http_request=fake)
    query = MetadataQuery(item_title="Portal 2")
    with pytest.raises(SourceFetchError):
        MetadataMatcher(registry).search(query, provider_ids=["steam"], strict=True)


def test_provider_ids_limit_search_to_selected_source() -> None:
    fake = FakeHttp({"storesearch": {"items": [{"id": 10, "name": "Portal 2"}]}})
    fake.routes["appids=10"] = [{"10": {"success": True, "data": {"name": "Portal 2"}}}]
    registry = online_registry(http_request=fake)
    matcher = MetadataMatcher(registry)
    result = matcher.search(MetadataQuery(item_title="Portal 2"), provider_ids=["steam"])
    assert len(result) == 1
    assert result[0].provider_id == "steam"
    assert all(call[1].startswith("https://store.steampowered.com/") for call in fake.calls)


def test_metadata_dialog_online_search_runs_off_thread_and_binds_confirmed(
    qapp: QApplication, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    folder = home / "游戏" / "Portal 2"
    folder.mkdir(parents=True)
    (folder / "readme.txt").write_text("x", encoding="utf-8")
    context.library.scan(categories=["games"])
    item = context.library.list_items("games")[0]
    fake = FakeHttp({"storesearch": {"items": [{"id": 10, "name": "Portal 2"}]}})
    fake.routes["appids=10"] = [
        {
            "10": {
                "success": True,
                "data": {
                    "name": "Portal 2",
                    "developers": ["Valve"],
                    "release_date": {"date": "2011-04-19"},
                },
            }
        }
    ]
    context.metadata_matcher = MetadataMatcher(online_registry(http_request=fake))
    dialog = MetadataDialog(context, item)
    try:
        values = [
            dialog._source_combo.itemData(index) for index in range(dialog._source_combo.count())
        ]
        assert "steam" in values and "bangumi" in values and "vndb" in values
        dialog._source_combo.setCurrentIndex(values.index("steam"))
        dialog._lookup_input.setText("Portal 2")
        dialog._search_clicked()
        deadline = time.monotonic() + 5.0
        while dialog._candidate_list.count() == 0 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        assert "Steam" in dialog._candidate_list.item(0).text()
        assert dialog._bind_button.isEnabled() is True
        dialog._bind_selected_candidate()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.link is not None and effective.link.provider_id == "steam"
        assert effective.fields["title"] == "Portal 2"
        assert effective.fields["creator"] == "Valve"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_metadata_dialog_local_search_replaces_pending_remote_request(
    qapp: QApplication, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    folder = home / "游戏" / "Portal 2"
    folder.mkdir(parents=True)
    (folder / "readme.txt").write_text("x", encoding="utf-8")
    context.library.scan(categories=["games"])
    item = context.library.list_items("games")[0]
    fake = FakeHttp({"storesearch": {"items": [{"id": 10, "name": "Portal 2"}]}})
    fake.routes["appids=10"] = [
        {"10": {"success": True, "data": {"name": "Portal 2", "developers": ["Valve"]}}}
    ]
    context.metadata_matcher = MetadataMatcher(online_registry(http_request=fake))
    dialog = MetadataDialog(context, item)
    try:
        values = [
            dialog._source_combo.itemData(index) for index in range(dialog._source_combo.count())
        ]
        dialog._source_combo.setCurrentIndex(values.index("steam"))
        dialog._lookup_input.setText("Portal 2")
        dialog._search_candidates("Portal 2")
        assert dialog._lookup_button.isEnabled() is False

        # A synchronous local search supersedes the pending remote request.
        dialog._source_combo.setCurrentIndex(values.index("__identify__"))
        dialog._search_candidates("Portal 2")
        assert dialog._lookup_button.isEnabled() is True

        deadline = time.monotonic() + 5.0
        while len(fake.calls) < 2 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        # The stale remote reply is ignored and cannot leave the button stuck.
        assert dialog._lookup_button.isEnabled() is True
        assert dialog._candidate_list.count() == 0
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_metadata_dialog_keeps_partial_results_and_surfaces_source_errors(
    qapp: QApplication, tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    folder = home / "游戏" / "Portal 2"
    folder.mkdir(parents=True)
    (folder / "readme.txt").write_text("x", encoding="utf-8")
    context.library.scan(categories=["games"])
    item = context.library.list_items("games")[0]

    responses = [
        (
            [MetadataCandidate("steam", "10", 90, "name_match", title="Portal 2", creator="Valve")],
            {"bangumi": "connection timed out"},
        ),
        ([], {"steam": "connection refused"}),
    ]
    calls: list[tuple[str, ...]] = []

    def fake_search_partial(query: MetadataQuery, *, provider_ids=None):
        del query
        calls.append(tuple(provider_ids or ()))
        return responses.pop(0)

    monkeypatch.setattr(context.metadata_matcher, "search_partial", fake_search_partial)
    dialog = MetadataDialog(context, item)
    try:
        values = [
            dialog._source_combo.itemData(index) for index in range(dialog._source_combo.count())
        ]
        dialog._source_combo.setCurrentIndex(values.index("__all_online__"))

        dialog._search_candidates("Portal 2")
        deadline = time.monotonic() + 5.0
        while not dialog._lookup_button.isEnabled() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert len(calls) == 1 and len(calls[0]) > 1
        # A failure from one source must not discard usable candidates from
        # the others, and the partial error has to stay visible.
        assert dialog._candidate_list.count() == 1
        assert dialog._bind_button.isEnabled() is True
        assert dialog._candidates[0].provider_item_id == "10"
        partial_status = dialog._status_label.text()
        assert "1" in partial_status and "部分来源失败" in partial_status
        assert "Bangumi" in partial_status and "connection timed out" in partial_status

        # With no candidates at all, the full-failure status names the source.
        dialog._search_candidates("Portal 2")
        deadline = time.monotonic() + 5.0
        while not dialog._lookup_button.isEnabled() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert len(calls) == 2
        assert dialog._candidate_list.count() == 0
        assert "查询失败：全部在线来源" in dialog._status_label.text()
        assert "__all_online__" not in dialog._status_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_saved_online_source_switches_and_tmdb_credentials_drive_registry(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_API_KEY", raising=False)
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", raising=False)
    store = SettingsStore(tmp_path / "config.json")
    store.save(AppSettings(online_metadata_sources=("steam", "tmdb"), tmdb_api_key="saved-key"))
    fake = FakeHttp(
        {
            "storesearch": {"items": []},
            "search/multi": {
                "results": [
                    {
                        "media_type": "movie",
                        "id": 603,
                        "title": "The Matrix",
                        "release_date": "1999-03-30",
                    }
                ]
            },
        }
    )
    registry = online_registry(settings_supplier=store.load, http_request=fake)
    statuses = {status.provider_id: status for status in registry.statuses()}
    assert statuses["steam"].state == "online"
    assert statuses["bangumi"].state == "disabled"
    assert statuses["vndb"].state == "disabled"
    assert statuses["tmdb"].state == "online"
    assert statuses["igdb"].state == "unconfigured"
    active = [provider.provider_id for provider in registry.active_providers()]
    assert "steam" in active and "tmdb" in active
    assert "bangumi" not in active and "vndb" not in active and "igdb" not in active

    matcher = MetadataMatcher(registry)
    query = MetadataQuery(item_title="The Matrix", category="videos", language="zh_CN")
    results = matcher.search(query)
    assert any(candidate.provider_id == "tmdb" for candidate in results)
    tmdb_calls = [call for call in fake.calls if "search/multi" in call[1]]
    assert len(tmdb_calls) == 1
    assert parse_qs(urlparse(tmdb_calls[0][1]).query)["api_key"] == ["saved-key"]

    # Explicitly requesting a disabled source returns nothing and makes no request.
    calls_before = len(fake.calls)
    assert matcher.search(query, provider_ids=["bangumi", "vndb"]) == []
    assert len(fake.calls) == calls_before

    # Disabling every source leaves only local DLsite identifier recognition active.
    store.save(AppSettings(online_metadata_sources=()))
    assert registry.active_providers() == (registry.get("dlsite"),)
    assert matcher.search(query) == []
    assert len(fake.calls) == calls_before

    # A saved v4 Read Access Token uses a bearer header instead of a query key.
    store.save(
        AppSettings(online_metadata_sources=("tmdb",), tmdb_api_key="header.payload.signature")
    )
    fake.calls.clear()
    matcher.search(MetadataQuery(item_title="Another Movie", category="videos", language="zh_CN"))
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert "api_key=" not in call[1]
    assert call[2]["Authorization"] == "Bearer header.payload.signature"

    # Environment variables retain precedence over a saved key.
    store.save(AppSettings(online_metadata_sources=("tmdb",), tmdb_api_key="saved-key"))
    monkeypatch.setenv("MEDIA_LIBRARY_TMDB_API_KEY", "env-key")
    assert registry.get("tmdb").configured is True
    fake.calls.clear()
    matcher.search(MetadataQuery(item_title="Env Movie", category="videos", language="zh_CN"))
    assert parse_qs(urlparse(fake.calls[0][1]).query)["api_key"] == ["env-key"]


def test_metadata_dialog_source_list_and_status_respect_enabled_switches(
    qapp: QApplication, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    (home / "游戏" / "Game").mkdir(parents=True)
    (home / "游戏" / "Game" / "readme.txt").write_text("x", encoding="utf-8")
    context.library.scan(categories=["games"])
    item = context.library.list_items("games")[0]
    context.settings_store.save(AppSettings(online_metadata_sources=("bangumi",), tmdb_api_key=""))
    dialog = MetadataDialog(context, item)
    try:
        values = [
            dialog._source_combo.itemData(index) for index in range(dialog._source_combo.count())
        ]
        assert values == ["__identify__", "bangumi"]
        assert "Steam — 已在设置中停用" in dialog._providers_label.text()
        assert "Bangumi — 在线查询可用" in dialog._providers_label.text()
        assert "TMDB — 已在设置中停用" in dialog._providers_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_tmdb_transport_error_does_not_echo_api_key(monkeypatch) -> None:
    secret = "placeholder-key"
    monkeypatch.setenv("MEDIA_LIBRARY_TMDB_API_KEY", secret)

    def failing_http(method, url, headers, body):
        del method, headers, body
        raise RuntimeError(f"could not open {url}?api_key={secret}")

    provider = TmdbProvider(http_request=failing_http, min_interval=0)
    with pytest.raises(SourceFetchError) as excinfo:
        provider.find_candidates(MetadataQuery(item_title="The Matrix"))
    message = str(excinfo.value)
    assert "network error" in message
    assert secret not in message
    assert "api_key" not in message
    assert excinfo.value.__cause__ is None
