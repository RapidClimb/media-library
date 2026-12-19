from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from media_library.app import bootstrap
from media_library.library import CATEGORY_FOLDER_NAMES, LibraryItem
from media_library.media_files import discover_media_files
from media_library.ui.image_viewer import ImageViewerDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _scanned_item(
    tmp_path: Path, category: str, item_name: str, files: dict[str, bytes]
) -> tuple[object, LibraryItem]:
    home = tmp_path / "home"
    folder = home / CATEGORY_FOLDER_NAMES[category] / item_name
    for relative, data in files.items():
        _write(folder / relative, data)
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=[category])
    item = next(item for item in context.library.list_items(category) if item.name == item_name)
    return context, item


class FakeEngine:
    """Small stand-in for MpvEngine so dialog timing logic can be tested quickly."""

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
        self.volume_calls: list[int] = []
        self.stop_calls = 0
        self.speed = 1.0
        self.speed_calls: list[float] = []
        self.set_track_calls: list[tuple[str, int | None]] = []
        self.ab_loop: tuple[float, float] | None = None
        self.tracks: list[dict[str, object]] = [
            {
                "type": "audio",
                "id": 1,
                "title": "Audio 1",
                "lang": "jpn",
                "selected": True,
            },
            {
                "type": "audio",
                "id": 2,
                "title": "Audio 2",
                "lang": "eng",
                "selected": False,
            },
            {
                "type": "sub",
                "id": 3,
                "title": "English",
                "lang": "eng",
                "selected": False,
            },
        ]
        FakeEngine.instances.append(self)

    def load(self, media_path, timeout: float = 10.0) -> None:
        del timeout
        path = Path(media_path)
        if self.fail_on is not None and path.name == self.fail_on:
            raise RuntimeError("synthetic load failure")
        self.loaded_paths.append(path)
        self.media_path = path
        self.duration = 8.0 if path.suffix.lower() == ".mp4" else 6.0
        self.position = 0.0
        self.paused = False
        self.ended = False

    @property
    def time_pos(self) -> float | None:
        return None if self.ended else self.position

    def toggle_pause(self) -> None:
        self.paused = not self.paused

    def seek_relative(self, delta_seconds: float) -> None:
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, self.position + delta_seconds))

    def seek(self, seconds: float) -> None:
        self.seek_calls.append(float(seconds))
        if self.duration is not None:
            self.position = max(0.0, min(self.duration, float(seconds)))

    def set_volume(self, volume: int) -> int:
        self.volume = max(0, min(100, int(volume)))
        self.volume_calls.append(self.volume)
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
        self.set_track_calls.append((kind, track_id))
        for track in self.tracks:
            if track.get("type") != kind:
                continue
            track["selected"] = (track_id is None and kind == "sub") or track.get("id") == track_id

    def set_speed(self, speed: float) -> float:
        self.speed = max(0.25, min(4.0, float(speed)))
        self.speed_calls.append(self.speed)
        return self.speed

    def set_ab_loop(self, start_seconds: float, end_seconds: float) -> None:
        if not (float(start_seconds) < float(end_seconds)):
            raise ValueError("invalid A-B loop")
        self.ab_loop = (float(start_seconds), float(end_seconds))

    def clear_ab_loop(self) -> None:
        self.ab_loop = None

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


def _player_case(tmp_path: Path) -> tuple[object, LibraryItem, list]:
    context, item = _scanned_item(
        tmp_path,
        "videos",
        "Video Pack",
        {"ep 1.mp4": b"fake one", "ep 2.mp4": b"fake two"},
    )
    return context, item, discover_media_files(item)


