"""N-09: search result preview pane, keyword cycles and responsive layout."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt

from media_library.app import bootstrap
from media_library.text_index import TextHit
from media_library.ui.endfield_polish import polish_endfield
from media_library.ui.fulltext_search_dialog import FullTextSearchDialog
from media_library.ui.search_preview import PreviewData, SearchPreviewPane, keyword_ranges


def _hit(
    *,
    item_id: int = 1,
    snippet: str = "Lantern light over the harbor; lantern 星灯 glows at night.",
    source_kind: str = "txt",
    relative_path: str = "story.txt",
) -> TextHit:
    return TextHit(
        item_id=item_id,
        source_kind=source_kind,
        relative_path=relative_path,
        chunk_index=0,
        snippet=snippet,
        chunk_offset=0,
        match_offset=0,
    )


def _reset_results(dialog: FullTextSearchDialog) -> None:
    dialog._list.clear()
    dialog._row_entries.clear()
    for key in dialog.result_counts:
        dialog.result_counts[key] = 0


def _item(tmp_path: Path, *, item_id: int = 1, name: str = "Lantern Notes") -> SimpleNamespace:
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(
        id=item_id,
        effective_title=name,
        category="anime",
        size_bytes=2048,
        full_path=str(folder),
        relative_path=name,
        kind="folder",
        availability="available",
    )


def test_keyword_ranges_mixed_case_cjk_and_overlap() -> None:
    text = "Lantern light: LANTERN 星灯闪烁, 星灯 and lantern."
    ranges = keyword_ranges(text, "lantern 星灯")
    assert [text[start:end] for start, end in ranges] == [
        "Lantern",
        "LANTERN",
        "星灯",
        "星灯",
        "lantern",
    ]
    assert keyword_ranges(text, "missing 词语") == []
    assert keyword_ranges(text, "   ") == []
    assert keyword_ranges("", "lantern") == []
    # Duplicate tokens are highlighted once and overlapping tokens are merged.
    assert keyword_ranges("lan lantern", "lan LAN lantern") == [(0, 3), (4, 11)]


def test_preview_pane_highlight_cycle_actions_and_zero_matches(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    pane = SearchPreviewPane(context.translator.tr)
    pane.resize(360, 420)
    pane.show()
    qapp.processEvents()
    polish_endfield(pane)
    pane.apply_polish()
    try:
        snippet = "Lantern glows. 星灯闪烁. lantern again, and 星灯 remains."
        pane.set_result(
            PreviewData(
                kind="item",
                title="Lantern Notes",
                meta="TXT 正文 / 番剧 / 2.0 KB",
                path="D:/Library/Lantern Notes/story.txt",
                snippet=snippet,
                can_reveal=True,
                can_locate=True,
            ),
            "lantern 星灯",
        )
        qapp.processEvents()
        assert pane._snippet_view.toPlainText() == snippet
        assert pane.match_count == 4
        assert pane.current_match_number == 1
        assert pane._match_label.text() == context.translator.tr(
            "fulltext.preview.match", current=1, total=4
        )
        assert len(pane._snippet_view.extraSelections()) == 4
        assert pane._prev_button.isEnabled() and pane._next_button.isEnabled()
        assert pane._open_button.isEnabled()
        assert pane._reveal_button.isEnabled()
        assert pane._locate_button.isEnabled()

        pane.previous_match()
        assert pane.current_match_number == 4
        pane.next_match()
        assert pane.current_match_number == 1
        pane.next_match()
        assert pane.current_match_number == 2
        assert pane._match_label.text() == context.translator.tr(
            "fulltext.preview.match", current=2, total=4
        )

        emitted: list[str] = []
        pane.action_requested.connect(emitted.append)
        pane._open_button.click()
        pane._reveal_button.click()
        pane._locate_button.click()
        assert emitted == ["open", "reveal", "locate"]

        # Metadata-only / collection-like rows: no keyword match, actions explain why disabled.
        pane.set_result(
            PreviewData(
                kind="item",
                title="Notes",
                meta="番剧 / 2.0 KB",
                path="D:/Library/Notes",
                snippet="No query terms in this metadata row.",
                can_reveal=False,
                can_locate=False,
            ),
            "lantern",
        )
        qapp.processEvents()
        assert pane.match_count == 0
        assert pane.current_match_number == 0
        assert pane._match_label.text() == context.translator.tr("fulltext.preview.no_matches")
        assert pane._snippet_view.extraSelections() == []
        assert not pane._prev_button.isEnabled()
        assert not pane._next_button.isEnabled()
        assert pane._prev_button.toolTip() == context.translator.tr("fulltext.preview.no_matches")
        assert not pane._reveal_button.isEnabled()
        assert pane._reveal_button.toolTip() == context.translator.tr(
            "fulltext.preview.reveal_unavailable"
        )
        assert not pane._locate_button.isEnabled()
        assert pane._locate_button.toolTip() == context.translator.tr(
            "fulltext.preview.locate_unavailable"
        )

        pane.set_result(None, "")
        qapp.processEvents()
        assert pane._title_label.text() == context.translator.tr("fulltext.preview.empty")
        assert not pane._open_button.isEnabled()
        assert pane._open_button.toolTip() == context.translator.tr("fulltext.preview.empty")
        assert pane._snippet_view.toPlainText() == ""
    finally:
        pane.close()
        pane.deleteLater()
        qapp.processEvents()


def test_search_dialog_preview_builds_hit_and_supports_preview_actions(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    item = _item(tmp_path)
    hit = _hit(snippet="Lantern glows; 星灯 shines; another LANTERN and 星灯 here.")
    monkeypatch.setattr(context.library, "list_items", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        context.library, "get_items_by_ids", lambda ids: {item.id: item} if item.id in ids else {}
    )

    dialog = FullTextSearchDialog(context, None)
    try:
        dialog._finish_results("lantern 星灯", [hit])
        qapp.processEvents()
        assert dialog._list.count() == 1
        assert not dialog._body_splitter.isHidden()
        assert not dialog._preview_pane.isHidden()
        preview = dialog._preview_pane
        assert preview.data is not None
        assert preview.data.title == "Lantern Notes"
        assert context.translator.tr("nav.anime") in preview.data.meta
        assert "2.0 KB" in preview.data.meta
        assert preview.data.path == str(Path(item.full_path) / "story.txt")
        assert preview.match_count == 4
        assert preview._locate_button.isEnabled()
        assert preview._reveal_button.isEnabled()

        preview._next_button.click()
        assert preview.current_match_number == 2
        preview._prev_button.click()
        assert preview.current_match_number == 1

        preview._locate_button.click()
        qapp.processEvents()
        assert dialog.result() == int(dialog.DialogCode.Accepted)
        assert dialog.activated_action == "locate"
        assert dialog.activated_kind == "item"
        assert dialog.activated_id == item.id
        assert dialog.activated_hit == hit
        assert dialog.activated_query == "lantern 星灯"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    for action, expected in (("_open_button", "open_item"), ("_reveal_button", "reveal")):
        another = FullTextSearchDialog(context, None)
        try:
            another._finish_results("lantern 星灯", [hit])
            qapp.processEvents()
            getattr(another._preview_pane, action).click()
            qapp.processEvents()
            assert another.activated_action == expected
            assert another.activated_kind == "item"
            assert another.activated_id == item.id
        finally:
            another.close()
            another.deleteLater()
            qapp.processEvents()

    # Existing Enter / Open selected path is unchanged: a body hit still activates as "open".
    keyboard = FullTextSearchDialog(context, None)
    try:
        keyboard._finish_results("lantern 星灯", [hit])
        qapp.processEvents()
        keyboard._list.setCurrentRow(0)
        keyboard._open_selected()
        qapp.processEvents()
        assert keyboard.activated_action == "open"
        assert keyboard.activated_hit == hit
        assert keyboard.activated_query == "lantern 星灯"
    finally:
        keyboard.close()
        keyboard.deleteLater()
        qapp.processEvents()


def test_preview_handles_metadata_collections_corrupted_and_zero_results(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    item = _item(tmp_path, item_id=2, name="Only Metadata")
    metadata_hit = _hit(item_id=99, snippet="lantern body snippet", relative_path="subs.srt")
    monkeypatch.setattr(context.library, "list_items", lambda *args, **kwargs: [])

    def broken_details(_ids):
        raise RuntimeError("corrupted index row")

    monkeypatch.setattr(context.library, "get_items_by_ids", broken_details)
    dialog = FullTextSearchDialog(context, None)
    try:
        dialog._finish_results("lantern", [metadata_hit])
        qapp.processEvents()
        first = dialog._list.item(0)
        assert first is not None
        assert context.translator.tr("fulltext.untitled_item", id=99) in first.text()
        preview = dialog._preview_pane
        assert preview.data is not None
        assert preview.data.title == context.translator.tr("fulltext.untitled_item", id=99)
        assert preview.data.path == "subs.srt"
        assert preview.match_count == 1
        assert preview._locate_button.isEnabled()
        assert not preview._reveal_button.isEnabled()
        assert not preview._reveal_button.toolTip() == ""

        # No body hits: a metadata-only item still previews safely with locate disabled.
        monkeypatch.setattr(
            context.library,
            "list_items",
            lambda *args, **kwargs: [item],
        )
        _reset_results(dialog)
        dialog._finish_results("only", [])
        qapp.processEvents()
        assert dialog._list.count() == 1
        preview_data = dialog._preview_pane.data
        assert preview_data is not None
        assert preview_data.title == "Only Metadata"
        assert preview_data.snippet == context.translator.tr("fulltext.preview.metadata_only")
        assert not dialog._preview_pane._locate_button.isEnabled()
        assert dialog._preview_pane._reveal_button.isEnabled()

        # Collection and saved-filter rows preview their own labels and never reveal/locate.
        collection = context.collections.create_collection(
            "Lantern Atlas", "Stories about lantern harbors"
        )
        from media_library.filters import LibraryFilterState, SavedFilterService

        saved = SavedFilterService(context.database).save_filter(
            "Lantern favorites", LibraryFilterState()
        )
        monkeypatch.setattr(context.library, "list_items", lambda *args, **kwargs: [])
        _reset_results(dialog)
        dialog._finish_results("lantern", [])
        qapp.processEvents()
        kinds = [
            dialog._list.item(index).data(Qt.ItemDataRole.UserRole)[0]
            for index in range(dialog._list.count())
        ]
        assert "collection" in kinds and "filter" in kinds
        for index in range(dialog._list.count()):
            dialog._list.setCurrentRow(index)
            qapp.processEvents()
            pane = dialog._preview_pane
            assert pane.data is not None
            assert pane.data.kind in {"collection", "filter"}
            assert not pane._reveal_button.isEnabled()
            assert not pane._locate_button.isEnabled()
        assert dialog._list.count() >= 2

        # Zero results hide the preview pane completely.
        _reset_results(dialog)
        dialog._finish_results("nothing-matches-this", [])
        qapp.processEvents()
        assert dialog._list.count() == 0
        assert dialog._body_splitter.isHidden()
        assert dialog._preview_pane.data is None
        assert not dialog._empty_state.isHidden()
        del collection, saved
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_preview_responsive_drawer_toggle_and_layout_three_languages(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    from ui_layout_audit import audit_layout

    context = bootstrap(tmp_path / "home", console_log=False)
    item = _item(tmp_path, name="A Very Long Lantern Item Name For Audit")
    snippet = (
        "Lantern light drifts across a very long harbor passage while 星灯 remains bright. "
        "A second lantern and another 星灯 appear after a long clause to force wrapping. "
        + "Filler text repeats to keep the snippet long and scrollable. "
        * 5
    )
    hit = _hit(snippet=snippet)
    monkeypatch.setattr(context.library, "list_items", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        context.library, "get_items_by_ids", lambda ids: {item.id: item} if item.id in ids else {}
    )
    try:
        for language in ("zh_CN", "en", "ja"):
            context.translator.set_language(language)
            dialog = FullTextSearchDialog(context, None)
            try:
                dialog._finish_results("lantern 星灯", [hit])
                dialog.resize(1120, 680)
                dialog.show()
                qapp.processEvents()
                assert dialog._body_splitter.orientation() == Qt.Orientation.Horizontal
                assert dialog._preview_pane.width() >= 280
                findings = audit_layout(dialog)
                assert findings == [], [f"{language}: {finding}" for finding in findings]

                dialog.resize(720, 620)
                qapp.processEvents()
                assert dialog._body_splitter.orientation() == Qt.Orientation.Vertical
                assert dialog._list.height() >= 90
                assert dialog._preview_pane.height() >= 200
                assert dialog._preview_pane.width() >= dialog._list.width() - 8
                findings = audit_layout(dialog)
                assert findings == [], [f"{language}-narrow: {finding}" for finding in findings]

                dialog._preview_button.click()
                qapp.processEvents()
                assert dialog._preview_pane.isHidden()
                assert not dialog._list.isHidden()
                findings = audit_layout(dialog)
                assert findings == [], [f"{language}-collapsed: {finding}" for finding in findings]

                dialog._preview_button.click()
                qapp.processEvents()
                assert not dialog._preview_pane.isHidden()
                assert dialog._preview_pane.data is not None
                findings = audit_layout(dialog)
                assert findings == [], [f"{language}-restored: {finding}" for finding in findings]
            finally:
                dialog.close()
                dialog.deleteLater()
                qapp.processEvents()
    finally:
        context.translator.set_language("zh_CN")


def test_window_routes_preview_actions_and_reveals_folder(tmp_path: Path, monkeypatch) -> None:
    import media_library.ui.main_window_fulltext as fulltext_window
    from media_library.ui.main_window_fulltext import FullTextMixin

    hit = _hit()

    class FakeDialog:
        def __init__(self, action: str) -> None:
            self.activated_kind = "item"
            self.activated_id = 1
            self.activated_hit = hit
            self.activated_query = "lantern"
            self.activated_action = action

    monkeypatch.setattr(
        fulltext_window,
        "exec_and_release",
        lambda dialog: None,
    )
    calls: list[tuple[str, object]] = []

    def open_item(item_id: int) -> bool:
        calls.append(("open_item", item_id))
        return True

    def reveal(item_id: int) -> bool:
        calls.append(("reveal", item_id))
        return item_id == 1

    def open_hit(candidate: TextHit, query: str) -> bool:
        calls.append(("open_hit", (candidate, query)))
        return True

    fake_self = SimpleNamespace(
        _context=object(),
        open_item_by_id=open_item,
        _reveal_fulltext_item=reveal,
        _open_fulltext_hit=open_hit,
        _open_collections_workspace_tab=lambda *args, **kwargs: None,
        _load_saved_filter=lambda _id: None,
    )

    def route(action: str) -> None:
        calls.clear()
        monkeypatch.setattr(
            fulltext_window, "FullTextSearchDialog", lambda *args, **kwargs: FakeDialog(action)
        )
        FullTextMixin._open_fulltext_search(fake_self, initial_query="lantern")

    route("reveal")
    assert calls == [("reveal", 1)]
    route("open_item")
    assert calls == [("open_item", 1)]
    route("locate")
    assert calls == [("open_hit", (hit, "lantern"))]
    route("open")
    assert calls == [("open_hit", (hit, "lantern"))]

    # Reveal falls back to selecting the item when the folder no longer exists.
    monkeypatch.setattr(
        fulltext_window, "FullTextSearchDialog", lambda *args, **kwargs: FakeDialog("reveal")
    )
    fake_self._reveal_fulltext_item = lambda _item_id: False
    calls.clear()
    FullTextMixin._open_fulltext_search(fake_self, initial_query="lantern")
    assert calls == [("open_item", 1)]

    # Locate falls back to selecting the item when the hit cannot be opened.
    monkeypatch.setattr(
        fulltext_window, "FullTextSearchDialog", lambda *args, **kwargs: FakeDialog("locate")
    )
    fake_self._open_fulltext_hit = lambda _hit, _query: False
    calls.clear()
    FullTextMixin._open_fulltext_search(fake_self, initial_query="lantern")
    assert calls == [("open_item", 1)]

    opened: list[str] = []
    item = _item(tmp_path, item_id=5, name="Reveal Me")
    reveal_self = SimpleNamespace(_find_item_by_id=lambda item_id: item if item_id == 5 else None)
    monkeypatch.setattr(
        fulltext_window.QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toLocalFile()) or True,
    )
    assert FullTextMixin._reveal_fulltext_item(reveal_self, 5) is True
    assert len(opened) == 1
    assert Path(opened[0]) == Path(item.full_path)
    item.category = "bookmarks"
    assert FullTextMixin._reveal_fulltext_item(reveal_self, 5) is False
