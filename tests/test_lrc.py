from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import bootstrap
from media_library.library import CATEGORY_FOLDER_NAMES
from media_library.media_files import MediaFile, discover_media_files
from media_library.playback.lrc import (
    LyricsTimeline,
    decode_lrc_bytes,
    find_lrc_file,
    load_lrc_for,
    parse_lrc,
    parse_lrc_bytes,
    parse_lrc_offset,
    read_lrc,
)

# ------------------------------------------------------------------ parser unit tests


def test_parse_lrc_supports_centiseconds_milliseconds_and_whole_seconds() -> None:
    text = "\n".join(
        [
            "[00:02.50]Second line",
            "[00:00.05]First line",
            "[00:01.5]Half second line",
            "[00:01.234]Milliseconds line",
            "[00:01]Whole second line",
            "[00:03.00]Last line",
        ]
    )
    assert parse_lrc(text) == [
        (0.05, "First line"),
        (1.0, "Whole second line"),
        (1.234, "Milliseconds line"),
        (1.5, "Half second line"),
        (2.5, "Second line"),
        (3.0, "Last line"),
    ]


def test_parse_lrc_expands_multiple_timestamps_and_keeps_ties_stable() -> None:
    parsed = parse_lrc("[00:20.00][00:10.00]Chorus\n[00:24.00]End")
    assert parsed == [(10.0, "Chorus"), (20.0, "Chorus"), (24.0, "End")]

    assert parse_lrc("[00:01.00]First cue\n[00:01.00]Second cue") == [
        (1.0, "First cue"),
        (1.0, "Second cue"),
    ]
    # A duplicated tag on the same line is still one cue.
    assert parse_lrc("[00:01.00][00:01.00]Once") == [(1.0, "Once")]


def test_parse_lrc_accepts_extra_colon_fraction_and_strips_whitespace() -> None:
    assert parse_lrc("  [00:02:50]  Hello world  \n[01:02.05] Next line \r\n") == [
        (2.5, "Hello world"),
        (62.05, "Next line"),
    ]


def test_parse_lrc_accepts_leading_bom() -> None:
    assert parse_lrc("\ufeff[00:01.00]Hi\r\n[00:02.00]Bye\r\n") == [
        (1.0, "Hi"),
        (2.0, "Bye"),
    ]


def test_parse_lrc_ignores_metadata_blank_bad_and_textless_lines() -> None:
    text = "\n".join(
        [
            "",
            "[ti:Title]",
            "[ar:Artist]",
            "plain text without a timestamp",
            "[00:xx.00]bad stamp",
            "[00:61.00]invalid seconds",
            "[ab:cd]bad stamp",
            "[[00:07.00]not a leading tag",
            "text before [00:08.00]tag",
            "[00:05.00]",
            "[00:06.00]   ",
            "[00:09.00][00:62.00]still valid",
            "[00:12.00]valid line",
        ]
    )
    assert parse_lrc(text) == [(9.0, "still valid"), (12.0, "valid line")]


def test_parse_lrc_empty_and_timestamp_free_input_yield_nothing() -> None:
    assert parse_lrc("") == []
    assert parse_lrc("\n\n   \n") == []
    assert parse_lrc("[ti:Only metadata]\n[ar:Nobody]") == []
    assert parse_lrc("no timestamps at all") == []


def test_parse_lrc_positive_offset_shows_lyrics_earlier_and_clamps_at_zero() -> None:
    text = "\n".join(
        [
            "[offset:+500]",
            "[00:00.20]Early line",
            "[00:02.00]Second line",
            "[00:05.00][00:06.00]Third line",
        ]
    )
    assert parse_lrc_offset(text) == 500
    assert parse_lrc(text) == [
        (0.0, "Early line"),
        (1.5, "Second line"),
        (4.5, "Third line"),
        (5.5, "Third line"),
    ]
    # The offset is metadata, never a lyric line.
    assert all("offset" not in line for _, line in parse_lrc(text))


