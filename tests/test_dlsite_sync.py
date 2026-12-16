from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image

from media_library.app import bootstrap
from media_library.metadata import (
    DlsiteFetchError,
    DlsiteMetadataSync,
    DlsiteRateLimited,
    DlsiteWork,
    MetadataCandidate,
)


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _cover_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (560, 420), (40, 90, 140)).save(buffer, "JPEG")
    return buffer.getvalue()


def _work(product_id: str, **overrides) -> DlsiteWork:
    values = {
        "product_id": product_id,
        "title": f"取得标题 {product_id}",
        "creator": f"社团 {product_id}",
        "release_date": "2024-01-02",
        "description": f"简介 {product_id}",
        "genres": ("ASMR", "癒し"),
        "cover_url": f"https://img.dlsite.jp/{product_id}.jpg",
        "source_url": f"https://www.dlsite.com/maniax/work/=/product_id/{product_id}.html",
        "work_type": "Voice / ASMR",
        "site_id": "maniax",
    }
    values.update(overrides)
    return DlsiteWork(**values)


class FakeClient:
    def __init__(
        self,
        works: dict[str, DlsiteWork] | None = None,
        *,
        failing: dict[str, Exception] | None = None,
        cover_bytes: bytes | None = None,
        cover_error: Exception | None = None,
    ) -> None:
        self.works = works or {}
        self.failing = failing or {}
        self.cover_bytes = cover_bytes if cover_bytes is not None else _cover_bytes()
        self.cover_error = cover_error
        self.calls: list[str] = []
        self.cover_calls: list[str] = []

    def fetch_work(self, product_id: str, *, cancel_event=None) -> DlsiteWork:
        del cancel_event
        self.calls.append(product_id)
        if product_id in self.failing:
            raise self.failing[product_id]
        return self.works.get(product_id) or _work(product_id)

    def download_cover(self, url: str, *, cancel_event=None) -> bytes:
        del cancel_event
        self.cover_calls.append(url)
        if self.cover_error is not None:
            raise self.cover_error
        return self.cover_bytes


def _make_library(home: Path):
    context = bootstrap(home, console_log=False)
    root = context.paths.home
    _write(root / "音声" / "RJ01234567 作品.mp3")
    _write(root / "番剧" / "RJ02345678 番剧.mp4")
    _write(root / "游戏" / "RJ03456789 游戏" / "Game.exe", b"MZ")
    _write(root / "视频" / "RJ04567890 视频.mp4")
    _write(root / "音声" / "无编号.mp3")
    _write(root / "音声" / "两个 RJ01111111 RJ02222222.mp3")
    report = context.library.scan()
    items = {item.name: item for item in context.library.list_items()}
    return context, report, items


def _sync_for(context, client: FakeClient) -> DlsiteMetadataSync:
    return DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )


def test_new_scan_ids_and_eligibility_only_games_anime_voice_with_one_rj(tmp_path: Path) -> None:
    context, report, items = _make_library(tmp_path / "home")
    assert len(report.new_item_ids) == len(items) == 6
    again = context.library.scan()
    assert again.new_item_ids == ()

    sync = _sync_for(context, FakeClient())
    targets = sync.eligible_targets(report.new_item_ids)
    assert {(target.rj_code, target.category) for target in targets} == {
        ("RJ01234567", "voice"),
        ("RJ02345678", "anime"),
        ("RJ03456789", "games"),
    }
    assert len(targets) == 3
    assert sync.eligible_targets(again.new_item_ids) == []
    assert sync.eligible_targets([]) == []


