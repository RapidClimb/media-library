from __future__ import annotations

from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent

from media_library.app import bootstrap
from media_library.ui.import_preview_dialog import ImportPreviewDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.main_window_drop import validate_folder_drop


def _mime(*urls: QUrl) -> QMimeData:
    mime = QMimeData()
    mime.setUrls(list(urls))
    return mime


def _local(path: Path) -> QUrl:
    return QUrl.fromLocalFile(str(path))


def _enter_event(mime: QMimeData) -> QDragEnterEvent:
    return QDragEnterEvent(
        QPointF(20, 20),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _drop_event(mime: QMimeData) -> QDropEvent:
    from PySide6.QtCore import QPointF

    return QDropEvent(
        QPointF(20, 20),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _counts(context) -> tuple[int, int, int]:
    with closing(context.database.connect()) as connection:
        roots = connection.execute("SELECT COUNT(*) FROM library_roots").fetchone()[0]
        items = connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0]
        moves = connection.execute("SELECT COUNT(*) FROM move_history").fetchone()[0]
    return int(roots), int(items), int(moves)


def _wait_until(qapp, predicate, timeout: float = 5.0) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def test_validate_folder_drop_accepts_one_readable_directory(tmp_path: Path) -> None:
    source = tmp_path / "library-source"
    _write(source / "Game" / "game.exe")
    path, reason = validate_folder_drop(_mime(_local(source)))
    assert reason is None
    assert path == source.resolve()

    file_path = _write(tmp_path / "loose.bin")
    assert validate_folder_drop(_mime(_local(file_path))) == (
        None,
        "drop.import.reject.file",
    )
    assert validate_folder_drop(_mime(_local(source), _local(tmp_path))) == (
        None,
        "drop.import.reject.multiple",
    )
    assert validate_folder_drop(_mime(QUrl("https://example.com/share"))) == (
        None,
        "drop.import.reject.remote",
    )
    assert validate_folder_drop(_mime(_local(tmp_path / "missing"))) == (
        None,
        "drop.import.reject.unreadable",
    )
    assert validate_folder_drop(QMimeData()) == (
        None,
        "drop.import.reject.unsupported",
    )


def test_drop_valid_folder_only_previews_and_does_not_move_or_write(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    source = tmp_path / "library-source"
    game_exe = _write(source / "Alpha" / "alpha.exe", b"exe")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        before_counts = _counts(context)
        before_tree = sorted(str(path.relative_to(source)) for path in source.rglob("*"))
        opened: list[Path | None] = []
        monkeypatch.setattr(
            window,
            "_open_import_preview_dialog",
            lambda *, initial_source=None: opened.append(initial_source),
        )
        monkeypatch.setattr(
            "media_library.ui.import_preview_dialog.apply_import",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("apply_import called")),
        )

        mime = _mime(_local(source))
        enter = _enter_event(mime)
        window.dragEnterEvent(enter)
        qapp.processEvents()
        assert enter.isAccepted() is True
        assert window._pending_drop_source == source.resolve()
        assert window._drop_hint_frame.isHidden() is False
        assert window._drop_hint_label.text() == "松开以预览导入，不会移动文件"

        drop = _drop_event(mime)
        window.dropEvent(drop)
        qapp.processEvents()
        assert drop.isAccepted() is True
        assert opened == [source.resolve()]
        assert window._pending_drop_source is None
        assert window._drop_hint_frame.isHidden() is True
        assert game_exe.is_file()
        assert sorted(str(path.relative_to(source)) for path in source.rglob("*")) == before_tree
        assert _counts(context) == before_counts
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_drop_rejections_are_non_blocking_and_translated(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    home = tmp_path / "home"
    source = tmp_path / "library-source"
    source.mkdir()
    file_path = _write(tmp_path / "loose.bin")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        before = _counts(context)
        opened: list[Path | None] = []
        monkeypatch.setattr(
            window,
            "_open_import_preview_dialog",
            lambda *, initial_source=None: opened.append(initial_source),
        )
        cases = [
            (_mime(_local(source), _local(tmp_path)), "一次只能拖入一个文件夹"),
            (_mime(_local(file_path)), "请拖入文件夹，文件不能直接导入"),
            (_mime(QUrl("https://example.com/share")), "只支持本地文件夹，不支持远程地址"),
            (_mime(_local(tmp_path / "missing")), "找不到该文件夹，或无法读取"),
            (QMimeData(), "拖放内容不是本地文件夹"),
        ]
        for mime, expected in cases:
            enter = _enter_event(mime)
            window.dragEnterEvent(enter)
            qapp.processEvents()
            assert enter.isAccepted() is False
            assert window._drop_hint_frame.isHidden() is False
            assert window._drop_hint_label.text() == expected
            drop = _drop_event(mime)
            window.dropEvent(drop)
            qapp.processEvents()
            assert drop.isAccepted() is False
            assert window._drop_hint_label.text() == expected
        assert opened == []
        assert _counts(context) == before

        leave = QDragLeaveEvent()
        window.dragLeaveEvent(leave)
        qapp.processEvents()
        assert window._drop_hint_frame.isHidden() is True

        # Every language has the hint and rejection copy ready.
        expected_by_language = {
            "en": (
                "Drop to preview the import; no files will be moved",
                "Drop exactly one folder at a time",
            ),
            "ja": (
                "ドロップすると取り込みを事前表示（ファイルは移動しません）",
                "フォルダーは一度に 1 つだけドロップしてください",
            ),
            "zh_CN": ("松开以预览导入，不会移动文件", "一次只能拖入一个文件夹"),
        }
        for language, (accept_text, multiple_text) in expected_by_language.items():
            assert window.set_language(language) is True
            qapp.processEvents()
            mime = _mime(_local(source))
            enter = _enter_event(mime)
            window.dragEnterEvent(enter)
            assert window._drop_hint_label.text() == accept_text
            reject_mime = _mime(_local(source), _local(tmp_path))
            reject = _enter_event(reject_mime)
            window.dragEnterEvent(reject)
            assert window._drop_hint_label.text() == multiple_text
            window.dragLeaveEvent(QDragLeaveEvent())

        window._scanning = True
        busy_mime = _mime(_local(source))
        busy = _enter_event(busy_mime)
        window.dragEnterEvent(busy)
        assert busy.isAccepted() is False
        assert window._drop_hint_label.text()
    finally:
        window._scanning = False
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_import_preview_initial_source_prefills_and_only_previews(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    source = tmp_path / "library-source"
    _write(source / "Alpha" / "alpha.exe", b"exe")
    _write(source / "Beta" / "data.pak", b"pak")
    context = bootstrap(home, console_log=False)
    before = _counts(context)
    dialog = ImportPreviewDialog(context, initial_source=source)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._source_edit.text() == str(source)
        assert _wait_until(
            qapp, lambda: dialog.preview is not None and not dialog._analysis_running
        )
        preview = dialog.preview
        assert preview is not None
        assert preview.source_dir == source.resolve()
        assert preview.candidate_count >= 2
        assert dialog._confirm_button.isEnabled() is True
        # Constructing, analyzing, and cancelling never writes roots or moves.
        assert _counts(context) == before
        assert dialog.last_result is None
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
    assert _counts(context) == before


def test_empty_state_add_folder_shortcut_remains_available_after_scan(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        assert window._empty_action_button.isVisible() is True
        assert window._empty_secondary_button.isVisible() is True
        assert window._empty_secondary_button.text() == "添加已有文件夹…"
        calls: list[str] = []
        monkeypatch.setattr(window, "_open_roots_dialog", lambda: calls.append("roots"))
        window._empty_secondary_button.click()
        assert calls == ["roots"]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
