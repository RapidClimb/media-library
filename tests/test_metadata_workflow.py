from __future__ import annotations

import json
import threading
import time
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QRect, Qt

from media_library.app import bootstrap
from media_library.database import Database
from media_library.metadata import (
    BangumiProvider,
    MetadataCandidate,
    MetadataMatcher,
    MetadataProviderRegistry,
    MetadataQuery,
    OnlineMetadataProvider,
)
from media_library.metadata_health import HEALTH_ISSUES, collect_metadata_health
from media_library.online_cache import OnlineSearchCache
from media_library.ui.metadata_batch_dialog import MetadataBatchDialog
from media_library.ui.metadata_health_dialog import MetadataHealthDialog


def _write(path: Path, data: bytes | int = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else b"x" * data)


def _image_bytes(size: tuple[int, int] = (800, 600)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (30, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


class _CountingProvider(OnlineMetadataProvider):
    provider_id = "fake"
    display_name = "Fake"
    min_interval_seconds = 0
    cover_hosts = ("example.org",)

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.calls = 0

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        self.calls += 1
        return [
            MetadataCandidate(
                "fake",
                "item-1",
                88,
                "fake_match",
                title=term,
                artists="A Artist",
                voice_actors="V Actor",
                cover_url="https://example.org/cover.png",
            )
        ]


def test_online_cache_roundtrip_stats_ttl_clear_and_malformed(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    cache = OnlineSearchCache(database, ttl_seconds=60)
    candidate = MetadataCandidate(
        "steam",
        "10",
        90,
        "name_match",
        title="Portal 2",
        creator="Valve",
        artists="Ellen",
        voice_actors="Narrator",
        release_date="2011-04-19",
        description="desc",
        cover_url="https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/10/header.jpg",
    )
    key = cache.make_key("steam", "Portal  2", "games", "zh_CN")
    cache.put(
        key,
        provider_id="steam",
        query_text="Portal 2",
        category="games",
        language="zh_CN",
        candidates=[candidate],
    )
    assert cache.get(key) == [candidate]
    stats = cache.stats()
    assert (stats.total, stats.fresh) == (1, 1)
    assert OnlineSearchCache(database, ttl_seconds=0).get(key) is None
    assert OnlineSearchCache(database, ttl_seconds=0).stats().fresh == 0

    # Keys ignore extra whitespace and case in the term.
    same_key = cache.make_key("steam", "portal 2", "games", "zh_CN")
    assert same_key == key
    cache.put(
        key,
        provider_id="steam",
        query_text="Portal 2",
        category="games",
        language="zh_CN",
        candidates=[],
    )
    assert cache.get(key) == []
    assert cache.stats().total == 1

    connection = database.connect()
    try:
        connection.execute(
            "UPDATE online_metadata_cache SET candidates_json = 'not json' WHERE cache_key = ?",
            (key,),
        )
        connection.commit()
    finally:
        connection.close()
    assert cache.get(key) is None

    assert cache.clear() == 1
    assert cache.stats().total == 0


def test_matcher_search_partial_reports_every_provider_error() -> None:
    class BoomProvider:
        provider_id = "boom"
        display_name = "Boom"
        configured = True
        online_lookup_enabled = True
        identify_only = False

        def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]:
            del query
            raise RuntimeError("connection refused")

    matcher = MetadataMatcher(MetadataProviderRegistry([BoomProvider()]))
    found, errors = matcher.search_partial(
        MetadataQuery(item_title="Portal"), provider_ids=["boom"]
    )
    assert found == []
    assert "boom" in errors and "connection refused" in errors["boom"]


def test_provider_persistent_cache_and_cover_download(tmp_path: Path) -> None:
    database = Database(tmp_path / "library.db")
    database.initialize()
    cache = OnlineSearchCache(database, ttl_seconds=60)
    query = MetadataQuery(item_title="Portal", text="Portal", category="games", language="zh_CN")
    png = _image_bytes()

    def fetch(method: str, url: str, headers, body) -> tuple[int, bytes]:
        del headers, body
        assert method == "GET"
        if url.endswith("cover.png"):
            return 200, png
        return 404, b""

    first = _CountingProvider(cache_store=cache, http_request=fetch)
    found = first.find_candidates(query)
    assert first.calls == 1 and len(found) == 1
    assert found[0].artists == "A Artist" and found[0].voice_actors == "V Actor"

    # A brand-new provider instance reuses the persisted candidates.
    second = _CountingProvider(cache_store=cache, http_request=fetch)
    cached_found = second.find_candidates(query)
    assert second.calls == 0
    assert cached_found == found

    covers_dir = tmp_path / "covers"
    destination = first.cache_cover(found[0], covers_dir)
    assert destination is not None and destination.is_file()
    with Image.open(destination) as image:
        assert image.format == "JPEG"
        assert image.width <= 640 and image.height <= 640
        assert image.size == (640, 480)
    # Bad bytes are rejected and non-image responses are ignored.
    bad = _CountingProvider(
        cache_store=None,
        http_request=lambda method, url, headers, body: (200, b"not an image"),
    )
    assert bad.cache_cover(found[0], covers_dir) is None
    assert (
        first.cache_cover(MetadataCandidate("fake", "no-cover", 50, "reason"), covers_dir) is None
    )


def test_extended_metadata_fields_and_bangumi_mapping(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "音声" / "Work.mp3")
    context.library.scan()
    item = context.library.list_items("voice")[0]
    candidate = MetadataCandidate(
        "steam",
        "10",
        80,
        "test",
        title="Game",
        creator="Studio",
        artists="OldArtist",
        voice_actors="Voice",
    )
    context.metadata.apply_candidate(item.id, candidate)
    effective = context.metadata.effective(item.id)
    assert effective.fields["artists"] == "OldArtist"
    assert effective.fields["voice_actors"] == "Voice"
    context.metadata.set_manual_fields(item.id, {"artists": "NewArtist"})
    effective = context.metadata.effective(item.id)
    assert effective.fields["artists"] == "NewArtist"
    assert context.library.list_items("all", "NewArtist")[0].id == item.id
    assert context.library.list_items("all", "OldArtist") == []
    with pytest.raises(ValueError):
        MetadataCandidate("steam", "10", 80, "test", cover_url="ftp://invalid")

    class FakeHttp:
        def __init__(self) -> None:
            self.routes = {
                "api.bgm.tv/v0/subjects/42": {
                    "id": 42,
                    "name": "Sousou no Frieren",
                    "name_cn": "葬送的芙莉莲",
                    "date": "2023-09-29",
                    "summary": "A journey.",
                    "images": {"large": "https://lain.bgm.tv/frieren.jpg"},
                    "infobox": [
                        {"key": "动画制作", "value": "MADHOUSE"},
                        {"key": "原画", "value": "Artist A"},
                        {"key": "声优", "value": "Actor B"},
                    ],
                },
                "api.bgm.tv/search/subject/": {
                    "list": [
                        {
                            "id": 42,
                            "name": "Sousou no Frieren",
                            "name_cn": "葬送的芙莉莲",
                        }
                    ]
                },
            }

        def __call__(self, method: str, url: str, headers, body):
            del method, headers, body
            for fragment, payload in self.routes.items():
                if fragment in url:
                    return 200, json.dumps(payload).encode("utf-8")
            return 404, b"{}"

    provider = BangumiProvider(http_request=FakeHttp(), min_interval=0)
    results = provider.find_candidates(
        MetadataQuery(item_title="葬送的芙莉莲", text="葬送的芙莉莲", category="anime")
    )
    assert len(results) == 1
    mapped = results[0]
    assert mapped.creator == "MADHOUSE"
    assert mapped.artists == "Artist A"
    assert mapped.voice_actors == "Actor B"
    assert mapped.cover_url == "https://lain.bgm.tv/frieren.jpg"


def test_metadata_health_records_and_dialog(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "游戏" / "Portal 2" / "Game.exe")
    _write(context.paths.home / "音声" / "Bare.mp3")
    context.library.scan()
    context.bookmarks.create_bookmark("https://example.org/example", "Example")
    items = {item.name: item for item in context.library.list_items()}
    portal = items["Portal 2"]
    context.metadata.set_manual_fields(
        portal.id,
        {
            "title": "Portal 2",
            "creator": "Valve",
            "description": "A puzzle game",
            "release_date": "2011-04-19",
        },
    )
    tag = context.tags.create_tag("Puzzle", "highlights")
    context.tags.set_manual_tags(portal.id, [tag.id])
    records = collect_metadata_health(context.library, context.metadata, context.tags)
    by_name = {record.item.name: record for record in records}
    assert set(by_name) == {"Portal 2", "Bare.mp3"}
    assert by_name["Portal 2"].missing == ("cover", "link")
    assert by_name["Bare.mp3"].missing == HEALTH_ISSUES
    assert by_name["Portal 2"].healthy is False

    dialog = MetadataHealthDialog(context)
    try:
        assert "共 2 个媒体条目" in dialog._summary_label.text()
        assert dialog._list.count() == 2
        dialog._filter_combo.setCurrentIndex(dialog._filter_combo.findData("cover"))
        qapp.processEvents()
        assert dialog._list.count() == 2
        dialog._filter_combo.setCurrentIndex(dialog._filter_combo.findData("creator"))
        qapp.processEvents()
        assert dialog._list.count() == 1
        dialog._list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog._open_button.isEnabled() is True
        assert dialog._current_record().item.name == "Bare.mp3"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
@pytest.mark.parametrize(("width", "height"), ((720, 640), (820, 700)), ids=("720x640", "820x700"))
def test_metadata_health_dialog_wraps_long_rows(
    qapp, tmp_path: Path, language: str, width: int, height: int
) -> None:
    """RV-23: long health rows wrap fully instead of hard-clipping in the list."""
    context = bootstrap(tmp_path / "home", console_log=False)
    context.translator.set_language(language)
    long_title = "超长语音作品标题用于验证完整度列表不会硬裁缺失项与路径信息"
    path = context.paths.home / "音声" / long_title / (long_title + ".mp3")
    _write(path, 16)
    context.library.scan()
    item = context.library.list_items("voice")[0]
    context.metadata.set_manual_fields(item.id, {"title": long_title + " English Title"})
    dialog = MetadataHealthDialog(context)
    try:
        dialog.resize(width, height)
        dialog.show()
        qapp.processEvents()
        qapp.processEvents()
        view = dialog._list
        entry = view.item(0)
        assert entry is not None
        text = entry.text()
        assert view.wordWrap() is True
        assert view.textElideMode() == Qt.TextElideMode.ElideNone
        assert view.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert view.horizontalScrollBar().isVisible() is False
        rect = view.visualItemRect(entry)
        metrics = view.fontMetrics()
        wrap_width = max(120, view.viewport().width() - 32)
        bounds = metrics.boundingRect(
            QRect(0, 0, wrap_width, 10000),
            int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere),
            text,
        )
        assert bounds.height() > metrics.lineSpacing()
        assert rect.height() >= bounds.height() + 8
        assert rect.width() <= view.viewport().width()
        assert entry.toolTip() == f"{text}\n{item.full_path}"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_batch_metadata_dialog_queries_and_requires_manual_bind(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    home = context.paths.home
    _write(home / "游戏" / "Alpha.exe")
    _write(home / "游戏" / "Fail Item.exe")
    context.library.scan()
    items = context.library.list_items("games")
    assert [item.effective_title for item in items] == ["Alpha", "Fail Item"]

    calls: list[tuple[str, tuple[str, ...]]] = []

    def fake_search_partial(query: MetadataQuery, *, provider_ids=None):
        calls.append((query.text, tuple(provider_ids or ())))
        if "Fail" in query.text:
            return [], {"steam": "connection refused"}
        return [
            MetadataCandidate("steam", "10", 90, "name_match", title="Portal 2", creator="Valve")
        ], {}

    monkeypatch.setattr(context.metadata_matcher, "search_partial", fake_search_partial)
    dialog = MetadataBatchDialog(context, items)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._bind_button.isEnabled() is False
        assert dialog._candidate_list.count() == 0
        dialog._start_batch()
        deadline = time.monotonic() + 5.0
        while dialog._running and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert dialog._running is False
        assert len(calls) == 2
        assert all(ids == ("steam", "bangumi", "vndb") for _text, ids in calls)
        assert dialog._statuses[0] == "done"
        assert len(dialog._results[0]) == 1
        assert dialog._statuses[1] == "error"
        assert "connection refused" in dialog._errors[1]
        # Nothing is bound automatically.
        assert context.metadata.effective(items[0].id).fields.get("title") is None
        assert context.metadata.effective(items[1].id).fields.get("title") is None

        dialog._item_list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        assert dialog._bind_button.isEnabled() is True
        assert "Valve" in dialog._candidate_list.item(0).text()
        dialog._bind_selected_candidate()
        qapp.processEvents()
        assert context.metadata.effective(items[0].id).fields["title"] == "Portal 2"
        assert context.metadata.effective(items[0].id).link is not None
        assert dialog._statuses[0] == "bound"
        assert dialog._bind_button.isEnabled() is False
        # The failed item still has no metadata after the other one was bound.
        assert context.metadata.effective(items[1].id).link is None
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
def test_batch_metadata_dialog_hides_progress_until_started(
    qapp, tmp_path: Path, monkeypatch, language: str
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    context.translator.set_language(language)
    _write(context.paths.home / "游戏" / "Alpha.exe")
    context.library.scan()
    items = context.library.list_items("games")
    started = threading.Event()
    gate = threading.Event()

    def fake_search_partial(query: MetadataQuery, *, provider_ids=None):
        started.set()
        gate.wait(5)
        return [MetadataCandidate("steam", "10", 90, "name_match", title="Portal 2")], {}

    monkeypatch.setattr(context.metadata_matcher, "search_partial", fake_search_partial)
    dialog = MetadataBatchDialog(context, items)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._progress.isHidden() is True
        assert dialog._progress.isVisible() is False

        dialog._start_button.click()
        assert started.wait(2) is True
        qapp.processEvents()
        assert dialog._progress.isHidden() is False
        assert dialog._progress.isVisible() is True
        assert dialog._progress.maximum() == 1
        assert dialog._progress.value() == 0

        gate.set()
        deadline = time.monotonic() + 5.0
        while dialog._running and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert dialog._running is False
        assert dialog._progress.isVisible() is True
        assert dialog._progress.maximum() == 1
        assert dialog._progress.value() == 1
    finally:
        gate.set()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_batch_metadata_dialog_blocks_bind_and_requery_while_running(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    _write(context.paths.home / "游戏" / "Alpha.exe")
    context.library.scan()
    item = context.library.list_items("games")[0]
    dialog = MetadataBatchDialog(context, [item])
    try:
        candidate = MetadataCandidate("steam", "10", 90, "name_match", title="Portal 2")
        dialog._results[0] = [candidate]
        dialog._statuses[0] = "done"
        dialog._show_item_results(0)
        assert dialog._bind_button.isEnabled() is True

        dialog._running = True
        dialog._update_bind_button()
        assert dialog._bind_button.isEnabled() is False
        dialog._bind_selected_candidate()
        assert context.metadata.effective(item.id).fields.get("title") is None
        dialog._bound.add(0)
        dialog._requery_current()
        assert 0 in dialog._bound

        dialog._running = False
        dialog._bound.discard(0)
        dialog._update_bind_button()
        assert dialog._bind_button.isEnabled() is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