def test_parse_lrc_negative_offset_delays_lyrics() -> None:
    text = "[offset:-500]\n[00:00.20]First\n[00:02.00]Second"
    assert parse_lrc_offset(text) == -500
    assert parse_lrc(text) == [(0.7, "First"), (2.5, "Second")]


def test_parse_lrc_offset_uses_last_tag_and_accepts_spacing_and_case() -> None:
    text = "\n".join(
        [
            "[ti:Title]",
            "[offset:+1000]",
            "  [ OFFset : -250 ]  ",
            "[00:01.00]Line",
        ]
    )
    assert parse_lrc_offset(text) == -250
    assert parse_lrc(text) == [(1.25, "Line")]

    # Malformed offset tags are ignored instead of breaking parsing.
    assert parse_lrc_offset("[offset:abc]\n[offset:1.5]\n[offset:]") == 0
    assert parse_lrc_offset("text [offset:500]") == 0
    assert parse_lrc("[offset:abc]\n[00:01.00]Line") == [(1.0, "Line")]


def test_parse_lrc_offset_is_clamped_and_applied_to_bytes() -> None:
    huge_positive = "[offset:99999999]\n[01:30.00]Line"
    assert parse_lrc_offset(huge_positive) == 3_600_000
    assert parse_lrc(huge_positive) == [(0.0, "Line")]

    huge_negative = "[offset:-99999999]\n[00:10.00]Line"
    assert parse_lrc_offset(huge_negative) == -3_600_000
    assert parse_lrc(huge_negative) == [(3610.0, "Line")]

    data = "[offset:+250]\n[00:02.00]你好".encode("gb18030")
    assert parse_lrc_bytes(data) == [(1.75, "你好")]


def test_parse_lrc_offset_rounds_to_milliseconds_and_reorders() -> None:
    text = "[offset:+250]\n[00:03.000]Third\n[00:01.500]First\n[00:02.000]Second"
    parsed = parse_lrc(text)
    assert parsed == [(1.25, "First"), (1.75, "Second"), (2.75, "Third")]
    assert parse_lrc("[offset:+333]\n[00:01.00]Line") == [(0.667, "Line")]


def test_parse_lrc_bytes_tries_utf8_bom_utf8_and_gb18030(tmp_path: Path) -> None:
    text = "[ti:测试]\n[00:01.00]你好，世界\n[00:02.50]第二句\n"
    cases = {
        "bom.lrc": b"\xef\xbb\xbf" + text.encode("utf-8"),
        "utf8.lrc": text.encode("utf-8"),
        "gb18030.lrc": text.encode("gb18030"),
    }
    for name, data in cases.items():
        path = tmp_path / name
        path.write_bytes(data)
        assert read_lrc(path) == [(1.0, "你好，世界"), (2.5, "第二句")]

    assert decode_lrc_bytes(text.encode("gb18030")).startswith("[ti:测试]")


def test_read_lrc_handles_empty_missing_and_undecodable_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty.lrc"
    empty.write_bytes(b"")
    assert read_lrc(empty) == []
    assert read_lrc(tmp_path / "missing.lrc") == []

    undecodable = tmp_path / "noise.lrc"
    undecodable.write_bytes(b"\xff\xfe\x00\xd8")
    assert decode_lrc_bytes(b"\xff\xfe\x00\xd8") is None
    assert parse_lrc_bytes(b"\xff\xfe\x00\xd8") == []
    assert read_lrc(undecodable) == []


def test_find_lrc_file_uses_same_directory_and_stem(tmp_path: Path) -> None:
    audio = tmp_path / "Song.mp3"
    audio.write_bytes(b"fake")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "Song.lrc").write_text("[00:01.00]wrong folder", encoding="utf-8")
    (tmp_path / "Other.lrc").write_text("[00:01.00]wrong stem", encoding="utf-8")
    assert find_lrc_file(audio) is None
    assert load_lrc_for(audio) == []

    sidecar = tmp_path / "Song.lrc"
    sidecar.write_text("[00:01.00]right one", encoding="utf-8")
    assert find_lrc_file(audio) == sidecar
    assert load_lrc_for(audio) == [(1.0, "right one")]


