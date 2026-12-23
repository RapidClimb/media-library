"""Offscreen tests for the enhanced image viewer (zoom, pan, preload, keyboard)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from media_library.app import bootstrap
from media_library.media_files import discover_media_files
from media_library.ui import image_viewer
from media_library.ui.image_viewer import ImageViewerDialog


def _make_png(
    path: Path,
    size: tuple[int, int] = (900, 600),
    color: tuple[int, int, int] = (40, 90, 140),
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(*color))
    assert image.save(str(path), "PNG")


def _prepare(
    tmp_path: Path,
    names: list[str],
    *,
    size: tuple[int, int] = (900, 600),
    bad_names: tuple[str, ...] = (),
    language: str | None = None,
):
    home = tmp_path / "home"
    folder = home / "图片" / "Art"
    for index, name in enumerate(names):
        path = folder / name
        if name in bad_names:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"not an image")
        else:
            _make_png(path, size, (40 + index * 20, 90, 140))
    context = bootstrap(home, console_log=False)
    if language is not None:
        context.translator.set_language(language)
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Art")
    files = discover_media_files(item)
    assert [media.relative_path for media in files] == list(names)
    return context, item, files


def _wait_decoded(dialog, qapp, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._decode_inflight == 0:
            qapp.processEvents()
            return
        time.sleep(0.002)
    raise AssertionError("image decode did not finish in time")


def _show_dialog(context, item, files, qapp, *, width: int = 1000, height: int = 720):
    dialog = ImageViewerDialog(context, item, files)
    dialog.resize(width, height)
    dialog.show()
    qapp.processEvents()
    _wait_decoded(dialog, qapp)
    return dialog


def _dispose(dialog, qapp) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def _counting_loader(monkeypatch) -> list[Path]:
    real_load = image_viewer.load_qimage
    calls: list[Path] = []

    def counting(path: Path) -> QImage:
        calls.append(Path(path))
        return real_load(path)

    monkeypatch.setattr(image_viewer, "load_qimage", counting)
    return calls


def _send_wheel(canvas, *, delta_y: int, modifiers: Qt.KeyboardModifier) -> None:
    pos = QPointF(canvas.width() / 2, canvas.height() / 2)
    global_pos = QPointF(canvas.mapToGlobal(QPoint(int(pos.x()), int(pos.y()))))
    event = QWheelEvent(
        pos,
        global_pos,
        QPoint(0, 0),
        QPoint(0, delta_y),
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(canvas, event)


def _send_mouse(canvas, kind: QEvent.Type, pos: tuple[int, int], button, buttons) -> None:
    event = QMouseEvent(
        kind,
        QPointF(*pos),
        QPointF(canvas.mapToGlobal(QPoint(*pos))),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(canvas, event)


def test_zoom_buttons_keyboard_fit_actual_size_and_resize(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        canvas = dialog._canvas
        initial_fit = dialog.zoom_factor
        assert initial_fit > 0
        assert canvas.fit_mode is True
        assert dialog._zoom_label.text() == f"适应窗口 / {canvas.zoom_percent}%"
        assert dialog._zoom_out_button.isEnabled() is True
        assert dialog._zoom_in_button.isEnabled() is True
        assert canvas.offset == QPointF(0, 0)

        dialog._zoom_in_button.click()
        qapp.processEvents()
        zoomed = dialog.zoom_factor
        assert zoomed == pytest.approx(initial_fit * canvas.ZOOM_STEP)
        assert canvas.fit_mode is False
        assert dialog._zoom_label.text() == f"{canvas.zoom_percent}%"
        assert dialog._zoom_label.text() == f"{round(zoomed * 100)}%"

        dialog._zoom_out_button.click()
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(initial_fit)
        assert canvas.fit_mode is False

        QTest.keyClick(dialog, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(initial_fit * canvas.ZOOM_STEP)
        QTest.keyClick(dialog, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(initial_fit)

        dialog._actual_size_button.click()
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(1.0)
        assert dialog._zoom_label.text() == "100%"
        assert canvas.fit_mode is False
        assert canvas.offset == QPointF(0, 0)

        QTest.keyClick(dialog, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert canvas.fit_mode is True
        assert dialog.zoom_factor == pytest.approx(initial_fit)
        assert dialog._zoom_label.text() == f"适应窗口 / {canvas.zoom_percent}%"
        assert canvas.offset == QPointF(0, 0)

        QTest.keyClick(dialog, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(1.0)
        assert dialog._zoom_label.text() == "100%"
        QTest.keyClick(dialog, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert canvas.fit_mode is True

        # Ctrl++ (Ctrl+Shift+=) is the other common zoom-in binding.
        QTest.keyClick(
            dialog,
            Qt.Key.Key_Plus,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        qapp.processEvents()
        assert dialog.zoom_factor > initial_fit
        dialog.zoom_to_fit()
        qapp.processEvents()

        # Fit mode follows the window size and keeps the percentage in sync.
        dialog.resize(1200, 900)
        qapp.processEvents()
        assert dialog.zoom_factor > initial_fit
        assert canvas.fit_mode is True
        assert dialog._zoom_label.text() == f"适应窗口 / {canvas.zoom_percent}%"
        assert canvas.offset == QPointF(0, 0)
    finally:
        _dispose(dialog, qapp)


def test_zoom_is_clamped_between_min_and_max(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        canvas = dialog._canvas
        for _ in range(40):
            dialog.zoom_in()
        assert dialog.zoom_factor == pytest.approx(canvas.MAX_ZOOM)
        assert dialog._zoom_label.text() == "800%"
        for _ in range(200):
            dialog.zoom_out()
        assert dialog.zoom_factor == pytest.approx(canvas.MIN_ZOOM)
        assert dialog._zoom_label.text() == "5%"
        assert canvas.fit_mode is False

        dialog.zoom_to_fit()
        qapp.processEvents()
        assert canvas.fit_mode is True
        assert dialog._zoom_label.text() == f"适应窗口 / {canvas.zoom_percent}%"
    finally:
        _dispose(dialog, qapp)


def test_ctrl_wheel_zooms_and_plain_wheel_does_not(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        canvas = dialog._canvas
        fit = dialog.zoom_factor

        _send_wheel(canvas, delta_y=120, modifiers=Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(fit * canvas.ZOOM_STEP)
        assert canvas.fit_mode is False
        assert dialog._zoom_label.text() == f"{canvas.zoom_percent}%"

        _send_wheel(canvas, delta_y=-120, modifiers=Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(fit)

        _send_wheel(canvas, delta_y=240, modifiers=Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(fit * canvas.ZOOM_STEP**2)

        after = dialog.zoom_factor
        _send_wheel(canvas, delta_y=120, modifiers=Qt.KeyboardModifier.NoModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(after)

        # Small trackpad deltas accumulate until a full 120-unit step is reached.
        dialog.zoom_to_fit()
        qapp.processEvents()
        _send_wheel(canvas, delta_y=60, modifiers=Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(fit)
        _send_wheel(canvas, delta_y=60, modifiers=Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(fit * canvas.ZOOM_STEP)
    finally:
        _dispose(dialog, qapp)


def test_pan_drag_clamps_to_image_bounds_and_fit_resets_center(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png"], size=(1600, 1200))
    dialog = _show_dialog(context, item, files, qapp)
    try:
        canvas = dialog._canvas
        initial_fit = dialog.zoom_factor
        assert canvas.can_pan is False
        center = (canvas.width() // 2, canvas.height() // 2)

        # A fitted image is smaller than the viewport, so dragging does nothing.
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonPress,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas._dragging is False
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            (center[0] + 60, center[1] + 30),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas.offset == QPointF(0, 0)

        dialog.zoom_to_actual_size()
        qapp.processEvents()
        assert dialog.zoom_factor == pytest.approx(1.0)
        assert canvas.can_pan is True
        max_x = (1600 - canvas.width()) / 2
        max_y = (1200 - canvas.height()) / 2
        assert max_x > 0 and max_y > 0

        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonPress,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas._dragging is True
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            (center[0] + 80, center[1] + 40),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas.offset.x() == pytest.approx(80)
        assert canvas.offset.y() == pytest.approx(40)

        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            (center[0] + 5000, center[1] + 5000),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas.offset.x() == pytest.approx(max_x)
        assert canvas.offset.y() == pytest.approx(max_y)

        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            (center[0] - 5000, center[1] - 5000),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        assert canvas.offset.x() == pytest.approx(-max_x)
        assert canvas.offset.y() == pytest.approx(-max_y)

        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            (center[0] - 5000, center[1] - 5000),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        assert canvas._dragging is False
        assert canvas.cursor().shape() == Qt.CursorShape.OpenHandCursor

        dialog.zoom_to_fit()
        qapp.processEvents()
        assert canvas.fit_mode is True
        assert canvas.offset == QPointF(0, 0)
        assert canvas.can_pan is False
        assert dialog.zoom_factor == pytest.approx(initial_fit)
    finally:
        _dispose(dialog, qapp)


def test_fullscreen_toggle_with_f11_button_double_click_and_escape(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert dialog.fullscreen is False
        assert dialog.isFullScreen() is False
        assert dialog._fullscreen_button.text() == "全屏"

        QTest.keyClick(dialog, Qt.Key.Key_F11)
        qapp.processEvents()
        assert dialog.fullscreen is True
        assert dialog.isFullScreen() is True
        assert dialog._fullscreen_button.text() == "退出全屏"
        assert dialog.isVisible() is True
        assert dialog._shut_down is False

        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert dialog.fullscreen is False
        assert dialog.isFullScreen() is False
        assert dialog._fullscreen_button.text() == "全屏"
        assert dialog.isVisible() is True
        assert dialog._shut_down is False
        assert dialog.current_index == 0
        assert dialog._canvas.has_image is True

        dialog._fullscreen_button.click()
        qapp.processEvents()
        assert dialog.fullscreen is True
        assert dialog.isFullScreen() is True
        dialog._fullscreen_button.click()
        qapp.processEvents()
        assert dialog.fullscreen is False
        assert dialog.isFullScreen() is False

        canvas = dialog._canvas
        QTest.mouseDClick(
            canvas,
            Qt.MouseButton.LeftButton,
            pos=QPoint(canvas.width() // 2, canvas.height() // 2),
        )
        qapp.processEvents()
        assert dialog.fullscreen is True
        assert dialog.isFullScreen() is True
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert dialog.fullscreen is False

        # Closing while fullscreen still runs the normal shutdown path.
        dialog.toggle_fullscreen()
        qapp.processEvents()
        assert dialog.isFullScreen() is True
        dialog.close()
        qapp.processEvents()
        assert dialog._shut_down is True
        assert dialog.isVisible() is False
        assert dialog._image_cache == {}
    finally:
        _dispose(dialog, qapp)


def test_escape_still_closes_windowed_viewer(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert dialog.fullscreen is False
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert dialog.isVisible() is False
        assert dialog._shut_down is True
        assert dialog.result() == QDialog.DialogCode.Rejected.value
    finally:
        _dispose(dialog, qapp)


def test_preloads_neighbours_and_reuses_cached_images(qapp, tmp_path: Path, monkeypatch) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png", "art 3.png"])
    calls = _counting_loader(monkeypatch)
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert calls == [files[0].path, files[1].path]
        assert set(dialog._image_cache) == {files[0].path, files[1].path}
        assert dialog._canvas.has_image is True
        assert dialog._last_error is None

        dialog._go(1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert calls == [files[0].path, files[1].path, files[2].path]
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 3"
        assert set(dialog._image_cache) == {media.path for media in files}

        dialog._go(-1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert calls == [files[0].path, files[1].path, files[2].path]
        assert dialog.current_index == 0
        assert dialog._counter_label.text() == "1 / 3"
        assert dialog._canvas.has_image is True

        dialog._go(1)
        dialog._go(1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert calls == [files[0].path, files[1].path, files[2].path]
        assert dialog.current_index == 2
        assert dialog._counter_label.text() == "3 / 3"
        assert dialog._next_button.isEnabled() is False
        assert dialog._prev_button.isEnabled() is True
        assert len(dialog._image_cache) == 3

        dialog.close()
        qapp.processEvents()
        assert dialog._image_cache == {}
        assert dialog._image_errors == {}
    finally:
        _dispose(dialog, qapp)


def test_cache_is_bounded_while_browsing_a_long_folder(qapp, tmp_path: Path, monkeypatch) -> None:
    names = [f"art {index}.png" for index in range(1, 10)]
    context, item, files = _prepare(tmp_path, names)
    calls = _counting_loader(monkeypatch)
    dialog = _show_dialog(context, item, files, qapp)
    try:
        for _ in range(len(files) - 1):
            dialog._go(1)
            qapp.processEvents()
            _wait_decoded(dialog, qapp)
            assert len(dialog._image_cache) <= dialog.CACHE_LIMIT
            assert dialog._canvas.has_image is True
            assert dialog._last_error is None
        assert len(dialog._image_cache) == dialog.CACHE_LIMIT
        # Every next image was already preloaded: exactly one decode per file.
        assert calls == [media.path for media in files]
        assert dialog.current_index == len(files) - 1
    finally:
        _dispose(dialog, qapp)


def test_bad_neighbour_preload_is_safe_and_error_is_cached(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context, item, files = _prepare(
        tmp_path, ["art 1.png", "art 2.png", "art 3.png"], bad_names=("art 2.png",)
    )
    calls = _counting_loader(monkeypatch)
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert calls == [files[0].path, files[1].path]
        assert dialog._last_error is None
        assert set(dialog._image_cache) == {files[0].path}
        assert files[1].path in dialog._image_errors
        assert dialog._image_errors[files[1].path]

        dialog._go(1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 3"
        assert dialog._last_error is not None
        assert dialog._canvas.has_image is False
        assert dialog._canvas._source is None
        assert "无法显示这张图片" in dialog._canvas.text()
        assert dialog._zoom_label.text() == "—"
        assert dialog._zoom_in_button.isEnabled() is False
        assert dialog._zoom_out_button.isEnabled() is False
        assert dialog._fullscreen_button.isEnabled() is True
        assert dialog._prev_button.isEnabled() is True
        assert dialog._next_button.isEnabled() is True
        assert calls == [files[0].path, files[1].path, files[2].path]
        assert set(dialog._image_cache) == {files[0].path, files[2].path}

        dialog._go(1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert dialog.current_index == 2
        assert dialog._last_error is None
        assert dialog._canvas.has_image is True
        assert dialog._canvas._source is not None
        assert dialog._zoom_in_button.isEnabled() is True
        assert calls == [files[0].path, files[1].path, files[2].path]

        dialog._go(-1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert dialog.current_index == 1
        assert dialog._last_error is not None
        assert "无法显示这张图片" in dialog._canvas.text()
        # The cached failure is reused instead of decoding the broken file again.
        assert calls == [files[0].path, files[1].path, files[2].path]
    finally:
        _dispose(dialog, qapp)


def test_bad_current_image_shows_error_and_zoom_controls_recover(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png"], bad_names=("art 1.png",))
    calls = _counting_loader(monkeypatch)
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert calls == [files[0].path, files[1].path]
        assert dialog.current_index == 0
        assert dialog._last_error is not None
        assert dialog._canvas._source is None
        assert "无法显示这张图片" in dialog._canvas.text()
        assert dialog._zoom_label.text() == "—"
        assert dialog._zoom_in_button.isEnabled() is False
        assert dialog._fullscreen_button.isEnabled() is True
        assert dialog._prev_button.isEnabled() is False
        assert dialog._next_button.isEnabled() is True

        dialog._go(1)
        qapp.processEvents()
        _wait_decoded(dialog, qapp)
        assert dialog.current_index == 1
        assert dialog._last_error is None
        assert dialog._canvas._source is not None
        assert dialog._zoom_in_button.isEnabled() is True
        assert dialog._zoom_label.text().startswith("适应窗口 / ")
        assert calls == [files[0].path, files[1].path]
    finally:
        _dispose(dialog, qapp)


def test_keyboard_and_buttons_navigate_with_correct_index_and_counter(qapp, tmp_path: Path) -> None:
    names = ["art 1.png", "art 2.png", "art 3.png", "art 4.png"]
    context, item, files = _prepare(tmp_path, names)
    dialog = _show_dialog(context, item, files, qapp)
    try:
        assert dialog.current_index == 0
        assert dialog._counter_label.text() == "1 / 4"
        assert dialog._name_label.text() == "art 1.png"
        assert dialog._prev_button.isEnabled() is False
        assert dialog._next_button.isEnabled() is True
        assert dialog._prev_button.isVisible() is True
        assert dialog._next_button.isVisible() is True

        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 4"
        assert dialog._name_label.text() == "art 2.png"
        assert dialog._prev_button.isEnabled() is True

        QTest.keyClick(dialog, Qt.Key.Key_PageDown)
        qapp.processEvents()
        assert dialog.current_index == 2
        assert dialog._counter_label.text() == "3 / 4"

        QTest.keyClick(dialog, Qt.Key.Key_End)
        qapp.processEvents()
        assert dialog.current_index == 3
        assert dialog._counter_label.text() == "4 / 4"
        assert dialog._next_button.isEnabled() is False
        assert dialog._prev_button.isEnabled() is True

        # Navigation stops at both ends instead of wrapping around.
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert dialog.current_index == 3
        assert dialog._counter_label.text() == "4 / 4"
        QTest.keyClick(dialog, Qt.Key.Key_PageDown)
        qapp.processEvents()
        assert dialog.current_index == 3

        QTest.keyClick(dialog, Qt.Key.Key_PageUp)
        qapp.processEvents()
        assert dialog.current_index == 2
        QTest.keyClick(dialog, Qt.Key.Key_Left)
        qapp.processEvents()
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 4"
        QTest.keyClick(dialog, Qt.Key.Key_Home)
        qapp.processEvents()
        assert dialog.current_index == 0
        assert dialog._counter_label.text() == "1 / 4"
        assert dialog._prev_button.isEnabled() is False

        QTest.keyClick(dialog, Qt.Key.Key_Left)
        qapp.processEvents()
        assert dialog.current_index == 0

        dialog._next_button.click()
        qapp.processEvents()
        assert dialog.current_index == 1
        assert dialog._counter_label.text() == "2 / 4"
        dialog._prev_button.click()
        qapp.processEvents()
        assert dialog.current_index == 0
        assert dialog._counter_label.text() == "1 / 4"

        # Navigation must not register viewing time, even after keyboard use.
        stats = context.history.stats(item.id)
        assert stats.session_count == 0
        assert stats.total_seconds == 0.0
    finally:
        _dispose(dialog, qapp)


def test_decode_runs_off_gui_thread_shows_placeholder_and_discards_stale(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import threading

    real_load = image_viewer.load_qimage
    main_thread = threading.current_thread()
    threads: list[bool] = []
    entered = threading.Event()
    gate = threading.Event()

    def slow_load(path: Path) -> QImage:
        threads.append(threading.current_thread() is main_thread)
        if Path(path).name == "art 1.png" and not gate.is_set():
            entered.set()
            gate.wait(2.0)
        return real_load(path)

    monkeypatch.setattr(image_viewer, "load_qimage", slow_load)
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png"])
    dialog = ImageViewerDialog(context, item, files)
    dialog.resize(1000, 720)
    dialog.show()
    qapp.processEvents()
    try:
        assert entered.wait(2.0)
        assert threads and threads[0] is False
        assert dialog._canvas.has_image is False
        assert dialog._canvas.text() == "正在载入图片…"
        dialog._go(1)
        qapp.processEvents()
        assert dialog.current_index == 1
        gate.set()
        _wait_decoded(dialog, qapp)
        assert dialog.current_index == 1
        assert dialog._canvas.has_image is True
        assert dialog._last_error is None
        center = dialog._canvas._source.toImage().pixelColor(20, 20)
        # The current page (art 2, red channel 60) is shown, not stale art 1 (40).
        assert center.red() >= 55 and center.blue() >= 130
    finally:
        gate.set()
        _dispose(dialog, qapp)


def test_cache_has_explicit_byte_limit_and_evicts_oldest(qapp, tmp_path: Path, monkeypatch) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        dialog._image_cache.clear()
        dialog._cache_bytes = 0
        dialog.CACHE_LIMIT = 5
        monkeypatch.setattr(dialog, "CACHE_BYTE_LIMIT", 80_000)
        first = QImage(100, 100, QImage.Format.Format_RGBA8888)
        first.fill(QColor(10, 10, 10))
        second = QImage(100, 100, QImage.Format.Format_RGBA8888)
        second.fill(QColor(20, 20, 20))
        third = QImage(100, 100, QImage.Format.Format_RGBA8888)
        third.fill(QColor(30, 30, 30))
        oversized = QImage(200, 200, QImage.Format.Format_RGBA8888)
        oversized.fill(QColor(40, 40, 40))
        size = int(first.sizeInBytes())
        assert size == 40_000
        dialog._store_image(Path("first.png"), first)
        dialog._store_image(Path("second.png"), second)
        assert dialog._cache_bytes == 2 * size
        dialog._store_image(Path("third.png"), third)
        assert list(dialog._image_cache) == [Path("second.png"), Path("third.png")]
        assert dialog._cache_bytes == 2 * size <= dialog.CACHE_BYTE_LIMIT
        dialog._store_image(Path("oversized.png"), oversized)
        assert Path("oversized.png") not in dialog._image_cache
        assert dialog._cache_bytes == 2 * size
    finally:
        _dispose(dialog, qapp)


def test_large_image_shows_preview_then_full_decode(qapp, tmp_path: Path, monkeypatch) -> None:
    import threading
    import time

    context, item, files = _prepare(tmp_path, ["big.png"], size=(2000, 1000))
    preview_calls: list[Path] = []
    real_preview = image_viewer.load_qimage_preview
    real_load = image_viewer.load_qimage
    full_entered = threading.Event()
    full_gate = threading.Event()

    def tracked_preview(path: Path) -> QImage:
        preview_calls.append(Path(path))
        return real_preview(path)

    def blocking_full(path: Path) -> QImage:
        full_entered.set()
        full_gate.wait(2.0)
        return real_load(path)

    monkeypatch.setattr(image_viewer, "load_qimage_preview", tracked_preview)
    monkeypatch.setattr(image_viewer, "load_qimage", blocking_full)
    monkeypatch.setattr(ImageViewerDialog, "PREVIEW_THRESHOLD_BYTES", 0)
    dialog = ImageViewerDialog(context, item, files)
    dialog.resize(1000, 720)
    dialog.show()
    qapp.processEvents()
    try:
        assert full_entered.wait(2.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            qapp.processEvents()
            if dialog._canvas.has_image:
                break
            time.sleep(0.005)
        assert preview_calls == [files[0].path]
        assert dialog._canvas.has_image is True
        assert dialog._canvas._image_size.width() == 1600
        full_gate.set()
        _wait_decoded(dialog, qapp)
        assert dialog._canvas._image_size.width() == 2000
        assert files[0].path in dialog._image_cache
        assert dialog._last_error is None
    finally:
        full_gate.set()
        _dispose(dialog, qapp)


def test_close_cancels_pending_decode_and_drops_late_result(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import threading
    import time

    real_load = image_viewer.load_qimage
    entered = threading.Event()
    gate = threading.Event()

    def blocked_load(path: Path) -> QImage:
        entered.set()
        gate.wait(2.0)
        return real_load(path)

    monkeypatch.setattr(image_viewer, "load_qimage", blocked_load)
    context, item, files = _prepare(tmp_path, ["art 1.png"])
    dialog = ImageViewerDialog(context, item, files)
    dialog.resize(1000, 720)
    dialog.show()
    qapp.processEvents()
    try:
        assert entered.wait(2.0)
        dialog.close()
        qapp.processEvents()
        assert dialog._shut_down is True
        gate.set()
        deadline = time.monotonic() + 1.0
        while dialog._decode_inflight and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()
        assert dialog._image_cache == {}
        assert dialog._cache_bytes == 0
        assert dialog._canvas.has_image is False
    finally:
        gate.set()
        dialog.deleteLater()
        qapp.processEvents()


def test_hint_and_zoom_label_are_localized(qapp, tmp_path: Path) -> None:
    context, item, files = _prepare(tmp_path / "zh", ["art 1.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        zh = dialog.accessibleDescription()
        assert zh == context.translator.tr("image.hint")
        for token in (
            "Ctrl+=",
            "Ctrl+-",
            "Ctrl+0",
            "Ctrl+1",
            "Ctrl+滚轮",
            "F11",
            "Esc",
            "Home/End",
            "PageUp/PageDown",
        ):
            assert token in zh
        assert "不计入播放时长" in zh
        assert dialog._zoom_label.text().startswith("适应窗口 / ")
    finally:
        _dispose(dialog, qapp)

    context_en, item_en, files_en = _prepare(tmp_path / "en", ["art 1.png"], language="en")
    dialog_en = _show_dialog(context_en, item_en, files_en, qapp)
    try:
        en = dialog_en.accessibleDescription()
        assert en == context_en.translator.tr("image.hint")
        for token in (
            "Ctrl+=",
            "Ctrl+-",
            "Ctrl+0",
            "Ctrl+1",
            "Ctrl+wheel",
            "F11",
            "Esc",
            "Home/End",
            "PageUp/PageDown",
        ):
            assert token in en
        assert "not timed" in en
        assert dialog_en._zoom_label.text().startswith("Fit / ")
        assert dialog_en._fit_button.text() == "Fit"
        assert dialog_en._fullscreen_button.text() == "Full screen"
        assert dialog_en._actual_size_button.text() == "100%"
    finally:
        _dispose(dialog_en, qapp)


def test_overlay_icon_controls_layout_accessibility_and_single_image_rules(
    qapp, tmp_path: Path
) -> None:
    context, item, files = _prepare(tmp_path / "multi", ["art 1.png", "art 2.png", "art 3.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        dialog.resize(1120, 760)
        qapp.processEvents()
        dialog._position_overlays()
        stage = dialog._stage
        assert dialog._prev_button.parent() is stage
        assert dialog._next_button.parent() is stage
        assert dialog._info_plaque.parent() is stage
        assert dialog._bottom_bar.parent() is dialog._root
        assert dialog._bottom_bar not in dialog._overlays
        assert not hasattr(dialog, "_hint_label")
        assert not hasattr(dialog, "_wrap_label")

        # Graphic controls carry localized names, tooltips and a real focus target.
        zh = dialog._t
        assert dialog._prev_button.accessibleName() == zh("image.prev")
        assert dialog._next_button.accessibleName() == zh("image.next")
        assert dialog._close_button.accessibleName() == zh("image.close")
        assert dialog._fullscreen_button.accessibleName() == zh("image.fullscreen")
        assert dialog._fit_button.toolTip() == zh("image.fit_tooltip")
        assert dialog._actual_size_button.toolTip() == zh("image.actual_size_tooltip")
        for button in (
            dialog._prev_button,
            dialog._next_button,
            dialog._fullscreen_button,
            dialog._close_button,
            dialog._zoom_out_button,
            dialog._zoom_in_button,
            dialog._fit_button,
            dialog._actual_size_button,
        ):
            assert button.minimumWidth() >= 40
            assert button.minimumHeight() >= 40
            assert button.focusPolicy() != Qt.FocusPolicy.NoFocus
            assert button.toolTip()

        # Side arrows sit opposite each other; every stage overlay stays inside the stage.
        prev_rect = dialog._prev_button.geometry()
        next_rect = dialog._next_button.geometry()
        assert prev_rect.right() < next_rect.left()
        for overlay in dialog._overlays:
            assert stage.rect().contains(overlay.geometry())
        assert not dialog._info_plaque.geometry().intersects(dialog._top_actions.geometry())

        # The zoom bar is docked below the stage in normal flow, never over the image.
        assert dialog._bottom_bar.isVisible() is True
        assert dialog._bottom_bar.geometry().top() >= stage.geometry().bottom()
        assert not stage.geometry().intersects(dialog._bottom_bar.geometry())
        canvas_bottom = dialog._canvas.mapTo(dialog, QPoint(0, dialog._canvas.height() - 1)).y()
        bar_top = dialog._bottom_bar.mapTo(dialog, QPoint(0, 0)).y()
        assert canvas_bottom < bar_top
        dialog.resize(900, 650)
        qapp.processEvents()
        dialog._position_overlays()
        assert dialog._bottom_bar.geometry().top() >= stage.geometry().bottom()
        assert not stage.geometry().intersects(dialog._bottom_bar.geometry())
    finally:
        _dispose(dialog, qapp)

    single_context, single_item, single_files = _prepare(tmp_path / "single", ["only.png"])
    single = _show_dialog(single_context, single_item, single_files, qapp)
    try:
        # Single-image viewers still show both arrows, disabled, so the
        # navigation affordance never looks missing.
        assert single._prev_button.isVisible() is True
        assert single._next_button.isVisible() is True
        assert single._prev_button.isEnabled() is False
        assert single._next_button.isEnabled() is False
    finally:
        _dispose(single, qapp)


def test_fullscreen_chrome_autohides_and_reveals_on_pointer_or_keyboard(
    qapp, tmp_path: Path
) -> None:
    context, item, files = _prepare(tmp_path, ["art 1.png", "art 2.png"])
    dialog = _show_dialog(context, item, files, qapp)
    try:
        QTest.keyClick(dialog, Qt.Key.Key_F11)
        qapp.processEvents()
        assert dialog.fullscreen is True
        assert dialog._chrome_visible is True
        assert dialog._hide_timer.isActive() is True

        dialog._hide_fullscreen_chrome()
        assert dialog._chrome_visible is False
        assert dialog._info_plaque.isVisible() is False
        assert dialog._prev_button.isVisible() is False
        assert dialog._bottom_bar.isVisible() is False
        assert dialog._fullscreen_button.isVisible() is False

        dialog._canvas.pointer_moved.emit()
        assert dialog._chrome_visible is True
        assert dialog._prev_button.isVisible() is True
        assert dialog._hide_timer.isActive() is True

        dialog._hide_fullscreen_chrome()
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        qapp.processEvents()
        assert dialog.current_index == 1
        assert dialog._chrome_visible is True

        dialog._hide_fullscreen_chrome()
        _send_mouse(
            dialog._canvas,
            QEvent.Type.MouseButtonPress,
            (dialog._canvas.width() // 2, dialog._canvas.height() // 2),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        assert dialog._chrome_visible is True

        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        qapp.processEvents()
        assert dialog.fullscreen is False
        assert dialog._chrome_visible is True
        assert dialog._hide_timer.isActive() is False
    finally:
        _dispose(dialog, qapp)
