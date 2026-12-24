"""Comic options menu builder extracted from ReaderComicViewMixin (N-19)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QAction, QActionGroup

from .endfield_menu import EndfieldMenu

if TYPE_CHECKING:
    from .reader_comic_view import ReaderComicViewMixin


def build_comic_options_menu(owner: ReaderComicViewMixin) -> EndfieldMenu:
    menu = EndfieldMenu(owner)
    menu.setObjectName("comicOptionsMenu")
    webtoon_locked = bool(owner._comic_webtoon)
    fixed_reason = owner._t("reader.comic.webtoon_fixed_tooltip") if webtoon_locked else ""
    direction_group = QActionGroup(menu)
    direction_group.setExclusive(True)
    menu.add_header(owner._t("reader.comic.section_direction"))
    for value, key in (
        ("ltr", "reader.comic.direction_ltr"),
        ("rtl", "reader.comic.direction_rtl"),
    ):
        action = QAction(owner._t(key), menu)
        action.setCheckable(True)
        action.setChecked(owner._comic_direction == value)
        action.setData(("direction", value))
        action.setEnabled(not webtoon_locked)
        if webtoon_locked:
            action.setToolTip(fixed_reason)
            action.setStatusTip(fixed_reason)
        action.triggered.connect(
            lambda _checked=False, option=value: owner._set_comic_direction(option)
        )
        direction_group.addAction(action)
        menu.addAction(action)

    layout_group = QActionGroup(menu)
    layout_group.setExclusive(True)
    menu.add_header(owner._t("reader.comic.section_layout"))
    for value, key in (
        ("single", "reader.comic.layout_single"),
        ("double", "reader.comic.layout_double"),
        ("manga_double", "reader.comic.layout_manga_double"),
    ):
        action = QAction(owner._t(key), menu)
        action.setCheckable(True)
        action.setChecked(owner._comic_layout == value)
        action.setData(("layout", value))
        action.setEnabled(not webtoon_locked)
        if webtoon_locked:
            action.setToolTip(fixed_reason)
            action.setStatusTip(fixed_reason)
        action.triggered.connect(
            lambda _checked=False, option=value: owner._set_comic_layout(option)
        )
        layout_group.addAction(action)
        menu.addAction(action)

    fit_group = QActionGroup(menu)
    fit_group.setExclusive(True)
    menu.add_header(owner._t("reader.comic.section_fit"))
    for value, key in (
        ("height", "reader.comic.fit_height"),
        ("width", "reader.comic.fit_width"),
        ("original", "reader.comic.fit_original"),
    ):
        action = QAction(owner._t(key), menu)
        action.setCheckable(True)
        action.setChecked(owner._comic_fit == value)
        action.setData(("fit", value))
        action.triggered.connect(lambda _checked=False, option=value: owner._set_comic_fit(option))
        fit_group.addAction(action)
        menu.addAction(action)

    menu.add_header(owner._t("reader.comic.section_mode"))
    webtoon_action = QAction(owner._t("reader.comic.webtoon"), menu)
    webtoon_action.setCheckable(True)
    webtoon_action.setChecked(owner._comic_webtoon)
    webtoon_action.setData(("webtoon", owner._comic_webtoon))
    webtoon_action.triggered.connect(lambda checked=False: owner._set_comic_webtoon(bool(checked)))
    menu.addAction(webtoon_action)
    return menu