def test_player_switches_tracks_and_records_sessions(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        assert fake.extra_options["sub_auto"] == "fuzzy"
        assert dialog._track_list.count() == 2
        assert [dialog._track_list.item(i).text() for i in range(2)] == [
            "ep 1.mp4",
            "ep 2.mp4",
        ]

        dialog._play_track(0)
        assert fake.loaded_paths[-1] == files[0].path
        assert dialog._current_index == 0
        assert dialog._track_list.currentRow() == 0
        assert dialog._state == "playing"
        assert dialog._play_button.text() == "暂停"
        assert dialog._prev_button.isEnabled() is False
        assert dialog._next_button.isEnabled() is True
        assert dialog._time_label.text() == "00:00 / 00:08"

        dialog._toggle_playback()
        qapp.processEvents()
        assert fake.paused is True
        assert dialog._state == "paused"
        assert dialog._play_button.text() == "播放"
        dialog._seek_relative(10.0)
        assert fake.position == 8.0
        dialog._seek_relative(-10.0)
        assert fake.position == 0.0

        time.sleep(0.06)
        dialog._play_track(1)
        assert dialog._current_index == 1
        assert dialog._track_list.currentRow() == 1
        assert fake.loaded_paths[-1] == files[1].path
        assert dialog._prev_button.isEnabled() is True
        assert dialog._next_button.isEnabled() is False
        between = context.history.stats(item.id)
        assert between.session_count == 1
        assert between.total_seconds > 0.03
        assert dialog._state == "playing"

        time.sleep(0.06)
        dialog.close()
        stats = context.history.stats(item.id)
        assert stats.session_count == 2
        assert stats.total_seconds > 0.06
        assert stats.last_played_at is not None
        assert fake.closed is True
    finally:
        dialog.close()


def test_player_eof_finalizes_once_and_replay_starts_new_session(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        time.sleep(0.06)
        fake.position = fake.duration
        fake.ended = True
        dialog._on_tick()
        stats = context.history.stats(item.id)
        assert stats.session_count == 1
        assert stats.total_seconds > 0.02
        assert dialog._tracker.active is False
        assert dialog._state == "ended"
        assert dialog._time_label.text() == "00:08 / 00:08"
        assert dialog._progress.value() == 1000
        assert dialog._play_button.text() == "播放"

        dialog._on_tick()
        assert context.history.stats(item.id).session_count == 1

        dialog._toggle_playback()
        assert len(fake.loaded_paths) == 2
        assert dialog._state == "playing"
        assert dialog._tracker.active is True
        assert context.history.stats(item.id).session_count == 1
        time.sleep(0.06)
        dialog.close()
        stats = context.history.stats(item.id)
        assert stats.session_count == 2
        assert stats.total_seconds > 0.06
    finally:
        dialog.close()


def test_player_load_error_does_not_record_session(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        fake.fail_on = files[0].path.name
        dialog._play_track(0)
        assert dialog._state == "error"
        assert "synthetic load failure" in (dialog._error_message or "")
        assert dialog._tracker.active is False
        assert dialog._play_button.text() == "播放"
        assert context.history.stats(item.id).session_count == 0

        dialog.close()
        assert context.history.stats(item.id).session_count == 0
        assert fake.closed is True
    finally:
        dialog.close()


def test_player_seekbar_drag_previews_then_commits(qapp, tmp_path: Path, fake_mpv) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog.resize(1280, 760)
        dialog.show()
        qapp.processEvents()
        dialog._play_track(0)
        qapp.processEvents()
        bar = dialog._progress
        assert bar.isEnabled() is True
        assert bar.value() == 0

        middle = bar.height() // 2
        QTest.mousePress(
            bar,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(bar.x_for_value(260)), middle),
        )
        qapp.processEvents()
        assert dialog._seeking is True
        assert dialog._time_label.text() == "00:02 / 00:08"
        assert fake.seek_calls == []
        dialog._on_tick()
        assert dialog._time_label.text() == "00:02 / 00:08"

        QTest.mouseMove(bar, QPoint(round(bar.x_for_value(760)), middle))
        qapp.processEvents()
        assert dialog._time_label.text() == "00:06 / 00:08"
        assert fake.seek_calls == []

        QTest.mouseRelease(
            bar,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(bar.x_for_value(760)), middle),
        )
        qapp.processEvents()
        assert len(fake.seek_calls) == 1
        assert fake.seek_calls[0] == pytest.approx(6.08, abs=0.1)
        assert fake.position == pytest.approx(6.08, abs=0.1)
        assert dialog._seeking is False
        assert dialog._time_label.text() == "00:06 / 00:08"
        assert bar.value() == pytest.approx(760, abs=2)
    finally:
        dialog.close()


def test_player_volume_mute_and_keyboard_controls(qapp, tmp_path: Path, fake_mpv) -> None:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        fake.duration = 30.0
        dialog._track_duration = 30.0
        assert dialog.SEEK_STEP_SECONDS == 10.0
        assert dialog._volume_slider.value() == 80
        dialog._change_volume(-5)
        assert fake.volume == 75
        assert fake.volume_calls[-1] == 75
        dialog._toggle_mute()
        assert fake.muted is True
        assert dialog._mute_button.toolTip() == "取消静音"
        dialog._change_volume(5)
        assert fake.volume == 80
        assert fake.muted is False
        assert dialog._mute_button.toolTip() == "静音"
        dialog._volume_slider.setValue(0)
        assert fake.volume == 0
        dialog._volume_slider.setValue(50)
        assert fake.volume == 50

        def press(key: Qt.Key) -> None:
            event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
            dialog.keyPressEvent(event)

        fake.position = 3.0
        press(Qt.Key.Key_Right)
        assert fake.position == 13.0
        press(Qt.Key.Key_Left)
        assert fake.position == 3.0
        press(Qt.Key.Key_Up)
        assert fake.volume == 55
        press(Qt.Key.Key_Down)
        assert fake.volume == 50
        press(Qt.Key.Key_Space)
        assert fake.paused is True
        assert dialog._state == "paused"
        assert dialog._play_button.text() == "播放"
        press(Qt.Key.Key_Space)
        assert fake.paused is False
        assert dialog._state == "playing"
        press(Qt.Key.Key_M)
        assert fake.muted is True
        press(Qt.Key.Key_M)
        assert fake.muted is False
        press(Qt.Key.Key_S)
        assert fake.stop_calls == 1
        assert dialog._state == "ready"
    finally:
        dialog.close()


def test_player_stop_finishes_session_and_play_restarts(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        time.sleep(0.06)
        dialog._stop_playback()
        assert fake.stop_calls == 1
        assert dialog._tracker.active is False
        assert dialog._state == "ready"
        assert dialog._time_label.text() == "--:-- / --:--"
        assert dialog._progress.isEnabled() is False
        assert dialog._play_button.text() == "播放"
        assert dialog._stop_button.isEnabled() is False
        stats = context.history.stats(item.id)
        assert stats.session_count == 1
        assert stats.total_seconds > 0.03

        dialog._toggle_playback()
        assert dialog._state == "playing"
        assert dialog._tracker.active is True
        assert len(fake.loaded_paths) == 2
        time.sleep(0.06)
        dialog.close()
        stats = context.history.stats(item.id)
        assert stats.session_count == 2
        assert stats.total_seconds > 0.06
    finally:
        dialog.close()


def test_player_playlist_toggle_and_fullscreen_restore(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        dialog.resize(1100, 700)
        dialog.show()
        qapp.processEvents()
        dialog._play_track(0)
        qapp.processEvents()
        assert dialog._side_panel.isHidden() is False
        assert dialog._playlist_button.isChecked() is True
        dialog._playlist_button.click()
        assert dialog._playlist_visible is False
        assert dialog._side_panel.isHidden() is True
        assert dialog._playlist_button.isChecked() is False
        dialog._playlist_button.click()
        assert dialog._playlist_visible is True
        assert dialog._side_panel.isHidden() is False
        assert dialog._playlist_button.isChecked() is True

        dialog._toggle_fullscreen()
        qapp.processEvents()
        try:
            assert dialog.isFullScreen() is True
            assert dialog._side_panel.isHidden() is True
            assert dialog._playlist_button.isEnabled() is False
            assert dialog._controls_panel.isHidden() is False
            dialog._hide_fullscreen_controls()
            assert dialog._controls_panel.isHidden() is True
            dialog._show_fullscreen_controls()
            assert dialog._controls_panel.isHidden() is False
        finally:
            dialog._toggle_fullscreen()
            qapp.processEvents()
        assert dialog.isFullScreen() is False
        assert dialog._side_panel.isHidden() is False
        assert dialog._playlist_button.isEnabled() is True
        assert dialog._playlist_button.isChecked() is True
        assert dialog._controls_panel.isHidden() is False
        assert dialog._stop_button.toolTip() == "停止"
        assert dialog._mute_button.toolTip() == "静音"
        assert dialog._playlist_button.toolTip() == "播放列表"
        assert dialog._fullscreen_button.toolTip() == "全屏"
        assert dialog._session_value.text() != ""
        assert dialog._total_value.text() != ""
        assert dialog._last_value.text() != ""
    finally:
        dialog.close()


def _make_image(path: Path, color: tuple[int, int, int], fmt: str | None = None) -> None:
    image = Image.new("RGB", (900, 600), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((80, 80, 420, 300), fill=(240, 190, 70))
    draw.ellipse((480, 220, 820, 520), fill=(240, 240, 240))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format=fmt)


def test_image_viewer_scales_navigates_and_does_not_record_time(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    folder = home / "图片" / "Art"
    _make_image(folder / "art 1.png", (40, 90, 140))
    _make_image(folder / "art 2.jpg", (90, 140, 70))
    _make_image(folder / "art 10.webp", (140, 70, 100))
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Art")
    files = discover_media_files(item)
    assert [media.relative_path for media in files] == ["art 1.png", "art 2.jpg", "art 10.webp"]

    dialog = ImageViewerDialog(context, item, files)
    try:
        dialog.resize(1000, 720)
        dialog.show()
        qapp.processEvents()
        assert dialog.image_count == 3
        assert dialog.current_index == 0
        assert dialog._counter_label.text() == "1 / 3"
        assert dialog._name_label.text() == "art 1.png"
        assert dialog._prev_button.isEnabled() is True
        assert dialog._next_button.isEnabled() is True
        assert dialog._canvas._source is not None and not dialog._canvas._source.isNull()
        assert dialog._last_error is None

        dialog._go(1)
        qapp.processEvents()
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 3"
        assert dialog._name_label.text() == "art 2.jpg"
        assert dialog._prev_button.isEnabled() is True
        assert dialog._next_button.isEnabled() is True

        dialog._go(1)
        qapp.processEvents()
        assert dialog.current_index == 2
        assert dialog._counter_label.text() == "3 / 3"
        assert dialog._name_label.text() == "art 10.webp"
        assert dialog._next_button.isEnabled() is True
        dialog._go(1)
        assert dialog.current_index == 0
        assert dialog._wrap_label.isVisible() is True

        dialog.close()
        stats = context.history.stats(item.id)
        assert stats.session_count == 0
        assert stats.total_seconds == 0.0
    finally:
        dialog.close()


def test_image_viewer_handles_corrupt_image(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    broken_folder = home / "图片" / "Broken"
    _write(broken_folder / "bad.png", b"not an image")
    _make_image(broken_folder / "good.png", (70, 100, 130))
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Broken")
    files = discover_media_files(item)
    dialog = ImageViewerDialog(context, item, files)
    try:
        assert dialog.current_index == 0
        assert dialog._last_error is not None
        assert dialog._canvas._source is None
        assert "无法显示这张图片" in dialog._canvas.text()
        assert dialog._next_button.isEnabled() is True
        dialog._go(1)
        assert dialog.current_index == 1
        assert dialog._last_error is None
        assert dialog._canvas._source is not None
    finally:
        dialog.close()


def test_image_viewer_cjk_middle_elides_long_relative_path(qapp, tmp_path: Path) -> None:
    from media_library.ui.paint_kit import text_width

    home = tmp_path / "home"
    folder = home / "图片" / "Art"
    long_relative = (
        "非常长的中文目录名称/第二层同样很长的中文子目录/"
        "第三层也是很长很长的中文目录/最终图片文件名.png"
    )
    _make_image(folder / long_relative, (60, 80, 120))
    context = bootstrap(home, console_log=False)
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Art")
    files = discover_media_files(item)
    assert [media.relative_path for media in files] == [long_relative]

    dialog = ImageViewerDialog(context, item, files)
    try:
        dialog.show()
        qapp.processEvents()
        label_text = dialog._name_label.text()
        assert label_text != long_relative
        assert label_text.startswith("非常")
        assert label_text.endswith("最终图片文件名.png")
        assert "…" in label_text
        assert text_width(label_text, dialog._name_label.font()) <= 440
        assert dialog._name_label.toolTip() == str(files[0].path)
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_player_resumes_last_played_file_and_persists_position_on_close(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    context.playback_positions.save(item.id, files[1].relative_path, 4.0, 8.0)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._load_initial_track()
        assert dialog._current_index == 1
        assert fake.loaded_paths[-1] == files[1].path
        assert fake.seek_calls == [4.0]
        assert fake.position == 4.0
        assert dialog._time_label.text() == "00:04 / 00:08"
    finally:
        dialog.close()
    saved = context.playback_positions.get(item.id)
    assert saved is not None
    assert saved.media_relative_path == files[1].relative_path
    assert saved.position_seconds == 4.0


def test_player_skips_near_end_resume_and_replay_ignores_saved_position(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    context.playback_positions.save(item.id, files[0].relative_path, 7.5, 8.0)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert fake.seek_calls == []

        fake.position = 4.0
        context.playback_positions.save(item.id, files[0].relative_path, 4.0, 8.0)
        dialog._replay()
        assert fake.seek_calls == []
        assert context.playback_positions.get(item.id) is None
    finally:
        dialog.close()


def test_player_saves_position_during_playback_and_clears_at_eof(
    qapp, tmp_path: Path, fake_mpv
) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert context.playback_positions.get(item.id) is None
        fake.position = 4.0
        dialog._on_tick()
        saved = context.playback_positions.get(item.id)
        assert saved is not None and saved.position_seconds == 4.0
        assert saved.media_relative_path == files[0].relative_path

        fake.ended = True
        dialog._on_tick()
        assert context.playback_positions.get(item.id) is None
    finally:
        dialog.close()


def test_player_audio_subtitle_speed_and_ab_loop_controls(qapp, tmp_path: Path, fake_mpv) -> None:
    from media_library.ui.player_dialog import PlayerDialog

    context, item, files = _player_case(tmp_path)
    dialog = PlayerDialog(context, item, files)
    try:
        fake = fake_mpv.instances[-1]
        dialog._play_track(0)
        assert dialog._audio_combo.count() == 2
        assert dialog._audio_combo.currentData() == 1
        assert dialog._audio_combo.itemText(0) == "Audio 1 (jpn)"
        assert dialog._subtitle_combo.count() == 2
        assert dialog._subtitle_combo.itemText(0) == "关闭"
        assert dialog._subtitle_combo.currentData() == "no"

        dialog._audio_combo.setCurrentIndex(1)
        qapp.processEvents()
        assert fake.set_track_calls[-1] == ("audio", 2)
        dialog._subtitle_combo.setCurrentIndex(1)
        qapp.processEvents()
        assert fake.set_track_calls[-1] == ("sub", 3)
        dialog._subtitle_combo.setCurrentIndex(0)
        qapp.processEvents()
        assert fake.set_track_calls[-1] == ("sub", None)

        assert dialog._speed_button.text() == "1×"
        dialog._speed_button.click()
        qapp.processEvents()
        assert fake.speed == 1.25
        assert dialog._speed_button.text() == "1.25×"

        fake.position = 2.0
        dialog._mark_loop_point("a")
        assert dialog._loop_status_label.text() == "已设 A：00:02，请设置 B 点"
        assert fake.ab_loop is None
        fake.position = 5.0
        dialog._mark_loop_point("b")
        assert fake.ab_loop == (2.0, 5.0)
        assert dialog._loop_status_label.text() == "循环：00:02 – 00:05"
        dialog._loop_clear_button.click()
        assert fake.ab_loop is None
        assert dialog._loop_status_label.text() == "未设置"

        fake.position = 4.0
        dialog._mark_loop_point("a")
        fake.position = 4.2
        dialog._mark_loop_point("b")
        assert dialog._loop_status_label.text() == "B 必须晚于 A 至少 0.5 秒"
        assert fake.ab_loop is None
        dialog._loop_clear_button.click()
        fake.position = 3.0
        dialog._mark_loop_point("b")
        assert dialog._loop_status_label.text() == "请先设置 A 点"
    finally:
        dialog.close()
