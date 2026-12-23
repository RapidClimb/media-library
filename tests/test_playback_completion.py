"""Playback completion state, resumable listing, and player finish rules (schema v15)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.filters import LibraryFilterState
from media_library.library import LibraryError
from media_library.media_files import discover_media_files
from media_library.playback.completion import (
    COMPLETION_RATIO,
    PlaybackCompletion,
    is_completed_position,
)
from media_library.playback.positions import PlaybackPositions


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _home_with_videos(
    tmp_path: Path, names: tuple[str, ...] = ("Pack A", "Pack B")
) -> tuple[object, dict[str, object]]:
    home = tmp_path / "home"
    for name in names:
        _write(home / "视频" / name / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False)
    context.library.scan(["videos"])
    items = {item.name: item for item in context.library.list_items("videos")}
    return context, items


def _set_position_time(context, item_id: int, stamp: str) -> None:
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE playback_positions SET updated_at = ? WHERE item_id = ?", (stamp, item_id)
        )
        connection.commit()


# --------------------------------------------------------------------- schema and service


def test_schema_15_exposes_completion_store_and_table(tmp_path: Path) -> None:
    context, _items = _home_with_videos(tmp_path)
    assert context.schema_version == 25
    assert isinstance(context.playback_completion, PlaybackCompletion)
    with closing(context.database.connect()) as connection:
        columns = [
            row["name"] for row in connection.execute("PRAGMA table_info(playback_completion)")
        ]
        version = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 15"
        ).fetchone()
    assert columns == ["item_id", "completed_at", "updated_at"]
    assert version["name"] == "playback_completion"


@pytest.mark.parametrize(
    ("position", "duration", "expected"),
    [
        (94.99, 100.0, False),
        (95.0, 100.0, True),
        (190.0, 200.0, True),
        (189.99, 200.0, False),
        (0.0, 100.0, False),
        (-5.0, 100.0, False),
        (5.0, 0.0, False),
        (float("nan"), 100.0, False),
        (5.0, float("inf"), False),
        (float("inf"), 100.0, False),
    ],
)
def test_is_completed_position_uses_95_percent_threshold(
    position: float, duration: float, expected: bool
) -> None:
    assert COMPLETION_RATIO == 0.95
    assert is_completed_position(position, duration) is expected


def test_completion_service_marks_queries_and_clears(tmp_path: Path) -> None:
    context, items = _home_with_videos(tmp_path)
    completion = PlaybackCompletion(context.database)
    first = items["Pack A"].id
    second = items["Pack B"].id

    assert completion.is_completed(first) is False
    assert completion.get(first) is None
    record = completion.mark_completed(first)
    assert record.item_id == first
    assert record.completed_at and record.updated_at
    assert completion.is_completed(first) is True
    again = completion.mark_completed(first)
    assert again.completed_at == record.completed_at
    assert completion.mark_completed(second).item_id == second

    assert completion.completed_item_ids() == {first, second}
    assert completion.completed_item_ids([first, 999_999]) == {first}
    assert completion.completed_item_ids([]) == set()
    assert completion.count() == 2

    assert completion.clear_completed(first) is True
    assert completion.is_completed(first) is False
    assert completion.clear_completed(first) is False
    assert completion.completed_item_ids() == {second}
    with pytest.raises(sqlite3.IntegrityError):
        completion.mark_completed(999_999)


# --------------------------------------------------------------------- resumable listing


def test_resumable_listing_filters_and_orders_by_updated_at(tmp_path: Path, resolver_class) -> None:
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    drive.mkdir()
    resolver = resolver_class({"HOME": home, "VOL1": drive})
    _write(home / "视频" / "Pack A" / "ep 1.mp4", b"video")
    _write(home / "视频" / "Pack B" / "ep 1.mp4", b"video")
    _write(home / "视频" / "Pack E" / "ep 1.mp4", b"video")
    _write(drive / "videos" / "Offline Pack" / "ep 1.mp4", b"video")
    context = bootstrap(home, console_log=False, volume_resolver=resolver)
    drive_root = context.library.add_root("videos", drive / "videos")
    context.library.scan(["videos"])
    items = {item.name: item for item in context.library.list_items("videos")}
    assert len(items) == 4
    assert drive_root.online is True

    positions = context.playback_positions
    positions.save(items["Pack A"].id, "ep 1.mp4", 50.0, 200.0)
    positions.save(items["Pack B"].id, "ep 1.mp4", 25.0, 200.0)
    positions.save(items["Pack E"].id, "ep 1.mp4", 1.0, 200.0)  # too short to resume
    positions.save(items["Offline Pack"].id, "ep 1.mp4", 60.0, 200.0)
    _set_position_time(context, items["Pack A"].id, "2026-12-17T10:00:00+00:00")
    _set_position_time(context, items["Pack B"].id, "2026-12-17T11:00:00+00:00")
    _set_position_time(context, items["Offline Pack"].id, "2026-12-17T12:00:00+00:00")
    with closing(context.database.connect()) as connection:
        connection.execute(
            """
            INSERT INTO item_metadata_fields (item_id, field, origin, value, updated_at)
            VALUES (?, 'title', 'manual', 'Pack B (custom)', 'now')
            """,
            (items["Pack B"].id,),
        )
        connection.commit()

    entries = positions.resumable()
    assert [entry.item_id for entry in entries] == [
        items["Offline Pack"].id,
        items["Pack B"].id,
        items["Pack A"].id,
    ]
    custom = entries[1]
    assert custom.title == "Pack B (custom)"
    assert (custom.position_seconds, custom.duration_seconds) == (25.0, 200.0)
    assert custom.percent == pytest.approx(12.5)
    assert custom.updated_at == "2026-12-17T11:00:00+00:00"
    assert custom.category == "videos"
    assert custom.media_relative_path == "ep 1.mp4"
    assert all(entry.item_id != items["Pack E"].id for entry in entries)
    assert positions.resumable()[-1].percent == pytest.approx(25.0)

    # Offline roots are skipped when the caller supplies their online state.
    resolver.remove("VOL1")
    roots_after = {root.id: root.online for root in context.library.list_roots()}
    assert roots_after[drive_root.id] is False
    assert [entry.item_id for entry in positions.resumable(roots=roots_after)] == [
        items["Pack B"].id,
        items["Pack A"].id,
    ]
    assert items["Offline Pack"].id in [entry.item_id for entry in positions.resumable()]

    # Missing items never appear, even without a root map.
    with closing(context.database.connect()) as connection:
        connection.execute(
            "UPDATE library_items SET is_missing = 1 WHERE id = ?", (items["Pack B"].id,)
        )
        connection.commit()
    assert [entry.item_id for entry in positions.resumable()] == [
        items["Offline Pack"].id,
        items["Pack A"].id,
    ]
    assert [entry.item_id for entry in positions.resumable(roots=roots_after)] == [
        items["Pack A"].id
    ]

    # Finished items are excluded by default and can be requested explicitly.
    context.playback_completion.mark_completed(items["Pack A"].id)
    assert [entry.item_id for entry in positions.resumable()] == [items["Offline Pack"].id]
    assert [
        entry.item_id for entry in positions.resumable(include_completed=True, roots=roots_after)
    ] == [items["Pack A"].id]


def test_resumable_listing_is_empty_without_positions(tmp_path: Path) -> None:
    context, _items = _home_with_videos(tmp_path)
    positions = PlaybackPositions(context.database)
    assert positions.resumable() == []
    assert positions.resumable(roots={}) == []


def test_library_list_items_filters_by_completion_and_combines_with_other_filters(
    tmp_path: Path,
) -> None:
    context, items = _home_with_videos(tmp_path, names=("Pack A", "Pack B", "Pack C"))
    completion = context.playback_completion
    completion.mark_completed(items["Pack A"].id)
    completion.mark_completed(items["Pack C"].id)

    def names(**kwargs) -> list[str]:
        return [item.name for item in context.library.list_items("videos", **kwargs)]

    assert names(completion="all") == ["Pack A", "Pack B", "Pack C"]
    assert names() == ["Pack A", "Pack B", "Pack C"]
    assert names(completion="finished") == ["Pack A", "Pack C"]
    assert names(completion="unfinished") == ["Pack B"]
    assert names(query="Pack B", completion="finished") == []
    assert names(query="Pack B", completion="unfinished") == ["Pack B"]
    assert [item.name for item in context.library.list_items(completion="finished")] == [
        "Pack A",
        "Pack C",
    ]
    with pytest.raises(LibraryError):
        context.library.list_items("videos", completion="bogus")

    # Completion is part of the persisted filter state and is validated on load.
    state = LibraryFilterState(completion="finished")
    assert state.active is True and state.advanced_active is True
    assert LibraryFilterState.from_dict(state.to_dict()) == state
    assert LibraryFilterState.from_dict({"completion": "bogus"}).completion == "all"
    assert LibraryFilterState.from_dict({}).completion == "all"
    assert LibraryFilterState().active is False


# --------------------------------------------------------------------- player dialog rules


class FakeEngine:
    """Minimal MpvEngine stand-in for the position/completion save rules."""

    instances: list[FakeEngine] = []

    def __init__(self, window_id=None, *, extra_options=None) -> None:
        self.window_id = window_id
        self.extra_options = dict(extra_options or {})
        self.media_path: Path | None = None
        self.duration: float | None = None
        self.position = 0.0
        self.paused = False
        self.ended = False
        self.volume = int(self.extra_options.get("volume", 80))
        self.muted = False
        self.tracks: list[dict[str, object]] = []
        self.loaded_paths: list[Path] = []
        self.seek_calls: list[float] = []
        self.closed = False
        FakeEngine.instances.append(self)
        self.sub_delay = 0.0
        self.subtitle_font_size = 44.0
        self.subtitle_outline = 2.0
        self.replaygain = "off"
        self.chapters: list[object] = []
        self.chapter_index: int | None = None
        self.chapter_calls: list[int] = []
        self.screenshot_calls: list[Path] = []
        self._screenshot_counter = 0

    @property
    def time_pos(self) -> float | None:
        return None if self.ended else self.position

    def load(self, media_path, timeout: float = 10.0) -> None:
        del timeout
        self.media_path = Path(media_path)
        self.loaded_paths.append(self.media_path)
        self.duration = 200.0
        self.position = 0.0
        self.paused = False
        self.ended = False

    def seek(self, seconds: float) -> None:
        self.seek_calls.append(float(seconds))
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, float(seconds)))

    def seek_relative(self, delta_seconds: float) -> None:
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, self.position + delta_seconds))

    def toggle_pause(self) -> None:
        self.paused = not self.paused

    def selected_tracks(self, kind: str) -> list[dict[str, object]]:
        del kind
        return []

    def set_track(self, kind: str, track_id: int | None) -> None:
        del kind, track_id

    def set_volume(self, volume: int) -> int:
        self.volume = max(0, min(100, int(volume)))
        return self.volume

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def set_speed(self, speed: float) -> float:
        return float(speed)

    def set_ab_loop(self, start_seconds: float, end_seconds: float) -> None:
        del start_seconds, end_seconds

    def clear_ab_loop(self) -> None:
        pass

    def set_sub_delay(self, seconds: float) -> float:
        value = max(-60.0, min(60.0, float(seconds)))
        self.sub_delay = value
        return value

    def set_subtitle_font_size(self, size: float) -> float:
        value = max(16.0, min(120.0, float(size)))
        self.subtitle_font_size = value
        return value

    def set_subtitle_outline(self, size: float) -> float:
        value = max(0.0, min(12.0, float(size)))
        self.subtitle_outline = value
        return value

    def set_replaygain(self, mode: str) -> str:
        if mode not in ("off", "track", "album"):
            raise ValueError(f"Unsupported ReplayGain mode: {mode!r}")
        self.replaygain = mode
        return mode

    def set_chapter(self, index: int) -> None:
        self.chapter_calls.append(index)
        if not 0 <= index < len(self.chapters):
            raise ValueError(f"Chapter index out of range: {index!r}")
        self.chapter_index = index

    def save_screenshot(self, directory) -> Path:
        target_dir = Path(directory)
        target_dir.mkdir(parents=True, exist_ok=True)
        self._screenshot_counter += 1
        target = target_dir / f"shot_{self._screenshot_counter}.png"
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.screenshot_calls.append(target)
        return target

    def stop(self) -> None:
        self.media_path = None
        self.ended = False

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_mpv(monkeypatch):
    import media_library.ui.player_dialog as player_module

    FakeEngine.instances.clear()
    monkeypatch.setattr(player_module, "MpvEngine", FakeEngine)
    return FakeEngine


def _player_case(tmp_path: Path):
    context, items = _home_with_videos(tmp_path, names=("Pack A",))
    item = items["Pack A"]
    return context, item, discover_media_files(item)


def test_player_marks_completion_at_95_percent_and_keeps_resume_below_it(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    positions = context.playback_positions
    completion = context.playback_completion
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.duration = 200.0

        fake.position = 100.0
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 100.0
        assert completion.is_completed(item.id) is False

        fake.position = 189.5  # 94.75%, still unfinished
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 189.5
        assert completion.is_completed(item.id) is False

        fake.position = 190.0  # exactly 95%
        dialog._save_position()
        assert positions.get(item.id) is None
        assert completion.is_completed(item.id) is True

        # Replaying clears only the resume point; completion stays sticky until
        # it is explicitly cleared. A later save below 95% adds a new position
        # but does not turn the item unfinished again.
        fake.position = 10.0
        dialog._play_track(0, allow_resume=False)
        assert positions.get(item.id) is None
        assert completion.is_completed(item.id) is True
        fake.position = 10.0
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 10.0
        assert completion.is_completed(item.id) is True

        assert completion.clear_completed(item.id) is True
        assert completion.is_completed(item.id) is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_player_marks_completion_when_engine_reports_ended(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.position = 20.0
        context.playback_positions.save(item.id, files[0].relative_path, 20.0, 200.0)
        fake.ended = True
        dialog._save_position()
        assert context.playback_positions.get(item.id) is None
        assert context.playback_completion.is_completed(item.id) is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_player_uses_one_95_percent_threshold_for_every_duration(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.duration = 10.0
        # 80% is no longer treated as finished just because it is inside 3s of the end.
        fake.position = 8.0
        dialog._save_position()
        saved = context.playback_positions.get(item.id)
        assert saved is not None and saved.position_seconds == 8.0
        assert context.playback_completion.is_completed(item.id) is False

        fake.position = 9.5
        dialog._save_position()
        assert context.playback_positions.get(item.id) is None
        assert context.playback_completion.is_completed(item.id) is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_player_short_media_keeps_resume_point_until_95_percent_or_ended(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    positions = context.playback_positions
    completion = context.playback_completion
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.duration = 2.5

        # 0.5s into a 2.5s clip is nowhere near finished: keep the position.
        fake.position = 0.5
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 0.5
        assert saved.duration_seconds == 2.5
        assert completion.is_completed(item.id) is False

        fake.position = 0.0
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 0.0
        assert completion.is_completed(item.id) is False

        # 92% of 2.5s is still unfinished under the unified threshold.
        fake.position = 2.3
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 2.3
        assert completion.is_completed(item.id) is False

        # Only >= 95% counts as finished for short media.
        fake.position = 2.4
        dialog._save_position()
        assert positions.get(item.id) is None
        assert completion.is_completed(item.id) is True

        # Exactly 3s follows the same 95% rule.
        fake.position = 0.0  # replaying must not re-save the finished old track
        dialog._play_track(0, allow_resume=False)
        completion.clear_completed(item.id)
        fake.duration = 3.0
        fake.position = 0.1
        dialog._save_position()
        saved = positions.get(item.id)
        assert saved is not None and saved.position_seconds == 0.1
        assert completion.is_completed(item.id) is False

        # The engine's ended flag finishes short media regardless of percentage.
        completion.clear_completed(item.id)
        dialog._play_track(0, allow_resume=False)
        fake.duration = 2.5
        fake.position = 0.2
        positions.save(item.id, files[0].relative_path, 0.2, 2.5)
        fake.ended = True
        dialog._save_position()
        assert positions.get(item.id) is None
        assert completion.is_completed(item.id) is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_player_does_not_mark_completion_when_position_is_unknown(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.position = None
        dialog._save_position()
        assert context.playback_positions.get(item.id) is None
        assert context.playback_completion.is_completed(item.id) is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
