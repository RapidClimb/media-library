"""Regression tests for library-card focus, palette colours and selection motion."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import (
    QAbstractAnimation,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QImage, QPainter, QWheelEvent
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

from media_library.library import LibraryItem
from media_library.ui import cover_loader, library_grid_view, library_view
from media_library.ui.library_view import (
    CELL_HEIGHT,
    CELL_WIDTH,
    LibraryCardDelegate,
    LibraryGridView,
    LibraryListModel,
)
from media_library.ui.motion import animations_enabled
from media_library.ui.theme import active_theme, card_palette, set_active_theme

SOURCE_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "media_library" / "ui" / "library_view.py"
)


class PassThroughThumbnails:
    """Test provider: the fixture cover is already a tiny safe thumbnail."""

    def get_or_create(self, path):
        return Path(path)


@pytest.fixture(autouse=True)
def _default_theme():
    previous = active_theme()
    set_active_theme("default")
    yield
    set_active_theme(previous)


def _item(item_id: int, title: str, *, availability: str = "available") -> LibraryItem:
    return LibraryItem(
        id=item_id,
        root_id=1,
        category="games",
        relative_path=title,
        name=title,
        title=title,
        kind="folder",
        size_bytes=None,
        modified_ns=None,
        indexed_at="2026-12-18T00:00:00+00:00",
        is_missing=availability == "missing",
        availability=availability,
        root_path="C:/Library",
        full_path=f"C:/Library/{title}",
    )


@pytest.fixture
def grid(qapp):
    model = LibraryListModel()
    model.set_items(
        [
            _item(1, "Alpha Quest"),
            _item(2, "Beta Racer"),
            _item(3, "Gamma Run"),
        ]
    )
    view = LibraryGridView()
    delegate = LibraryCardDelegate(view)
    view.setModel(model)
    view.setItemDelegate(delegate)
    delegate.set_texts(
        category_labels={"games": "游戏"},
        cover_labels={"games": "GAMES"},
        status_labels={"offline": "离线", "missing": "文件缺失"},
        folder_label="Folder",
    )
    view.resize(720, CELL_HEIGHT * 2)
    view.show()
    qapp.processEvents()
    yield view, model, delegate
    view.close()
    view.deleteLater()
    qapp.processEvents()


def _render_card(
    delegate: LibraryCardDelegate,
    widget: LibraryGridView,
    index,
    *,
    selected: bool = False,
    focused: bool = False,
) -> QImage:
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, CELL_WIDTH, CELL_HEIGHT)
    state = QStyle.StateFlag.State_Enabled
    if selected:
        state |= QStyle.StateFlag.State_Selected
    if focused:
        state |= QStyle.StateFlag.State_HasFocus
    option.state = state
    option.widget = widget
    image = QImage(CELL_WIDTH, CELL_HEIGHT, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    try:
        delegate.paint(painter, option, index)
    finally:
        painter.end()
    return image


def _diff_pixels(first: QImage, second: QImage) -> int:
    assert first.size() == second.size()
    left = first.convertToFormat(QImage.Format.Format_RGBA8888)
    right = second.convertToFormat(QImage.Format.Format_RGBA8888)
    left_bytes = bytes(left.constBits())
    right_bytes = bytes(right.constBits())
    assert len(left_bytes) == len(right_bytes)
    return sum(
        1
        for offset in range(0, len(left_bytes), 4)
        if left_bytes[offset : offset + 4] != right_bytes[offset : offset + 4]
    )


def _contrast(first: QColor, second: QColor) -> float:
    def luminance(colour: QColor) -> float:
        channels = []
        for value in (colour.red(), colour.green(), colour.blue()):
            channel = value / 255.0
            channels.append(
                channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            )
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _flush_deferred_deletes(qapp) -> None:
    qapp.processEvents()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def _wait_until(qapp, predicate, *, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


class _FixedProgressView(LibraryGridView):
    """A grid view whose trace progress can be pinned for rendering checks."""

    def __init__(self, progress: float = 1.0) -> None:
        super().__init__()
        self.progress = progress

    def selection_progress(self, row: int) -> float:
        return self.progress


def test_focus_brackets_render_for_unselected_and_selected_cards(qapp, grid) -> None:
    view, model, delegate = grid
    index = model.index(0, 0)

    unfocused = _render_card(delegate, view, index)
    focused = _render_card(delegate, view, index, focused=True)
    assert _diff_pixels(unfocused, focused) >= 20

    selected_unfocused = _render_card(delegate, view, index, selected=True)
    selected_focused = _render_card(delegate, view, index, selected=True, focused=True)
    assert _diff_pixels(selected_unfocused, selected_focused) >= 20


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_focus_brackets_stay_visible_on_the_viewport_panel_in_both_themes(
    qapp, grid, theme: str
) -> None:
    """The brackets sit outside the card; they must contrast with the panel, not the yellow."""
    view, model, delegate = grid
    set_active_theme(theme)
    qapp.processEvents()
    palette = card_palette(theme)
    index = model.index(0, 0)

    def render_on_panel(*, focused: bool) -> QImage:
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, CELL_WIDTH, CELL_HEIGHT)
        option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected
        if focused:
            option.state |= QStyle.StateFlag.State_HasFocus
        option.widget = view
        image = QImage(CELL_WIDTH, CELL_HEIGHT, QImage.Format.Format_RGB32)
        image.fill(QColor(palette["card_bg"]))
        painter = QPainter(image)
        try:
            delegate.paint(painter, option, index)
        finally:
            painter.end()
        return image

    unfocused = render_on_panel(focused=False)
    focused = render_on_panel(focused=True)
    # The top-left registration bracket lives in the 16 px corner outside the
    # card. Anti-aliasing blends it with the panel, so compare the changed
    # pixels' contrast against the panel instead of demanding an exact colour.
    changed = [
        focused.pixelColor(x, y)
        for x in range(16)
        for y in range(16)
        if focused.pixelColor(x, y) != unfocused.pixelColor(x, y)
    ]
    assert len(changed) >= 12
    assert max(_contrast(colour, QColor(palette["card_bg"])) for colour in changed) >= 3.0


def test_library_view_source_has_no_hardcoded_hex_colours() -> None:
    source = SOURCE_PATH.read_text(encoding="utf-8")
    upper = source.upper()
    assert "#FFFA00" not in upper
    assert "#161616" not in upper
    assert re.findall(r"#[0-9A-Fa-f]{3,8}\b", source) == []


def test_reduce_motion_skips_selection_animation(qapp, monkeypatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", "1")
    assert animations_enabled() is False
    created: list[object] = []
    real_make_animation = library_grid_view.make_animation

    def spy(*args, **kwargs):
        created.append((args, kwargs))
        return real_make_animation(*args, **kwargs)

    monkeypatch.setattr(library_grid_view, "make_animation", spy)

    view = LibraryGridView()
    model = LibraryListModel()
    model.set_items([_item(1, "Alpha Quest"), _item(2, "Beta Racer"), _item(3, "Gamma Run")])
    view.setModel(model)
    try:
        view.setCurrentIndex(model.index(0, 0))
        qapp.processEvents()
        assert view.selection_progress(0) == 1.0

        view.setCurrentIndex(model.index(1, 0))
        qapp.processEvents()
        assert view.selection_progress(1) == 1.0
        assert view.selection_progress(0) == 1.0
        assert view.selection_progress(2) == 1.0
        assert view._selection_animation is None
        assert created == []
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_selection_animation_lands_new_current_row(qapp, monkeypatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", "0")
    assert animations_enabled() is True

    view = LibraryGridView()
    model = LibraryListModel()
    model.set_items([_item(1, "Alpha Quest"), _item(2, "Beta Racer"), _item(3, "Gamma Run")])
    view.setModel(model)
    view.show()
    try:
        # The first current row is initial population, not a move: it is fully landed.
        view.setCurrentIndex(model.index(0, 0))
        qapp.processEvents()
        assert view.selection_progress(0) == 1.0
        assert view._selection_animation is None

        view.setCurrentIndex(model.index(1, 0))
        first = view._selection_animation
        assert first is not None
        assert first.state() == QAbstractAnimation.State.Running
        assert view.selection_progress(1) < 1.0
        assert view.selection_progress(0) == 1.0

        deadline = time.monotonic() + 3.0
        while view.selection_progress(1) < 1.0 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert view.selection_progress(1) == 1.0
        assert view._selection_animation is None
        assert view.selection_progress(0) == 1.0
        assert view.selection_progress(2) == 1.0
        _flush_deferred_deletes(qapp)
        assert view.findChildren(QVariantAnimation) == []

        # Switching again mid-flight stops the old animation and starts the
        # new current row from zero instead of carrying the old progress over.
        view.setCurrentIndex(model.index(2, 0))
        second = view._selection_animation
        assert second is not None
        assert view.selection_progress(2) < 1.0
        view.setCurrentIndex(model.index(1, 0))
        assert second.state() == QAbstractAnimation.State.Stopped
        assert view.selection_progress(2) == 1.0
        assert view.selection_progress(1) < 1.0
        assert view._selection_animation is not second

        deadline = time.monotonic() + 3.0
        while view.selection_progress(1) < 1.0 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert view.selection_progress(1) == 1.0
        assert view._selection_animation is None
        _flush_deferred_deletes(qapp)
        assert view.findChildren(QVariantAnimation) == []
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_model_reset_stops_running_selection_animation(qapp, monkeypatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_REDUCE_MOTION", "0")
    view = LibraryGridView()
    model = LibraryListModel()
    model.set_items([_item(1, "Alpha Quest"), _item(2, "Beta Racer"), _item(3, "Gamma Run")])
    view.setModel(model)
    view.show()
    try:
        view.setCurrentIndex(model.index(0, 0))
        qapp.processEvents()
        view.setCurrentIndex(model.index(1, 0))
        assert view._selection_animation is not None

        model.set_items([_item(10, "Fresh Row")])
        qapp.processEvents()

        assert view._selection_animation is None
        assert view.selection_progress(0) == 1.0
        assert view.selection_progress(1) == 1.0
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_selected_card_paint_follows_progress_and_palette(qapp, theme: str) -> None:
    set_active_theme(theme)
    palette = card_palette(theme)
    model = LibraryListModel()
    model.set_items([_item(1, "Alpha Quest")])
    widget = _FixedProgressView()
    delegate = LibraryCardDelegate(widget)
    try:
        index = model.index(0, 0)
        widget.progress = 1.0
        landed = _render_card(delegate, widget, index, selected=True)
        widget.progress = 0.5
        halfway = _render_card(delegate, widget, index, selected=True)
        widget.progress = 0.0
        resting = _render_card(delegate, widget, index, selected=True)

        assert _diff_pixels(halfway, landed) > 0
        assert _diff_pixels(resting, landed) > 0

        bar = QColor(palette["selected_bg"])
        paper = QColor(palette["card_bg"])
        # RV-13: selection keeps the card on paper; a 4 px signal bar along
        # the bottom edge grows with the landing animation and the title band
        # never fills yellow.
        assert landed.pixelColor(10, 140) == paper
        assert landed.pixelColor(10, 160) == paper
        assert halfway.pixelColor(10, 140) == paper
        assert halfway.pixelColor(10, 160) == paper
        assert resting.pixelColor(10, 160) == paper
        # The placeholder cover does not invert into ink either.
        assert landed.pixelColor(20, 60) == QColor(palette["cover_bg"])
        # Bottom signal bar: present when landed / halfway, zero-width at rest.
        bar_y = CELL_HEIGHT - 6
        assert landed.pixelColor(30, bar_y) == bar
        assert halfway.pixelColor(30, bar_y) == bar
        assert halfway.pixelColor(180, bar_y) == paper
        assert landed.pixelColor(180, bar_y) == bar
        assert resting.pixelColor(30, bar_y) == paper
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_badges_use_ink_labels_and_signal_when_selected(
    qapp, grid, theme: str, tmp_path: Path
) -> None:
    view, model, delegate = grid
    set_active_theme(theme)
    palette = card_palette(theme)
    cover_path = tmp_path / "cover.png"
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    assert image.save(str(cover_path))
    item = replace(_item(1, "Alpha Quest"), cover_path=str(cover_path), badges=("专题",))
    model.set_items([item])
    delegate.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    index = model.index(0, 0)
    # Covers load off the GUI thread; paint the placeholder once to request it.
    _render_card(delegate, view, index)
    _wait_until(qapp, lambda: delegate._cover_pixmap(str(cover_path), QSize(228, 114)) is not None)
    normal = _render_card(delegate, view, index)
    selected = _render_card(delegate, view, index, selected=True)
    # Badges are ink labels with light text by default. Selection turns only
    # their fills signal with ink text. Real cover art is not covered by a
    # duplicate category caption; the standard meta line already carries it.
    assert normal.pixelColor(16, 15) == QColor(palette["title_selected"])
    assert selected.pixelColor(16, 15) == QColor(palette["selected_bg"])
    assert normal.pixelColor(16, 94) == QColor("#336699")
    assert selected.pixelColor(16, 94) == QColor("#336699")


def test_cover_pixmap_cache_avoids_repeated_decode_until_invalidated(
    qapp, grid, tmp_path: Path, monkeypatch
) -> None:
    _view, _model, delegate = grid
    delegate.thumbnails = PassThroughThumbnails()  # type: ignore[assignment]
    source = tmp_path / "cover.png"
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    assert image.save(str(source))
    calls: list[Path] = []
    real_decode = cover_loader.decode_cover_art

    def counting_decode(path, width, height, **kwargs):
        calls.append(Path(path))
        return real_decode(path, width, height, **kwargs)

    monkeypatch.setattr(cover_loader, "decode_cover_art", counting_decode)
    target = QSize(40, 30)
    assert delegate._cover_pixmap(str(source), target) is None
    _wait_until(qapp, lambda: delegate._cover_pixmap(str(source), target) is not None)
    first = delegate._cover_pixmap(str(source), target)
    second = delegate._cover_pixmap(str(source), target)
    assert first is not None and second is not None and not second.isNull()
    assert second.cacheKey() == first.cacheKey()
    assert calls == [source]

    # Replacing the artwork and invalidating the memory cache reloads it.
    replacement = QImage(80, 60, QImage.Format.Format_RGB32)
    replacement.fill(QColor("#996633"))
    assert replacement.save(str(source))
    delegate.invalidate_cover_cache()
    assert delegate._cover_pixmap(str(source), target) is None
    _wait_until(qapp, lambda: delegate._cover_pixmap(str(source), target) is not None)
    third = delegate._cover_pixmap(str(source), target)
    assert len(calls) == 2
    assert third is not None and not third.isNull()
    assert third.cacheKey() != second.cacheKey()


def test_paint_never_waits_for_slow_cover_decode(qapp, grid, tmp_path: Path) -> None:
    view, model, delegate = grid
    source = tmp_path / "slow-cover.png"
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    assert image.save(str(source))

    class SlowThumbnails:
        def get_or_create(self, _path):
            time.sleep(1.0)
            return source

    delegate.thumbnails = SlowThumbnails()  # type: ignore[assignment]
    model.set_items([replace(_item(1, "Slow Cover"), cover_path=str(source))])
    index = model.index(0, 0)
    started = time.monotonic()
    first = _render_card(delegate, view, index)
    elapsed = time.monotonic() - started
    # The worker is still sleeping; paint returned with the placeholder.
    assert elapsed < 0.4
    assert first.pixelColor(16, 94) != QColor("#336699")
    _wait_until(qapp, lambda: delegate._cover_pixmap(str(source), QSize(228, 114)) is not None)
    loaded = _render_card(delegate, view, index)
    assert loaded.pixelColor(16, 94) == QColor("#336699")


def test_mouse_wheel_uses_slow_pixel_step(qapp) -> None:
    model = LibraryListModel()
    model.set_items([_item(index + 1, f"Item {index + 1}") for index in range(80)])
    view = LibraryGridView()
    view.setModel(model)
    view.setViewMode(LibraryGridView.ViewMode.IconMode)
    view.setFlow(LibraryGridView.Flow.LeftToRight)
    view.setWrapping(True)
    view.setResizeMode(LibraryGridView.ResizeMode.Adjust)
    view.setVerticalScrollMode(LibraryGridView.ScrollMode.ScrollPerPixel)
    view.setGridSize(QSize(CELL_WIDTH, CELL_HEIGHT))
    view.resize(700, 360)
    view.show()
    qapp.processEvents()
    try:
        bar = view.verticalScrollBar()
        assert bar.maximum() > library_view.WHEEL_SCROLL_STEP
        bar.setValue(0)
        event = QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        view.wheelEvent(event)
        assert bar.value() == library_view.WHEEL_SCROLL_STEP
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()