def test_find_lrc_file_matches_stem_case_insensitively(tmp_path: Path) -> None:
    audio = tmp_path / "Track One.flac"
    audio.write_bytes(b"fake")
    sidecar = tmp_path / "tRACK oNE.LRC"
    sidecar.write_text("[00:03.00]Found me", encoding="utf-8")
    found = find_lrc_file(audio)
    assert found is not None
    assert found.samefile(sidecar)
    assert load_lrc_for(audio) == [(3.0, "Found me")]


def test_find_lrc_file_ignores_a_directory_named_like_the_sidecar(tmp_path: Path) -> None:
    audio = tmp_path / "Folder.mp3"
    audio.write_bytes(b"fake")
    (tmp_path / "Folder.lrc").mkdir()
    assert find_lrc_file(audio) is None


def test_lyrics_timeline_reports_the_active_line() -> None:
    timeline = LyricsTimeline([(0.5, "a"), (2.0, "b"), (2.0, "c"), (4.0, "d")])
    assert len(timeline) == 4
    assert timeline.active_index(None) == -1
    assert timeline.active_index(0.0) == -1
    assert timeline.active_index(0.5) == 0
    assert timeline.active_index(1.99) == 0
    assert timeline.active_index(2.0) == 2
    assert timeline.active_index(10.0) == 3
    assert LyricsTimeline().active_index(1.0) == -1


# ------------------------------------------------------------------ player dialog tests


FIRST_LRC = "\n".join(
    [
        "[ti:First Song]",
        "[ar:Tester]",
        "[00:00.50]Opening line",
        "[00:02.00][00:04.00]Repeated line",
        "[00:03.00]Middle line",
        "not a lyric",
        "[00:06.00]",
    ]
)
FIRST_LINES = [
    "Opening line",
    "Repeated line",
    "Middle line",
    "Repeated line",
]
AUDIO_FILES = {"01 first.mp3": b"one", "02 second.mp3": b"two", "03 third.mp3": b"three"}


class FakeEngine:
    """Small stand-in for MpvEngine so playback logic never starts libmpv."""

    instances: list[FakeEngine] = []

    def __init__(self, window_id=None, *, extra_options=None) -> None:
        self.window_id = window_id
        self.extra_options = dict(extra_options or {})
        self.loaded_paths: list[Path] = []
        self.media_path: Path | None = None
        self.duration: float | None = None
        self.position = 0.0
        self.paused = False
        self.ended = False
        self.closed = False
        self.fail_on: str | None = None
        self.volume = int(self.extra_options.get("volume", 80))
        self.muted = False
        self.seek_calls: list[float] = []
        self.stop_calls = 0
        self.ab_loop: tuple[float, float] | None = None
        self.tracks: list[dict[str, object]] = []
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

    def load(self, media_path, timeout: float = 10.0) -> None:
        del timeout
        path = Path(media_path)
        if self.fail_on is not None and path.name == self.fail_on:
            raise RuntimeError("synthetic load failure")
        self.loaded_paths.append(path)
        self.media_path = path
        self.duration = 6.0
        self.position = 0.0
        self.paused = False
        self.ended = False

    @property
    def time_pos(self) -> float | None:
        return None if self.ended else self.position

    def toggle_pause(self) -> None:
        self.paused = not self.paused

    def seek(self, seconds: float) -> None:
        self.seek_calls.append(float(seconds))
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, float(seconds)))

    def seek_relative(self, delta_seconds: float) -> None:
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, self.position + delta_seconds))

    def set_volume(self, volume: int) -> int:
        self.volume = max(0, min(100, int(volume)))
        return self.volume

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def selected_tracks(self, kind: str) -> list[dict[str, object]]:
        return [
            track for track in self.tracks if track.get("type") == kind and track.get("selected")
        ]

    def set_track(self, kind: str, track_id: int | None) -> None:
        del kind, track_id

    def set_speed(self, speed: float) -> float:
        return float(speed)

    def set_ab_loop(self, start_seconds: float, end_seconds: float) -> None:
        if not float(start_seconds) < float(end_seconds):
            raise ValueError("invalid A-B loop")
        self.ab_loop = (float(start_seconds), float(end_seconds))

    def clear_ab_loop(self) -> None:
        self.ab_loop = None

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
        self.stop_calls += 1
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


