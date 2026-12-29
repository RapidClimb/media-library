"""Offscreen UI tests for N-03 comic reader profile memory (series / item overrides)."""

from __future__ import annotations

import json
import time
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image

from media_library.app import bootstrap
from media_library.reader_profiles import ReaderProfileService
from media_library.ui.reader_dialog import ReaderDialog

# --------------------------------------------------------------------- helpers


def _context(tmp_path: Path, name: str = "profiles-home"):
    return bootstrap(tmp_path / name, console_log=False)


def _image_bytes(color: tuple[int, int, int], size: tuple[int, int] = (800, 1200)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_cbz(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    colors = ((200, 30, 30), (30, 200, 30), (30, 30, 200))
    with zipfile.ZipFile(path, "w") as archive:
        for index, color in enumerate(colors):
            archive.writestr(f"page{index + 1}.png", _image_bytes(color))
    return path


def _volume(context, home: Path, folder: str, filename: str = "01.cbz"):
    """Create one folder item with a comic inside and scan it into the library."""
    path = _write_cbz(home / "图片" / folder / filename)
    context.library.scan(["images"])
    items = context.library.list_items("images")
    item = next(entry for entry in items if entry.name == folder)
    return item, path


def _show(
    context, item, path: Path, relative: str, qapp, *, width: int = 1100, height: int = 800
) -> ReaderDialog:
    dialog = ReaderDialog(context, path, item_id=item.id, relative_path=relative)
    dialog.resize(width, height)
    dialog.show()
    qapp.processEvents()
    _wait_reader_loaded(dialog, qapp)
    if not dialog._comic_webtoon:
        _wait_comic_loaded(dialog, qapp)
    return dialog


def _show_path(context, path: Path, qapp, *, width: int = 1100, height: int = 800) -> ReaderDialog:
    dialog = ReaderDialog(context, path)
    dialog.resize(width, height)
    dialog.show()
    qapp.processEvents()
    _wait_reader_loaded(dialog, qapp)
    _wait_comic_loaded(dialog, qapp)
    return dialog


def _wait_reader_loaded(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while dialog.is_loading and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.004)
    qapp.processEvents()
    assert dialog.is_loading is False, "reader dialog did not finish loading"


def _dispose(dialog: ReaderDialog, qapp) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def _wait_comic_loaded(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    last_size: tuple[int, int] | None = None
    stable = 0
    while time.monotonic() < deadline:
        qapp.processEvents()
        ready = (
            dialog._comic_page_token is None
            and dialog._comic_scale_token is None
            and dialog._comic_scale_target is None
            and (
                dialog._page_pixmap is not None
                or dialog._page_load_error is not None
                or dialog._message_kind == "error"
            )
        )
        if ready and dialog.is_comic:
            size = (dialog._page_label.width(), dialog._page_label.height())
            if size == last_size:
                stable += 1
                if stable >= 3:
                    return
            else:
                last_size = size
                stable = 0
        elif ready:
            for _ in range(4):
                qapp.processEvents()
            if dialog._comic_page_token is None and dialog._comic_scale_token is None:
                return
        time.sleep(0.004)
    raise AssertionError("comic page did not finish decoding")


def _wait_webtoon_ready(dialog: ReaderDialog, qapp, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._comic_webtoon_layout_ready and dialog._comic_webtoon_page_sizes:
            for _ in range(3):
                qapp.processEvents()
            return
        time.sleep(0.004)
    raise AssertionError("webtoon layout did not become ready")


def _wait_webtoon_page(dialog: ReaderDialog, qapp, index: int, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if (
            dialog._comic_webtoon_layout_ready
            and index in dialog._comic_webtoon_view.loaded_indices()
            and index not in dialog._comic_webtoon_pending
        ):
            for _ in range(3):
                qapp.processEvents()
            return
        time.sleep(0.004)
    raise AssertionError(f"webtoon page {index} did not finish decoding")


def _menu(dialog: ReaderDialog, qapp=None):
    menu = dialog._build_comic_options_menu()
    actions = {action.data(): action for action in menu.actions() if action.data() is not None}
    if qapp is not None:
        qapp.processEvents()
    return menu, actions


def _close_menu(menu, qapp) -> None:
    menu.close()
    menu.deleteLater()
    qapp.processEvents()


def _profile_rows(context) -> list[tuple[int | None, str | None, str]]:
    with context.database.connection() as connection:
        rows = connection.execute(
            "SELECT item_id, series_key, profile_json FROM reader_profiles ORDER BY id"
        ).fetchall()
    return [(row["item_id"], row["series_key"], row["profile_json"]) for row in rows]


def _profile_dicts(context) -> list[tuple[int | None, str | None, dict]]:
    return [(item_id, key, json.loads(raw)) for item_id, key, raw in _profile_rows(context)]


# --------------------------------------------------------------------- series memory


def test_series_write_back_is_inherited_by_siblings_and_keeps_global_default(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "某作品 第1卷")
    second, second_path = _volume(context, home, "某作品 第2卷")
    other, other_path = _volume(context, home, "别的作品 第1卷")

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    menus = []
    try:
        assert (dialog._comic_direction, dialog._comic_layout) == ("ltr", "single")
        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        actions[("direction", "rtl")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert dialog._comic_direction == "rtl"
        assert dialog._comic_hint_label.text() == "← / → 翻页（右 → 左）/ Esc 关闭"

        assert _profile_dicts(context) == [(None, "某作品", {"direction": "rtl"})]
        assert context.settings_store.load().reader_comic_direction == "ltr"
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        _dispose(dialog, qapp)

    sibling = _show(context, second, second_path, "01.cbz", qapp)
    try:
        assert sibling._comic_direction == "rtl"
        assert sibling._comic_hint_label.text() == "← / → 翻页（右 → 左）/ Esc 关闭"
        # A change on the sibling joins the same series row instead of a new one.
        menu, actions = _menu(sibling, qapp)
        try:
            actions[("layout", "double")].trigger()
            qapp.processEvents()
            _wait_comic_loaded(sibling, qapp)
        finally:
            _close_menu(menu, qapp)
        assert _profile_dicts(context) == [
            (None, "某作品", {"direction": "rtl", "layout": "double"})
        ]
    finally:
        _dispose(sibling, qapp)

    unrelated = _show(context, other, other_path, "01.cbz", qapp)
    try:
        assert unrelated._comic_direction == "ltr"
        assert unrelated._comic_layout == "single"
    finally:
        _dispose(unrelated, qapp)

    reopened = _show(context, first, first_path, "01.cbz", qapp)
    try:
        assert reopened._comic_direction == "rtl"
        assert reopened._comic_layout == "double"
    finally:
        _dispose(reopened, qapp)


def test_item_only_toggle_and_existing_item_override_write_item_row(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "某作品 第1卷")
    second, second_path = _volume(context, home, "某作品 第2卷")

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    try:
        menu, actions = _menu(dialog, qapp)
        assert actions[("memory", "item_only")].isEnabled() is True
        assert actions[("memory", "item_only")].isChecked() is False
        actions[("memory", "item_only")].trigger()
        qapp.processEvents()
        assert dialog._item_only_scope is True
        assert actions[("memory", "item_only")].isChecked() is True

        menu2, actions2 = _menu(dialog, qapp)
        actions2[("memory", "item_only")].trigger()
        qapp.processEvents()
        assert dialog._item_only_scope is False
        _close_menu(menu, qapp)
        _close_menu(menu2, qapp)

        # Turn the session toggle on again and change layout: only this item remembers.
        menu3, actions3 = _menu(dialog, qapp)
        actions3[("memory", "item_only")].trigger()
        menu4, actions4 = _menu(dialog, qapp)
        actions4[("layout", "double")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        _close_menu(menu3, qapp)
        _close_menu(menu4, qapp)
        assert _profile_dicts(context) == [(first.id, None, {"layout": "double"})]
    finally:
        _dispose(dialog, qapp)

    sibling = _show(context, second, second_path, "01.cbz", qapp)
    try:
        assert sibling._comic_layout == "single"
        assert sibling._item_only_scope is False
    finally:
        _dispose(sibling, qapp)

    # Reopening the first item (toggle off again): changing layout updates the
    # existing item override in place, while fit joins the series row.
    reopened = _show(context, first, first_path, "01.cbz", qapp)
    menus = []
    try:
        assert reopened._comic_layout == "double"
        menu, actions = _menu(reopened, qapp)
        menus.append(menu)
        actions[("layout", "single")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(reopened, qapp)
        assert reopened._comic_layout == "single"
        assert _profile_dicts(context) == [(first.id, None, {"layout": "single"})]

        menu, actions = _menu(reopened, qapp)
        menus.append(menu)
        actions[("fit", "width")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(reopened, qapp)
        assert reopened._comic_fit == "width"
        assert _profile_dicts(context) == [
            (first.id, None, {"layout": "single"}),
            (None, "某作品", {"fit": "width"}),
        ]
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        _dispose(reopened, qapp)

    sibling_after = _show(context, second, second_path, "01.cbz", qapp)
    try:
        assert sibling_after._comic_fit == "width"
        assert sibling_after._comic_layout == "single"
    finally:
        _dispose(sibling_after, qapp)


def test_series_key_normalization_matches_full_width_and_case(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "Mob Psycho 第1卷")
    second, second_path = _volume(context, home, "ｍｏｂ ｐｓｙｃｈｏ 第2話")

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    try:
        menu, actions = _menu(dialog, qapp)
        actions[("direction", "rtl")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        _close_menu(menu, qapp)
        assert _profile_dicts(context) == [(None, "mob psycho", {"direction": "rtl"})]
    finally:
        _dispose(dialog, qapp)

    sibling = _show(context, second, second_path, "01.cbz", qapp)
    try:
        assert sibling._comic_direction == "rtl"
    finally:
        _dispose(sibling, qapp)


def test_webtoon_and_immersive_preferences_are_remembered_per_series(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "条漫作品 第1卷")
    second, second_path = _volume(context, home, "条漫作品 第2卷")

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    menus = []
    try:
        dialog._immersive_button.click()
        qapp.processEvents()
        assert dialog._comic_immersive is False
        assert _profile_dicts(context) == [(None, "条漫作品", {"immersive": False})]

        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        actions[("webtoon", False)].trigger()
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        assert dialog._comic_webtoon is True
        assert _profile_dicts(context) == [
            (None, "条漫作品", {"immersive": False, "webtoon": True})
        ]
        saved = context.settings_store.load()
        assert (saved.reader_comic_immersive, saved.reader_comic_webtoon) == (True, False)
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        _dispose(dialog, qapp)

    sibling = _show(context, second, second_path, "01.cbz", qapp)
    try:
        assert sibling._comic_immersive is False
        assert sibling._comic_webtoon is True
        _wait_webtoon_ready(sibling, qapp)
        _wait_webtoon_page(sibling, qapp, 0)
        assert sibling._stack.currentWidget() is sibling._comic_webtoon_view
    finally:
        _dispose(sibling, qapp)


# --------------------------------------------------------------------- clearing & global default


def test_clear_item_and_series_profiles_restore_upper_layers_and_refresh_view(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "某作品 第1卷")
    service = ReaderProfileService(context.database)
    service.write_preference(item_id=first.id, series_key="某作品", field="direction", value="rtl")
    service.write_preference(item_id=first.id, series_key="某作品", field="fit", value="width")
    service.write_preference(
        item_id=first.id, series_key="某作品", field="fit", value="original", item_only=True
    )

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    menus = []
    try:
        assert (dialog._comic_direction, dialog._comic_fit) == ("rtl", "original")
        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        assert actions[("memory", "clear_item")].isEnabled() is True
        assert actions[("memory", "clear_series")].isEnabled() is True
        actions[("memory", "clear_item")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert (dialog._comic_direction, dialog._comic_fit) == ("rtl", "width")
        assert _profile_dicts(context) == [(None, "某作品", {"direction": "rtl", "fit": "width"})]

        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        assert actions[("memory", "clear_item")].isEnabled() is False
        assert actions[("memory", "clear_series")].isEnabled() is True
        actions[("memory", "clear_series")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert (dialog._comic_direction, dialog._comic_fit) == ("ltr", "height")
        assert _profile_rows(context) == []

        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        assert actions[("memory", "clear_item")].isEnabled() is False
        assert actions[("memory", "clear_series")].isEnabled() is False
        assert actions[("memory", "set_global")].isEnabled() is True
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        _dispose(dialog, qapp)


def test_set_global_default_writes_settings_without_touching_overrides(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    first, first_path = _volume(context, home, "某作品 第1卷")
    other, other_path = _volume(context, home, "别的作品 第1卷")
    service = ReaderProfileService(context.database)
    service.write_preference(item_id=first.id, series_key="某作品", field="direction", value="rtl")
    service.write_preference(
        item_id=first.id, series_key="某作品", field="fit", value="original", item_only=True
    )

    dialog = _show(context, first, first_path, "01.cbz", qapp)
    try:
        assert (dialog._comic_direction, dialog._comic_fit) == ("rtl", "original")
        menu, actions = _menu(dialog, qapp)
        actions[("memory", "set_global")].trigger()
        qapp.processEvents()
        _close_menu(menu, qapp)
        saved = context.settings_store.load()
        assert saved.reader_comic_direction == "rtl"
        assert saved.reader_comic_fit == "original"
        assert saved.reader_comic_layout == "single"
        assert saved.reader_comic_webtoon is False
        assert saved.reader_comic_immersive is True
        assert _profile_dicts(context) == [
            (None, "某作品", {"direction": "rtl"}),
            (first.id, None, {"fit": "original"}),
        ]
    finally:
        _dispose(dialog, qapp)

    unrelated = _show(context, other, other_path, "01.cbz", qapp)
    try:
        assert unrelated._comic_direction == "rtl"
        assert unrelated._comic_fit == "original"
    finally:
        _dispose(unrelated, qapp)


# --------------------------------------------------------------------- session-only & corrupt rows


def test_path_only_dialog_is_session_only_and_disables_memory_actions(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    path = _write_cbz(tmp_path / "standalone.cbz")
    dialog = _show_path(context, path, qapp)
    try:
        menu, actions = _menu(dialog, qapp)
        assert actions[("memory", "item_only")].isEnabled() is False
        assert actions[("memory", "clear_item")].isEnabled() is False
        assert actions[("memory", "clear_series")].isEnabled() is False
        assert actions[("memory", "set_global")].isEnabled() is True
        actions[("direction", "rtl")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        _close_menu(menu, qapp)
        assert dialog._comic_direction == "rtl"
        assert context.settings_store.load().reader_comic_direction == "ltr"
        assert _profile_rows(context) == []
    finally:
        _dispose(dialog, qapp)

    reopened = _show_path(context, path, qapp)
    try:
        assert reopened._comic_direction == "ltr"
    finally:
        _dispose(reopened, qapp)


def test_corrupt_profile_row_falls_back_to_defaults_and_can_be_cleared(
    qapp, tmp_path: Path
) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    item, path = _volume(context, home, "坏配置 第1卷")
    with context.database.connection() as connection:
        connection.execute(
            "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
            "VALUES (?, NULL, 'not json', 'now')",
            (item.id,),
        )
        connection.commit()

    dialog = _show(context, item, path, "01.cbz", qapp)
    menus = []
    try:
        assert (dialog._comic_direction, dialog._comic_layout, dialog._comic_webtoon) == (
            "ltr",
            "single",
            False,
        )
        menu, actions = _menu(dialog, qapp)
        menus.append(menu)
        assert actions[("memory", "clear_item")].isEnabled() is True
        actions[("memory", "clear_item")].trigger()
        qapp.processEvents()
        _wait_comic_loaded(dialog, qapp)
        assert _profile_rows(context) == []
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        _dispose(dialog, qapp)


# --------------------------------------------------------------------- localization


def test_memory_menu_localizes_in_three_languages(qapp, tmp_path: Path) -> None:
    context = _context(tmp_path)
    home = tmp_path / "profiles-home"
    item, path = _volume(context, home, "菜单 第1卷")
    dialog = _show(context, item, path, "01.cbz", qapp)
    keys = (
        "reader.comic.section_memory",
        "reader.comic.item_only",
        "reader.comic.clear_item_profile",
        "reader.comic.clear_series_profile",
        "reader.comic.set_global_default",
    )
    menus = []
    try:
        for language in ("zh_CN", "en", "ja"):
            context.translator.set_language(language)
            dialog._t = context.translator.tr
            menu, actions = _menu(dialog, qapp)
            menus.append(menu)
            labels = [action.text() for action in menu.actions()]
            for key in keys:
                assert context.translator.tr(key) in labels
            for data_key in (
                ("memory", "item_only"),
                ("memory", "clear_item"),
                ("memory", "clear_series"),
                ("memory", "set_global"),
            ):
                assert data_key in actions
    finally:
        for menu in menus:
            _close_menu(menu, qapp)
        context.translator.set_language("zh_CN")
        _dispose(dialog, qapp)
