from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionMenuItem,
    QWidget,
)

from media_library.app import bootstrap
from media_library.ui.endfield import token_color
from media_library.ui.endfield_style import EndfieldStyle
from media_library.ui.endfield_widgets import ChamferButton, TelemetryBar
from media_library.ui.library_view import (
    CELL_HEIGHT,
    GRID_SCROLL_RESERVE,
    LibraryCardDelegate,
    fit_grid_size,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.theme import active_theme


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _make_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    _write(home / "游戏" / "Alpha.exe", 10)
    _write(home / "音声" / "Track.mp3", 20)
    _write(home / "音声" / "Second.mp3", 30)
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    return window, context


def test_telemetry_strip_and_sidebar_counts_are_whole_library_totals(qapp, tmp_path, wait_for_scan):
    window, context = _make_window(qapp, tmp_path, wait_for_scan)
    try:
        assert window._telemetry_bar.cells() == (
            ("媒体条目", "003"),
            ("可用", "003"),
            ("离线", "000"),
            ("缺失", "000"),
            ("总容量", "60 B"),
        )
        assert {key: button.nav_count() for key, button in window._nav_buttons.items()} == {
            "all": "3",
            "games": "1",
            "anime": "",
            "videos": "",
            "images": "",
            "voice": "2",
            "mixed": "",
            "inbox": "",
            "bookmarks": "",
        }
        assert window._catalog_stats.size_bytes == 60

        stats_calls: list[int] = []
        original_catalog_stats = context.library.catalog_stats

        def counting_stats():
            stats_calls.append(1)
            return original_catalog_stats()

        context.library.catalog_stats = counting_stats  # type: ignore[method-assign]

        # The strip describes the whole library, not the filtered result set.
        window._search_input.setText("no such title")
        qapp.processEvents()
        assert window._results_label.text() == "找到 0 个条目"
        assert window._telemetry_bar.cells()[0] == ("媒体条目", "003")
        assert window._nav_buttons["voice"].nav_count() == "2"
        # Typing a search query reuses cached totals instead of probing drives.
        assert stats_calls == []
        # Zero quantities are rendered muted by the painted strip.
        assert TelemetryBar._is_zero("000") is True
        assert TelemetryBar._is_zero("60 B") is False

        window._search_input.clear()
        window._nav_buttons["games"].click()
        qapp.processEvents()
        assert window._telemetry_bar.cells()[0] == ("媒体条目", "003")
        assert window._nav_buttons["games"].isChecked() is True

        # Bookmarks are counted for the sidebar but are not part of media stats.
        context.bookmarks.create_bookmark("https://example.org/notes", "Notes")
        window._refresh_catalog_stats()
        qapp.processEvents()
        assert window._nav_buttons["bookmarks"].nav_count() == "1"
        assert window._telemetry_bar.cells()[0] == ("媒体条目", "003")
        assert len(stats_calls) == 1

        assert window.set_language("en") is True
        qapp.processEvents()
        cells = window._telemetry_bar.cells()
        assert cells[0] == ("Media items", "003")
        assert cells[1] == ("Available", "003")
        assert cells[4] == ("Total size", "60 B")
        assert len(stats_calls) == 1
        window.set_language("zh_CN")
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_fit_grid_size_and_fluid_columns(qapp, tmp_path, wait_for_scan):
    assert fit_grid_size(440) == fit_grid_size(440, cell_height=CELL_HEIGHT)
    assert fit_grid_size(440).width() == 220
    assert fit_grid_size(760).width() == 253
    assert fit_grid_size(1240).width() == 248
    assert fit_grid_size(400).width() == 400
    assert fit_grid_size(1).width() == 1
    for available in (220, 400, 440, 600, 760, 1000, 1240, 1600):
        size = fit_grid_size(available)
        assert size.height() == CELL_HEIGHT
        assert size.width() >= min(available, 214)
        columns = max(1, int(available / 244 + 0.5))
        while columns > 1 and available // columns < 214:
            columns -= 1
        assert size.width() == available // columns
        assert size.width() * columns <= available

    window, _context = _make_window(qapp, tmp_path / "window", wait_for_scan)
    try:
        view = window._list_view
        delegate = window._delegate
        assert isinstance(delegate, LibraryCardDelegate)
        window.resize(1440, 900)
        for _ in range(3):
            qapp.processEvents()
        wide = view.gridSize().width()
        assert delegate._cell_width == wide
        assert wide * 3 <= view.width() - GRID_SCROLL_RESERVE

        window.resize(1120, 800)
        for _ in range(3):
            qapp.processEvents()
        narrow = view.gridSize().width()
        assert delegate._cell_width == narrow
        assert narrow * 2 <= view.width() - GRID_SCROLL_RESERVE
        assert narrow * 3 > view.width() - GRID_SCROLL_RESERVE
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_chamfer_button_focus_draws_inset_keyline(qapp):
    class FocusedButton(ChamferButton):
        # Offscreen windows cannot always be activated; paint the focus state
        # directly so the keyline geometry is still covered by a unit test.
        def hasFocus(self) -> bool:  # noqa: N802 - Qt override
            return True

    def render(button: ChamferButton) -> QImage:
        button.setObjectName("secondaryButton")
        button.resize(button.sizeHint())
        image = QImage(button.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        button.render(image)
        return image

    plain = render(ChamferButton("Focus"))
    focused = render(FocusedButton("Focus"))
    changed = 0
    for x in range(focused.width()):
        for y in range(focused.height()):
            if focused.pixelColor(x, y) != plain.pixelColor(x, y):
                changed += 1
    ring_pixels = sum(
        focused.pixelColor(x, 4) != plain.pixelColor(x, 4) for x in range(6, focused.width() - 6)
    )
    assert changed > 20
    assert ring_pixels > 20


def test_combo_label_is_painted_once_by_the_label_control(qapp):
    combo = QComboBox()
    combo.addItem("Sample combo text")
    style = EndfieldStyle()
    option = QStyleOptionComboBox()
    option.rect = QRect(0, 0, 180, 34)
    option.currentText = "A very long sample combo label that must stop before the arrow"
    option.state = QStyle.StateFlag.State_Enabled
    option.palette = combo.palette()
    ink = QColor(token_color("ink", active_theme()))

    frame = QImage(180, 34, QImage.Format.Format_ARGB32)
    frame.fill(0)
    painter = QPainter(frame)
    style.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option, painter, combo)
    painter.end()
    text_zone = [(x, y) for x in range(8, 120) for y in range(6, 28)]
    # CC_ComboBox paints only the frame/arrow; it must not paint the label.
    assert sum(frame.pixelColor(x, y) == ink for x, y in text_zone) == 0

    label = QImage(180, 34, QImage.Format.Format_ARGB32)
    label.fill(0)
    option.rect = QRect(0, 0, 150, 34)
    painter = QPainter(label)
    style.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option, painter, combo)
    painter.end()
    edit_rect = style.subControlRect(
        QStyle.ComplexControl.CC_ComboBox,
        option,
        QStyle.SubControl.SC_ComboBoxEditField,
        combo,
    )
    assert edit_rect.width() < option.rect.width()
    assert sum(label.pixelColor(x, y) == ink for x, y in text_zone) > 10
    # Nothing may leak past the edit field into the arrow column.
    for x in range(label.width()):
        for y in range(label.height()):
            if not edit_rect.contains(x, y):
                assert label.pixelColor(x, y).alpha() == 0