def test_sync_applies_fields_metadata_tags_and_cover_without_touching_manual(
    tmp_path: Path,
) -> None:
    context, report, items = _make_library(tmp_path / "home")
    voice = items["RJ01234567 作品.mp3"]
    manual_tag = context.tags.create_tag("ASMR", "highlights")
    old_metadata_tag = context.tags.create_tag("旧元数据", "situations")
    context.tags.set_manual_tags(voice.id, [manual_tag.id])
    context.tags.set_metadata_tags(voice.id, [old_metadata_tag.id])
    context.metadata.set_manual_fields(
        voice.id,
        {"title": "手动标题", "creator": "手动社团"},
    )
    client = FakeClient(
        works={
            "RJ01234567": _work(
                "RJ01234567",
                title="取得标题",
                creator="取得社团",
                release_date="2024-01-02",
                description="取得的简介",
                genres=("ASMR", "癒し", "ASMR", "新タグ"),
                cover_url="https://img.dlsite.jp/RJ01234567.jpg",
            )
        }
    )
    sync = _sync_for(context, client)
    targets = sync.eligible_targets(report.new_item_ids)
    updated: list[int] = []
    progress: list[tuple[int, int]] = []
    result = sync.sync(
        targets,
        on_updated=updated.append,
        on_progress=lambda done, total: progress.append((done, total)),
    )

    assert result.stop_reason is None
    assert result.failed == ()
    assert set(result.updated) == {target.item_id for target in targets}
    assert set(updated) == set(result.updated)
    assert progress[-1] == (3, 3)
    assert sorted(client.calls) == ["RJ01234567", "RJ02345678", "RJ03456789"]
    assert sorted(client.cover_calls) == [
        "https://img.dlsite.jp/RJ01234567.jpg",
        "https://img.dlsite.jp/RJ02345678.jpg",
        "https://img.dlsite.jp/RJ03456789.jpg",
    ]

    effective = context.metadata.effective(voice.id)
    assert effective.link is not None
    assert effective.link.provider_id == "dlsite"
    assert effective.link.provider_item_id == "RJ01234567"
    assert effective.link.confidence == 100
    assert effective.link.reason == "dlsite_product_api"
    assert effective.fields == {
        "title": "手动标题",
        "creator": "手动社团",
        "release_date": "2024-01-02",
        "description": "取得的简介",
    }
    assert effective.origins["title"] == "manual"
    assert effective.origins["creator"] == "manual"
    assert effective.origins["release_date"] == "provider"
    assert effective.origins["description"] == "provider"

    tag_list = context.tags.tags_for_item(voice.id)
    by_name = {tag.name: tag for tag in tag_list}
    assert by_name["ASMR"].origins == ("manual", "metadata")
    assert by_name["ASMR"].kind == "highlights"
    assert by_name["癒し"].kind == "dlsite_genres"
    assert by_name["癒し"].origins == ("metadata",)
    assert by_name["新タグ"].kind == "dlsite_genres"
    assert "旧元数据" not in by_name
    assert [tag.name for tag in context.tags.list_tags()].count("ASMR") == 1

    cover = context.paths.covers_dir / "dlsite_RJ01234567.jpg"
    assert cover.is_file()
    with Image.open(cover) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 640

    voice_items = {item.id: item for item in context.library.list_items("voice")}
    refreshed_voice = voice_items[voice.id]
    assert refreshed_voice.cover_path == str(cover)
    assert refreshed_voice.effective_title == "手动标题"

    anime = items["RJ02345678 番剧.mp4"]
    anime_item = next(item for item in context.library.list_items("anime") if item.id == anime.id)
    assert anime_item.effective_title == "取得标题 RJ02345678"
    assert anime_item.cover_path == str(context.paths.covers_dir / "dlsite_RJ02345678.jpg")

    # A later scan returns no new ids, so these enriched rows are never fetched again.
    assert context.library.scan().new_item_ids == ()


def test_manual_action_targets_and_force_refetch(tmp_path: Path) -> None:
    context, report, items = _make_library(tmp_path / "home")
    client = FakeClient()
    sync = _sync_for(context, client)
    expected = {"RJ01234567", "RJ02345678", "RJ03456789"}
    assert {target.rj_code for target in sync.full_targets()} == expected
    assert {target.rj_code for target in sync.new_media_targets()} == expected

    voice = items["RJ01234567 作品.mp3"]
    video = items["RJ04567890 视频.mp4"]
    no_rj = items["无编号.mp3"]
    assert sync.target_for_item(voice.id).rj_code == "RJ01234567"
    assert sync.target_for_item(video.id) is None
    assert sync.target_for_item(no_rj.id) is None
    assert sync.target_for_item(999999) is None

    # An identifier-only bind has no provider fields, so manual "fetch new" still offers it.
    context.metadata.apply_candidate(
        voice.id,
        MetadataCandidate(
            "dlsite",
            "RJ01234567",
            95,
            "rj_in_title",
            source_url="https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html",
        ),
    )
    assert sync.target_for_item(voice.id).rj_code == "RJ01234567"
    assert "RJ01234567" in {target.rj_code for target in sync.new_media_targets()}
    assert "RJ01234567" in {target.rj_code for target in sync.full_targets()}

    target = sync.target_for_item(voice.id)
    started: list[str] = []
    first = sync.sync([target], force=True, on_started=lambda item: started.append(item.rj_code))
    assert first.updated == (voice.id,)
    assert started == ["RJ01234567"]
    assert "RJ01234567" not in {item.rj_code for item in sync.new_media_targets()}
    assert "RJ01234567" in {item.rj_code for item in sync.full_targets()}

    # Full fetch / refetch work on an already linked item only when force=True.
    second = sync.sync([target], force=True)
    assert second.updated == (voice.id,)
    assert client.calls == ["RJ01234567", "RJ01234567"]
    third = sync.sync([target])
    assert third.updated == ()
    assert third.skipped == (voice.id,)
    assert len(client.calls) == 2