def _scanned_item(
    tmp_path: Path, category: str, item_name: str, files: dict[str, bytes]
) -> tuple[object, object]:
    home = tmp_path / "home"
    folder = home / CATEGORY_FOLDER_NAMES[category] / item_name
    for relative, data in files.items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=[category])
    item = next(entry for entry in context.library.list_items(category) if entry.name == item_name)
    return context, item


def _audio_case(tmp_path: Path):
    context, item = _scanned_item(tmp_path, "voice", "Album", dict(AUDIO_FILES))
    return context, item, discover_media_files(item)


def _close(dialog, qapp) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def test_audio_playlist_detection_accepts_voice_or_all_audio_files(tmp_path: Path) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    audio = [
        MediaFile(tmp_path / "a.mp3", "a.mp3"),
        MediaFile(tmp_path / "b.flac", "b.flac"),
    ]
    video = [MediaFile(tmp_path / "a.mp4", "a.mp4")]
    assert PlayerDialog._is_audio_playlist("voice", audio) is True
    assert PlayerDialog._is_audio_playlist("videos", audio) is True
    assert PlayerDialog._is_audio_playlist("videos", video) is False
    assert PlayerDialog._is_audio_playlist("videos", audio + video) is False
    assert PlayerDialog._is_audio_playlist("voice", []) is False