def test_forced_dark_theme_and_button_mnemonics_resolve_for_children(qapp):
    from media_library.ui.paint_kit import button_text, widget_theme

    holder = QWidget()
    holder.setProperty("endfieldTheme", "dark")
    child = QWidget(holder)
    assert widget_theme(child) == "dark"
    holder.setProperty("endfieldTheme", "default")
    assert widget_theme(child) == "default"

    # QMessageBox delivers "&Yes" / "是(&Y)" style mnemonics to the style.
    assert button_text("&Yes") == "Yes"
    assert button_text("是(&Y)") == "是(Y)"
    assert button_text("R&&D") == "R&D"
    assert button_text("Save && Exit") == "Save & Exit"


def test_cjk_text_metrics_prevent_radio_and_checkbox_clipping(qapp):
    from PySide6.QtWidgets import QRadioButton, QStyleOptionButton

    from media_library.ui.paint_kit import elide, text_width, ui_font

    font = ui_font(12, 400)
    # Saira-first fallback metrics under-report CJK glyph widths; the shared
    # helper must still reserve enough room for four Chinese characters.
    assert text_width("任一满足", font) >= 48
    elided = elide("这是一个很长的中文标签名称", font, 72)
    assert elided.endswith("…")
    assert text_width(elided, font) <= 72
    assert elide("短标签", font, 100) == "短标签"

    radio = QRadioButton("任一满足")
    radio.setFont(font)
    option = QStyleOptionButton()
    option.text = "任一满足"
    size = EndfieldStyle().sizeFromContents(
        QStyle.ContentsType.CT_RadioButton, option, QSize(20, 20), radio
    )
    assert size.width() >= 16 + 6 + 48
    assert size.height() >= 24


