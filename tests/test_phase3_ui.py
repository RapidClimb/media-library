from __future__ import annotations

from pathlib import Path

from ui_layout_audit import audit_layout

from media_library.app import bootstrap
from media_library.storage import MediaFileRecord, SimilarImageReport
from media_library.ui.features.storage.similar_images_dialog import SimilarImagesDialog
from media_library.ui.move_history_dialog import MoveHistoryDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_move_history_dialog_undoes_the_selected_completed_move(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    source = context.paths.inbox_dir / "Clip.mp4"
    _write(source, b"hello")
    plan = context.mover.plan_move(source, context.paths.home / "视频", "videos")
    context.mover.execute_move(plan)

    dialog = MoveHistoryDialog(context)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._list.count() == 1
        assert dialog._undo_button.text() == "撤销所选整理"
        assert dialog._undo_button.isEnabled() is False
        dialog._list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog._undo_button.isEnabled() is True
        dialog._confirm = lambda *args, **kwargs: True  # type: ignore[method-assign]
        dialog._undo_button.click()
        qapp.processEvents()
        assert dialog.undo_performed is True
        assert source.read_bytes() == b"hello"
        assert not plan.destination.exists()
        assert "已撤销" in dialog._status_label.text()
        # After undo the same row is no longer actionable.
        dialog._list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog._undo_button.isEnabled() is False
        assert "已不存在" in dialog._undo_button.toolTip()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_move_history_dialog_does_not_overwrite_an_occupied_inbox_path(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    source = context.paths.inbox_dir / "Clip.mp4"
    _write(source, b"original")
    plan = context.mover.plan_move(source, context.paths.home / "视频", "videos")
    context.mover.execute_move(plan)
    _write(source, b"new")

    dialog = MoveHistoryDialog(context)
    dialog.show()
    qapp.processEvents()
    try:
        dialog._list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog._undo_button.isEnabled() is False
        assert "已有同名" in dialog._undo_button.toolTip()
        dialog._on_undo_clicked()
        qapp.processEvents()
        assert dialog.undo_performed is False
        assert source.read_bytes() == b"new"
        assert plan.destination.read_bytes() == b"original"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_move_history_empty_state_is_centered_and_header_not_stretched(
    qapp, tmp_path: Path
) -> None:
    """RV-19: an empty history must use EmptyState, not stretch the header/copy."""
    context = bootstrap(tmp_path / "home", console_log=False)
    dialog = MoveHistoryDialog(context)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.resize(1120, 680)
        qapp.processEvents()
        assert dialog._records == []
        assert dialog._list.isHidden()
        assert dialog._summary_label.isHidden()
        assert dialog._empty_state.isVisible()
        assert dialog._empty_state.title_label.text() == context.translator.tr(
            "inbox.history.empty"
        )
        header = dialog._header
        assert header.eyebrow_label.height() <= header.eyebrow_label.sizeHint().height() + 1
        assert header.title_label.height() <= header.title_label.sizeHint().height() + 1
        empty = dialog._empty_state
        title_center = empty.title_label.mapTo(empty, empty.title_label.rect().center()).y()
        assert abs(title_center - empty.height() // 2) <= 2
        assert audit_layout(dialog) == []
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_move_history_populated_state_keeps_header_top_aligned(qapp, tmp_path: Path) -> None:
    """RV-19: the records state stays intact and passes the layout audit."""
    context = bootstrap(tmp_path / "home", console_log=False)
    source = context.paths.inbox_dir / "Empty State Clip.mp4"
    _write(source, b"hello")
    plan = context.mover.plan_move(source, context.paths.home / "视频", "videos")
    context.mover.execute_move(plan)
    dialog = MoveHistoryDialog(context)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.resize(1120, 680)
        qapp.processEvents()
        assert len(dialog._records) == 1
        assert not dialog._list.isHidden()
        assert dialog._empty_state.isHidden()
        assert not dialog._summary_label.isHidden()
        assert dialog._summary_label.text() == context.translator.tr(
            "inbox.history.summary", count=1
        )
        header = dialog._header
        assert header.eyebrow_label.height() <= header.eyebrow_label.sizeHint().height() + 1
        assert header.title_label.height() <= header.title_label.sizeHint().height() + 1
        assert audit_layout(dialog) == []
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_similar_images_dialog_renders_groups_without_any_delete_action(
    qapp,
    tmp_path: Path,
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    from PIL import Image

    Image.new("RGB", (32, 24), "navy").save(first)
    Image.new("RGB", (32, 24), "navy").save(second)
    records = tuple(
        MediaFileRecord(
            path=path,
            relative_path=path.name,
            size_bytes=path.stat().st_size,
            category="images",
            root_id="library:1",
            volume_key="VOLA",
        )
        for path in (first, second)
    )
    report = SimilarImageReport(
        scanned_files=2,
        image_files=2,
        hashed_images=2,
        groups=(),
        errors=(),
        cancelled=False,
    )
    dialog = SimilarImagesDialog(context)
    dialog.show()
    qapp.processEvents()
    try:
        dialog._render_report(report)
        assert dialog.results_list.count() == 0
        assert dialog.empty_state.isVisible()
        assert "没有发现" in dialog.empty_state.text()
        assert "2" in dialog.summary_label.text()
        # Read-only by construction: there is no delete/cleanup button.
        button_texts = [button.text() for button in dialog.findChildren(type(dialog.scan_button))]
        assert not any("删除" in text or "清理" in text for text in button_texts)
        assert records[0].path.exists() and records[1].path.exists()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
