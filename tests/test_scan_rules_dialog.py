"""Tests for the per-root scan rules editor (v1.17.0)."""

from __future__ import annotations

from pathlib import Path

from media_library.app import bootstrap
from media_library.ui.roots_dialog import RootsDialog
from media_library.ui.scan_rules_dialog import ScanRulesDialog


def _make_root(context, tmp_path: Path):
    library_dir = tmp_path / "library"
    (library_dir / "Keep Me").mkdir(parents=True)
    (library_dir / "Secret").mkdir()
    (library_dir / "junk.url").write_text("[InternetShortcut]\n", encoding="utf-8")
    root = context.library.add_root("anime", library_dir)
    return root, library_dir


def test_scan_rules_dialog_loads_validates_and_saves_preserving_import(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    root, library_dir = _make_root(context, tmp_path)
    context.library.set_scan_rules(
        root.id,
        {
            "ignore_names": ["Readme"],
            "ignore_extensions": ["nfo"],
            "import": {"category": "anime", "depth": 2, "nested": {"a": 1}},
        },
    )
    dialog = ScanRulesDialog(context.library, context.translator, root.id)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.changed is False
        assert dialog.saved_rules is None
        assert dialog._names_list.count() == 1
        assert dialog._names_list.item(0).text() == "Readme"
        assert dialog._extensions_list.item(0).text() == "nfo"
        assert dialog._import_block.isHidden() is False
        assert "depth: 2" in dialog._import_value.text()
        assert dialog._category_value.text() == context.translator.tr("nav.anime")
        assert str(library_dir) in dialog._path_value.text()
        assert dialog._path_value.toolTip() == str(library_dir)

        dialog._names_input.setText("  Notes  ")
        dialog._names_input.returnPressed.emit()
        assert [dialog._names_list.item(i).text() for i in range(2)] == ["Notes", "Readme"]

        dialog._names_input.setText("readme")
        dialog._names_add_button.click()
        assert dialog._status_label.text() == context.translator.tr("settings.scan_rules.duplicate")
        assert dialog._names_list.count() == 2

        dialog._names_input.setText("bad/name")
        dialog._names_input.returnPressed.emit()
        assert dialog._status_label.text() == context.translator.tr(
            "settings.scan_rules.error_name"
        )

        dialog._extensions_input.setText(".URL")
        dialog._extensions_input.returnPressed.emit()
        assert [
            dialog._extensions_list.item(i).text() for i in range(dialog._extensions_list.count())
        ] == ["nfo", "url"]

        dialog._extensions_input.setText("bad/ext")
        dialog._extensions_input.returnPressed.emit()
        assert dialog._status_label.text() == context.translator.tr(
            "settings.scan_rules.error_extension"
        )

        dialog._save_rules()
        qapp.processEvents()
        assert dialog.changed is True
        assert dialog.saved_rules is not None
        assert dialog._status_label.text() == context.translator.tr("settings.scan_rules.saved")
        stored = context.library.get_scan_rules(root.id)
        assert stored.ignore_names == ("Notes", "Readme")
        assert stored.ignore_extensions == ("nfo", "url")
        assert stored.extra["import"] == {"category": "anime", "depth": 2, "nested": {"a": 1}}
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_scan_rules_dialog_reset_and_actual_scan_effect(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    root, _library_dir = _make_root(context, tmp_path)
    context.library.set_scan_rules(
        root.id,
        {
            "ignore_names": ["Secret"],
            "ignore_extensions": ["url"],
            "import": {"category": "anime", "depth": 1},
        },
    )
    dialog = ScanRulesDialog(context.library, context.translator, root.id)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._names_list.count() == 1
        assert dialog._extensions_list.count() == 1
        dialog._extensions_list.setCurrentRow(0)
        dialog._extensions_remove_button.click()
        assert dialog._extensions_list.count() == 0
        assert dialog._extensions_empty.isHidden() is False
        assert dialog._extensions_list.isHidden() is True
        dialog._save_rules()
        stored = context.library.get_scan_rules(root.id)
        assert stored.ignore_names == ("Secret",)
        assert stored.ignore_extensions == ()

        context.library.scan(root_ids=[root.id])
        names = {item.name for item in context.library.list_items("all") if item.root_id == root.id}
        assert names == {"Keep Me", "junk.url"}

        dialog._reset_rules()
        qapp.processEvents()
        assert dialog.changed is True
        assert dialog._status_label.text() == context.translator.tr(
            "settings.scan_rules.reset_done"
        )
        stored = context.library.get_scan_rules(root.id)
        assert stored.ignore_names == ()
        assert stored.ignore_extensions == ()
        assert stored.extra["import"] == {"category": "anime", "depth": 1}

        context.library.scan(root_ids=[root.id])
        names = {item.name for item in context.library.list_items("all") if item.root_id == root.id}
        assert names == {"Keep Me", "Secret", "junk.url"}
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_roots_dialog_opens_scan_rules_and_tracks_rules_changed(
    qapp, tmp_path: Path, monkeypatch
) -> None:
    import media_library.ui.roots_dialog as roots_module

    context = bootstrap(tmp_path / "home", console_log=False)
    root, _library_dir = _make_root(context, tmp_path)
    calls: list[tuple[int, int]] = []

    class FakeScanRulesDialog:
        changed = True

        def __init__(self, service, translator, root_id, parent=None) -> None:
            calls.append((root_id, parent.id() if hasattr(parent, "id") else 0))

    monkeypatch.setattr(roots_module, "ScanRulesDialog", FakeScanRulesDialog)
    monkeypatch.setattr(roots_module, "exec_and_release", lambda dialog: None)
    dialog = RootsDialog(context.library, context.translator, initial_category="anime")
    try:
        dialog.show()
        qapp.processEvents()
        dialog._roots_list.setCurrentRow(0)
        assert dialog._rules_button.isEnabled() is True
        assert dialog._rules_button.text() == context.translator.tr("settings.roots.rules")
        dialog._rules_button.click()
        assert calls and calls[0][0] == dialog.selected_root_id()
        assert dialog.rules_changed is True
        assert dialog.roots_changed is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_main_window_rescans_after_scan_rules_change(qapp, tmp_path: Path, monkeypatch) -> None:
    import media_library.ui.main_window_actions as actions_module
    from media_library.ui.main_window import MainWindow

    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    try:
        scan_calls: list[bool] = []
        monkeypatch.setattr(window, "_start_scan", lambda: scan_calls.append(True))

        class FakeRootsDialog:
            roots_changed = False
            rules_changed = True

            def __init__(self, *args, **kwargs) -> None:
                pass

        monkeypatch.setattr(actions_module, "RootsDialog", FakeRootsDialog)
        monkeypatch.setattr(actions_module, "exec_and_release", lambda dialog: None)
        window._open_roots_dialog()
        assert scan_calls == [True]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