def test_sync_stops_the_queue_when_dlsite_rate_limits(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    targets = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)
    assert len(targets) == 3
    client = FakeClient(
        failing={targets[1].rj_code: DlsiteRateLimited("too many requests", code="rate_limited")}
    )
    sync = _sync_for(context, client)
    result = sync.sync(targets)

    assert result.updated == (targets[0].item_id,)
    assert [failure.item_id for failure in result.failed] == [targets[1].item_id]
    assert result.failed[0].code == "rate_limited"
    assert result.skipped == (targets[2].item_id,)
    assert result.stop_reason == "rate_limited"
    assert client.calls == [targets[0].rj_code, targets[1].rj_code]
    assert context.metadata.effective(targets[0].item_id).link is not None
    assert context.metadata.effective(targets[1].item_id).link is None
    assert context.metadata.effective(targets[2].item_id).link is None


def test_sync_rejects_an_answer_for_a_different_product_id(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    client = FakeClient(works={target.rj_code: _work("RJ09999999")})
    sync = _sync_for(context, client)
    result = sync.sync([target])
    assert result.updated == ()
    assert result.failed[0].code == "fetch_error"
    assert "did not match" in result.failed[0].message or "requested" in result.failed[0].message
    assert context.metadata.effective(target.item_id).link is None


def test_cover_failure_does_not_discard_fetched_metadata(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    client = FakeClient(cover_error=DlsiteFetchError("cover blocked"))
    sync = _sync_for(context, client)
    result = sync.sync([target])
    assert result.updated == (target.item_id,)
    assert result.failed == ()
    effective = context.metadata.effective(target.item_id)
    assert effective.link is not None and effective.fields


def test_cover_rate_limit_stops_the_queue_and_records_failure(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    targets = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)
    assert len(targets) == 3
    client = FakeClient(cover_error=DlsiteRateLimited("cover blocked", code="blocked"))
    sync = _sync_for(context, client)

    result = sync.sync(targets)

    assert result.updated == ()
    assert [failure.item_id for failure in result.failed] == [targets[0].item_id]
    assert result.failed[0].code == "blocked"
    assert result.stop_reason == "blocked"
    assert result.skipped == (targets[1].item_id, targets[2].item_id)
    assert client.calls == [targets[0].rj_code]
    assert sync.cache.active_cooldown() == (True, "blocked")


def test_identify_only_rebind_preserves_online_provider_fields(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    work = _work(target.rj_code, title="取得标题", creator="取得社团")
    context.metadata.apply_candidate(target.item_id, work.to_candidate())

    identify_only = MetadataCandidate(
        "dlsite",
        target.rj_code,
        95,
        "rj_in_title",
        source_url=work.source_url,
    )
    context.metadata.apply_candidate(target.item_id, identify_only)
    effective = context.metadata.effective(target.item_id)
    assert effective.fields["title"] == "取得标题"
    assert effective.fields["creator"] == "取得社团"
    assert effective.link is not None and effective.link.confidence == 95

    other = MetadataCandidate(
        "dlsite",
        "RJ09999999",
        95,
        "rj_in_title",
        source_url="https://www.dlsite.com/maniax/work/=/product_id/RJ09999999.html",
    )
    context.metadata.apply_candidate(target.item_id, other)
    assert context.metadata.effective(target.item_id).fields == {}


def test_cache_round_trip_error_record_and_clear(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    cache = _sync_for(context, FakeClient()).cache
    work = _work(target.rj_code, title="缓存标题", creator="缓存社团")

    cache.put_success(work)
    entry = cache.get(target.rj_code)
    assert entry is not None and entry.work is not None
    assert entry.work.title == "缓存标题"
    assert entry.work.creator == "缓存社团"
    assert entry.work.genres == ("ASMR", "癒し")

    cache.put_error(target.rj_code, "fetch_error", "offline")
    entry = cache.get(target.rj_code)
    assert entry is not None and entry.work is not None
    assert entry.last_error == "offline" and entry.error_code == "fetch_error"
    stats = cache.stats()
    assert stats.total == 1 and stats.cached == 1 and stats.failed == 1

    assert cache.clear() == 1
    assert cache.stats().total == 0


def test_prefer_cache_uses_fresh_cache_without_metadata_request(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    cache = _sync_for(context, FakeClient()).cache
    cache.put_success(_work(target.rj_code, title="缓存标题", creator="缓存社团"))
    client = FakeClient()
    sync = _sync_for(context, client)

    result = sync.sync([target], prefer_cache=True)

    assert result.updated == (target.item_id,)
    assert result.failed == ()
    assert client.calls == []
    effective = context.metadata.effective(target.item_id)
    assert effective.fields["title"] == "缓存标题"
    assert effective.fields["creator"] == "缓存社团"


def test_prefer_cache_falls_back_to_stale_cache_after_network_failure(tmp_path: Path) -> None:
    context, report, _items = _make_library(tmp_path / "home")
    target = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)[0]
    cache = _sync_for(context, FakeClient()).cache
    cache.put_success(_work(target.rj_code, title="旧缓存标题", creator="旧缓存社团"))
    connection = context.database.connect()
    try:
        with connection:
            connection.execute(
                "UPDATE metadata_cache SET fetched_at = ?", ("2000-01-01T00:00:00+00:00",)
            )
    finally:
        connection.close()
    client = FakeClient(failing={target.rj_code: DlsiteFetchError("network down")})
    sync = _sync_for(context, client)

    result = sync.sync([target], prefer_cache=True)

    assert result.updated == (target.item_id,)
    assert result.failed == ()
    assert client.calls == [target.rj_code]
    effective = context.metadata.effective(target.item_id)
    assert effective.fields["title"] == "旧缓存标题"
    entry = cache.get(target.rj_code)
    assert entry is not None and entry.last_error is not None
    assert entry.work is not None and entry.work.title == "旧缓存标题"


def test_rate_limit_cooldown_is_persisted_and_blocks_follow_up_requests(
    tmp_path: Path, monkeypatch
) -> None:
    import media_library.metadata.cache as cache_module

    now = [datetime(2026, 12, 15, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(cache_module, "_utc_now", lambda: now[0])
    context, report, _items = _make_library(tmp_path / "home")
    targets = _sync_for(context, FakeClient()).eligible_targets(report.new_item_ids)
    failing_client = FakeClient(
        failing={targets[0].rj_code: DlsiteRateLimited("too many requests", code="rate_limited")}
    )
    sync = _sync_for(context, failing_client)

    first = sync.sync(targets)
    assert first.stop_reason == "rate_limited"
    assert first.failed[0].code == "rate_limited"
    assert sync.cache.active_cooldown() == (True, "rate_limited")
    calls_before = list(failing_client.calls)

    blocked = sync.sync(targets)
    assert blocked.updated == ()
    assert blocked.failed == ()
    assert blocked.skipped == tuple(target.item_id for target in targets)
    assert blocked.stop_reason == "rate_limited"
    assert failing_client.calls == calls_before

    now[0] += timedelta(seconds=61)
    healthy = FakeClient()
    sync_after = _sync_for(context, healthy)
    recovered = sync_after.sync(targets)
    assert recovered.stop_reason is None
    assert len(recovered.updated) == len(targets)
    assert len(healthy.calls) == len(targets)
    # The previous cooldown is no longer active after 61 seconds.
    assert sync.cache.active_cooldown() == (False, "")