def test_player_shows_lyrics_highlights_by_time_and_seeks_on_click(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    files[0].path.with_suffix(".lrc").write_text(FIRST_LRC, encoding="utf-8")
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        assert dialog._lyrics_panel.isHidden() is False
        assert dialog._lyrics_list.isHidden() is True
        assert dialog._lyrics_empty.isHidden() is False

        dialog._play_track(0)
        assert dialog._lyrics_list.count() == 4
        assert [dialog._lyrics_list.item(i).text() for i in range(4)] == FIRST_LINES
        assert dialog._lyrics_list.isHidden() is False
        assert dialog._lyrics_empty.isHidden() is True
        assert dialog._active_lyric_index == -1

        fake.position = 0.75
        dialog._on_tick()
        assert dialog._active_lyric_index == 0
        assert dialog._lyrics_list.currentRow() == 0
        assert dialog._lyrics_list.currentItem().text() == "Opening line"

        fake.position = 2.5
        dialog._on_tick()
        assert dialog._active_lyric_index == 1
        assert dialog._lyrics_list.currentRow() == 1

        fake.position = 4.1
        dialog._on_tick()
        assert dialog._active_lyric_index == 3
        assert dialog._lyrics_list.currentRow() == 3

        fake.position = 0.1
        dialog._on_tick()
        assert dialog._active_lyric_index == -1
        assert dialog._lyrics_list.currentRow() == -1

        dialog._lyrics_list.itemClicked.emit(dialog._lyrics_list.item(2))
        assert fake.seek_calls == [3.0]
        assert fake.position == 3.0
        assert dialog._active_lyric_index == 2
        assert dialog._lyrics_list.currentRow() == 2
    finally:
        _close(dialog, qapp)


def test_player_switches_lyrics_with_track_and_handles_stop_safely(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    files[0].path.with_suffix(".lrc").write_text(FIRST_LRC, encoding="utf-8")
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert dialog._lyrics_list.count() == 4
        fake.position = 2.2
        dialog._on_tick()
        assert dialog._lyrics_list.currentRow() == 1

        dialog._play_track(1)  # this track has no sidecar
        assert dialog._lyrics_list.count() == 0
        assert dialog._lyrics_list.isHidden() is True
        assert dialog._lyrics_empty.isHidden() is False
        assert dialog._active_lyric_index == -1
        fake.position = 2.2
        dialog._on_tick()

        dialog._play_track(0)
        assert dialog._lyrics_list.count() == 4
        fake.position = 3.2
        dialog._on_tick()
        assert dialog._lyrics_list.currentRow() == 2

        dialog._stop_playback()
        assert dialog._active_lyric_index == -1
        assert dialog._lyrics_list.currentRow() == -1
        assert dialog._lyrics_list.count() == 4

        seeks_before = list(fake.seek_calls)
        dialog._lyrics_list.itemClicked.emit(dialog._lyrics_list.item(1))
        assert fake.seek_calls == seeks_before
    finally:
        _close(dialog, qapp)


def test_player_without_lyrics_shows_empty_state(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert dialog._lyrics_list.count() == 0
        assert dialog._lyrics_list.isHidden() is True
        assert dialog._lyrics_empty.isHidden() is False
        assert dialog._lyrics_empty.text() == "暂无歌词——没有找到同名 .lrc 文件。"
        fake.position = 1.0
        dialog._on_tick()
        assert dialog._active_lyric_index == -1
    finally:
        _close(dialog, qapp)


def test_video_playlist_hides_new_audio_controls_and_keeps_old_behaviour(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    files = {"ep 1.mp4": b"one", "ep 2.mp4": b"two", "ep 1.lrc": FIRST_LRC.encode("utf-8")}
    context, item = _scanned_item(tmp_path, "videos", "Video Pack", files)
    media = discover_media_files(item)
    dialog = PlayerDialog(context, item, media)
    try:
        fake = fake_mpv.instances[-1]
        assert dialog.play_mode == "off"
        assert dialog._play_mode_button.isHidden() is True
        assert dialog._mode_label.isHidden() is True
        assert dialog._lyrics_panel.isHidden() is True

        dialog._play_track(0)
        assert dialog._lyrics_list.count() == 0
        assert dialog._next_button.isEnabled() is True
        assert dialog._prev_button.isEnabled() is False

        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 0
        assert len(fake.loaded_paths) == 1
        assert dialog._state == "ended"
        assert dialog._tracker.active is False
        dialog._on_tick()
        assert len(fake.loaded_paths) == 1
    finally:
        _close(dialog, qapp)


def test_audio_mode_button_cycles_through_the_three_modes(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        assert dialog.play_mode == "sequential"
        assert dialog._play_mode_button.isHidden() is False
        assert dialog._mode_label.isHidden() is False
        assert dialog._play_mode_button.text() == "顺序播放"

        dialog._play_mode_button.click()
        assert dialog.play_mode == "shuffle"
        assert dialog._play_mode_button.text() == "随机播放"
        dialog._play_mode_button.click()
        assert dialog.play_mode == "repeat_one"
        assert dialog._play_mode_button.text() == "单曲循环"
        dialog._play_mode_button.click()
        assert dialog.play_mode == "sequential"
        assert dialog._play_mode_button.text() == "顺序播放"
        assert fake.loaded_paths == []
    finally:
        _close(dialog, qapp)


def test_audio_sequential_auto_advances_and_stops_at_the_end(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 1
        assert fake.loaded_paths[-1] == files[1].path
        assert dialog._state == "playing"

        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 2
        assert fake.loaded_paths[-1] == files[2].path

        loaded_before = len(fake.loaded_paths)
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 2
        assert len(fake.loaded_paths) == loaded_before
        assert dialog._state == "ended"
        assert dialog._tracker.active is False
        dialog._on_tick()
        assert len(fake.loaded_paths) == loaded_before
        assert dialog._next_button.isEnabled() is False
        assert dialog._prev_button.isEnabled() is True

        dialog._play_adjacent(-1)
        assert dialog._current_index == 1
        assert fake.loaded_paths[-1] == files[1].path
    finally:
        _close(dialog, qapp)


def test_audio_repeat_one_replays_current_and_keeps_ab_loop_compatible(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._set_play_mode("repeat_one")
        dialog._play_track(0)
        loaded_before = len(fake.loaded_paths)

        fake.position = 1.0
        dialog._mark_loop_point("a")
        fake.position = 2.0
        dialog._mark_loop_point("b")
        assert fake.ab_loop == (1.0, 2.0)
        dialog._on_tick()  # the A-B loop is running, so there is no EOF yet
        assert len(fake.loaded_paths) == loaded_before
        assert fake.ab_loop == (1.0, 2.0)
        assert dialog._current_index == 0

        dialog._clear_ab_loop()
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 0
        assert fake.loaded_paths[-1] == files[0].path
        assert len(fake.loaded_paths) == loaded_before + 1
        assert dialog._state == "playing"
        assert dialog._tracker.active is True
        assert fake.ab_loop is None
        assert dialog.play_mode == "repeat_one"
        assert dialog._play_mode_button.text() == "单曲循环"
    finally:
        _close(dialog, qapp)


def test_audio_shuffle_plays_every_track_once_then_stops(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._set_play_mode("shuffle")
        assert dialog._play_mode_button.text() == "随机播放"
        dialog._play_track(0)
        visited = [dialog._current_index]
        for _ in range(len(files) - 1):
            fake.position = fake.duration
            fake.ended = True
            dialog._on_tick()
            assert dialog._state == "playing"
            visited.append(dialog._current_index)
            assert fake.loaded_paths[-1] == files[dialog._current_index].path
        assert sorted(visited) == [0, 1, 2]

        loaded_before = len(fake.loaded_paths)
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert len(fake.loaded_paths) == loaded_before
        assert dialog._state == "ended"
        assert dialog._current_index == visited[-1]
        dialog._on_tick()
        assert len(fake.loaded_paths) == loaded_before
    finally:
        _close(dialog, qapp)


def test_audio_shuffle_skips_tracks_already_played_manually(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._set_play_mode("shuffle")
        dialog._play_track(0)
        dialog._play_adjacent(1)  # the user already listened to track 2
        assert dialog._current_index == 1
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 2
        assert fake.loaded_paths[-1] == files[2].path

        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._state == "ended"
        assert len(fake.loaded_paths) == 3
    finally:
        _close(dialog, qapp)


def test_audio_auto_advance_load_error_stops_instead_of_skipping(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.fail_on = files[1].path.name
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        assert dialog._current_index == 1
        assert dialog._state == "error"
        assert dialog._tracker.active is False
        assert len(fake.loaded_paths) == 1
        dialog._on_tick()
        assert len(fake.loaded_paths) == 1
        assert dialog._current_index == 1
    finally:
        _close(dialog, qapp)


def test_audio_previous_and_next_buttons_still_navigate_adjacent_tracks(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _audio_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert dialog._prev_button.isEnabled() is False
        assert dialog._next_button.isEnabled() is True
        dialog._play_adjacent(1)
        assert dialog._current_index == 1
        assert dialog._prev_button.isEnabled() is True
        assert dialog._next_button.isEnabled() is True
        dialog._play_adjacent(-1)
        assert dialog._current_index == 0

        dialog._set_play_mode("shuffle")
        dialog._play_adjacent(1)
        assert dialog._current_index == 1
        assert fake.loaded_paths[-1] == files[1].path
        dialog._play_adjacent(1)
        assert dialog._current_index == 2
        assert dialog._next_button.isEnabled() is False
    finally:
        _close(dialog, qapp)