def test_cjk_middle_elision_keeps_both_ends_within_width(qapp):
    from media_library.ui.paint_kit import elide_middle, text_width, ui_font

    font = ui_font(14, 700)
    text = (
        "非常长的中文目录名称/第二层同样很长的中文子目录/"
        "第三层也是很长很长的中文目录/最终图片文件名.png"
    )
    elided = elide_middle(text, font, 300)
    assert elided != text
    assert "…" in elided
    assert elided.startswith("非常")
    assert elided.endswith("最终图片文件名.png")
    assert text_width(elided, font) <= 300
    assert elide_middle("短标签", font, 300) == "短标签"
    assert elide_middle(text, font, 0) == ""


def test_menu_and_combo_popup_items_use_endfield_menu_metrics(qapp):
    """EndfieldMenu rows have explicit compact metrics; combo popups stay compact.

    Stage 6 paints and sizes QMenu rows through EndfieldStyle (34 px rows,
    reserved shortcut width, 30 px group headings), while QComboBox popups
    still size their rows through the base style and must not receive the
    caller's 640x480 placeholder hint.
    """
    style = EndfieldStyle()
    option = QStyleOptionMenuItem()
    option.text = "最近加入"
    item_size = style.sizeFromContents(
        QStyle.ContentsType.CT_MenuItem, option, QSize(640, 480), None
    )
    assert item_size == QSize(196, 34)
    assert item_size.width() < 640
    assert item_size.height() < 100

    with_shortcut = QStyleOptionMenuItem()
    with_shortcut.text = "打开所在文件夹\tCtrl+Shift+O"
    shortcut_size = style.sizeFromContents(
        QStyle.ContentsType.CT_MenuItem, with_shortcut, QSize(640, 480), None
    )
    assert shortcut_size.height() == 34
    assert shortcut_size.width() > item_size.width()
    assert shortcut_size.width() < 400

    heading = QStyleOptionMenuItem()
    heading.menuItemType = QStyleOptionMenuItem.MenuItemType.Separator
    heading.text = "馆藏操作"
    heading_size = style.sizeFromContents(
        QStyle.ContentsType.CT_MenuItem, heading, QSize(640, 480), None
    )
    assert heading_size.height() == 30
    assert heading_size.width() < 640

    combo = QComboBox()
    combo.addItems(["默认", "最近加入", "评分最高", "标题"])
    combo.resize(160, 34)
    combo.show()
    qapp.processEvents()
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=combo.rect().center())
        qapp.processEvents()
        view = combo.view()
        assert view.isVisible() is True
        rects = [view.visualRect(view.model().index(row, 0)) for row in range(combo.count())]
        assert all(0 < rect.height() <= 60 for rect in rects)
        assert view.window().height() < 400
        combo.hidePopup()
    finally:
        combo.close()
        combo.deleteLater()
        qapp.processEvents()


def test_message_box_standard_buttons_show_their_whole_label(qapp):
    """QMessageBox uses plain QPushButtons sized by EndfieldStyle.

    The painted push-button font is ui_font(13, ...) and the label keeps a
    12 px horizontal margin.  Sizing from the application's 10 pt font alone
    left Yes/No/OK buttons at ~25-35 px, so their labels elided to an
    unreadable ellipsis.
    """
    from PySide6.QtWidgets import QMessageBox

    from media_library.ui.paint_kit import button_text, text_width, ui_font

    box = QMessageBox(
        QMessageBox.Icon.Question,
        "导出脱敏诊断包",
        "将生成诊断包，是否导出？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    box.show()
    qapp.processEvents()
    try:
        buttons = box.buttons()
        assert len(buttons) == 2
        painted = ui_font(13, 600)
        for button in buttons:
            label = button_text(button.text())
            assert label in {"Yes", "No"}
            assert text_width(label, painted) <= button.width() - 12
            assert button.height() >= 34
    finally:
        box.close()
        box.deleteLater()
        qapp.processEvents()
