"""N-13: duplicate / similar review decision flow, read-only cleanup list, layout audits."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog
from ui_layout_audit import AUDIT_LANGUAGES, audit_layout, format_findings

from media_library.app import bootstrap
from media_library.storage import (
    EVIDENCE_FULL_SHA256,
    DuplicateGroup,
    DuplicateReport,
    MediaFileRecord,
    SimilarImageGroup,
    SimilarImageReport,
)
from media_library.storage.decisions import (
    KIND_DUPLICATE,
    KIND_SIMILAR,
    MARK_ALTERNATIVE,
    MARK_DUPLICATE,
    MARK_UNRELATED,
    DecisionFile,
    DecisionGroupSpec,
    DecisionSession,
)
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.features.storage.cleanup_list_dialog import CleanupListDialog
from media_library.ui.features.storage.duplicates_dialog import DuplicatesDialog
from media_library.ui.features.storage.similar_images_dialog import SimilarImagesDialog
from media_library.ui.image_compare import ImageCompareDialog
from media_library.ui.theme import apply_app_style


@pytest.fixture(scope="module")
def decision_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("decision_n13_home")
    home.mkdir(parents=True, exist_ok=True)
    context = bootstrap(home, console_log=False)
    context.translator.set_language("zh_CN")
    yield context
    context.translator.set_language("zh_CN")


def _close(qapp: QApplication, widget) -> None:
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def _image(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (48, 32), color).save(path, format="PNG")
    return path


def _record(path: Path, relative: str | None = None) -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=relative or f"album/{path.name}",
        size_bytes=path.stat().st_size if path.is_file() else 96,
        category="images",
        root_id="library:1",
        volume_key="VOLA",
    )


def _duplicate_report(groups: list[tuple[Path, ...]]) -> DuplicateReport:
    built = []
    for index, paths in enumerate(groups):
        records = tuple(_record(path) for path in paths)
        built.append(
            DuplicateGroup(
                size_bytes=records[0].size_bytes,
                digest=f"{index + 1:02x}" * 32,
                evidence=EVIDENCE_FULL_SHA256,
                files=records,
            )
        )
    return DuplicateReport(
        scanned_files=sum(len(group.files) for group in built),
        candidate_groups=len(built),
        groups=tuple(built),
        errors=(),
        cancelled=False,
    )


def _similar_report(groups: list[tuple[Path, ...]], distance: int = 2) -> SimilarImageReport:
    built = tuple(
        SimilarImageGroup(
            files=tuple(_record(path) for path in paths),
            max_distance=distance,
            same_root=True,
            same_size=True,
        )
        for paths in groups
    )
    files = sum(len(group.files) for group in built)
    return SimilarImageReport(
        scanned_files=files,
        image_files=files,
        hashed_images=files,
        groups=built,
        errors=(),
        cancelled=False,
    )


def test_duplicates_dialog_decision_flow_undo_filter_and_compare(
    qapp: QApplication,
    decision_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = decision_context.translator.tr
    paths = [
        _image(tmp_path / "media" / "a.png", (220, 30, 30)),
        _image(tmp_path / "media" / "a_copy.png", (220, 30, 30)),
        _image(tmp_path / "media" / "b.png", (30, 30, 220)),
        _image(tmp_path / "media" / "b_copy.png", (30, 30, 220)),
    ]
    a1, a2, b1, b2 = paths
    report = _duplicate_report([(a1, a2), (b1, b2)])
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
    dialog = DuplicatesDialog(decision_context)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    dialog._render_report(report)
    qapp.processEvents()
    try:
        panel = dialog.decision_panel
        toolbar = dialog.toolbar
        assert dialog.results_list.count() == 2
        assert dialog.session is not None
        assert dialog.session.kind == KIND_DUPLICATE
        # Nothing is selected until the user picks a group (unchanged N-08 contract).
        assert dialog.results_list.currentRow() == -1
        assert panel.isVisible() is False
        assert dialog.compare_button.isEnabled() is False
        key0, key1 = dialog.group_keys
        assert t("decision.group_unprocessed") in dialog.results_list.item(0).text()
        assert toolbar.filter_button.text() == t("decision.filter_unprocessed", count=2)
        assert toolbar.undo_button.isEnabled() is False
        assert toolbar.list_button.text() == t("decision.list_action", count=0)
        dialog.results_list.setCurrentRow(0)
        qapp.processEvents()
        assert panel.isVisible() is True
        assert panel.files_list.count() == 2
        # Group 0 holds two images: they are pre-checked for the N-10 compare entry.
        assert dialog.compare_button.isEnabled() is True
        button_texts = [button.text() for button in dialog.findChildren(ChamferButton)]
        assert not any(
            word in text for text in button_texts for word in ("删除", "移动", "重命名", "清理")
        )

        # Select the second file and make it the primary.
        panel.files_list.setCurrentRow(1)
        qapp.processEvents()
        assert panel.primary_button.isEnabled() is True
        panel.primary_button.click()
        qapp.processEvents()
        session = dialog.session
        assert session.primary(key0) == str(a2)
        assert t("decision.badge.primary") in panel.files_list.item(1).text()
        assert t("decision.group_processed") in dialog.results_list.item(0).text()
        assert t("decision.group_unprocessed") in dialog.results_list.item(1).text()
        assert toolbar.undo_button.isEnabled() is True
        assert toolbar.filter_button.text() == t("decision.filter_unprocessed", count=1)
        # The primary row cannot be marked or set as primary again.
        assert panel.primary_button.isEnabled() is False
        assert panel.mark_combo.isEnabled() is False

        # Mark the other file as a duplicate candidate, then switch the mark.
        panel.files_list.setCurrentRow(0)
        qapp.processEvents()
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_DUPLICATE))
        qapp.processEvents()
        assert session.mark_of(key0, str(a1)) == MARK_DUPLICATE
        assert t("decision.badge.duplicate") in panel.files_list.item(0).text()
        assert toolbar.list_button.text() == t("decision.list_action", count=1)
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_ALTERNATIVE))
        qapp.processEvents()
        assert session.mark_of(key0, str(a1)) == MARK_ALTERNATIVE
        assert t("decision.badge.alternative") in panel.files_list.item(0).text()
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_UNRELATED))
        qapp.processEvents()
        assert session.mark_of(key0, str(a1)) == MARK_UNRELATED
        assert toolbar.list_button.text() == t("decision.list_action", count=0)

        # Undo walks back one step at a time:
        # unrelated -> alternative -> duplicate -> none -> primary.
        for expected in (MARK_ALTERNATIVE, MARK_DUPLICATE, ""):
            toolbar.undo_button.click()
            qapp.processEvents()
            assert session.mark_of(key0, str(a1)) == expected
        assert panel.files_list.item(0).text() == "album/a.png"
        toolbar.undo_button.click()
        qapp.processEvents()
        assert session.primary(key0) is None
        assert session.is_processed(key0) is False
        assert toolbar.undo_button.isEnabled() is False
        assert toolbar.filter_button.text() == t("decision.filter_unprocessed", count=2)

        # Whole-group unrelated keeps the first file as primary and marks the rest.
        panel.unrelated_button.click()
        qapp.processEvents()
        assert session.primary(key0) == str(a1)
        assert session.marks(key0) == {str(a2): MARK_UNRELATED}
        toolbar.undo_button.click()
        qapp.processEvents()
        assert session.is_processed(key0) is False

        # Process group 0, filter to unprocessed: only group 1 stays listed and loaded.
        panel.files_list.setCurrentRow(0)
        panel.primary_button.click()
        qapp.processEvents()
        assert session.primary(key0) == str(a1)
        toolbar.filter_button.click()
        qapp.processEvents()
        assert toolbar.filter_button.isChecked() is True
        assert dialog.results_list.count() == 1
        assert dialog.results_list.item(0).data(Qt.ItemDataRole.UserRole) == key1
        assert [panel.files_list.item(row).text() for row in range(panel.files_list.count())] == [
            "album/b.png",
            "album/b_copy.png",
        ]
        # Undo while filtered brings the processed group back into the list.
        toolbar.undo_button.click()
        qapp.processEvents()
        assert dialog.results_list.count() == 2
        toolbar.filter_button.click()
        qapp.processEvents()
        assert toolbar.filter_button.isChecked() is False
        assert dialog.results_list.count() == 2

        # Compare entry opens the N-10 read-only dialog for the two checked images.
        dialog.results_list.setCurrentRow(0)
        qapp.processEvents()
        assert panel.files_list.count() == 2
        assert [panel.files_list.item(row).checkState() for row in range(2)] == [
            Qt.CheckState.Checked,
            Qt.CheckState.Checked,
        ]
        assert dialog.compare_button.isEnabled() is True
        seen: list[ImageCompareDialog] = []

        def fake_exec(self) -> int:
            seen.append(self)
            return 0

        monkeypatch.setattr(ImageCompareDialog, "exec", fake_exec)
        monkeypatch.setattr(
            "media_library.ui.image_compare.fit_dialog_to_screen", lambda *args, **kwargs: False
        )
        dialog.compare_button.click()
        qapp.processEvents()
        assert len(seen) == 1
        assert [Path(media.path) for media in seen[0].files] == [a1, a2]
        _close(qapp, seen[0])

        after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        assert after == before
    finally:
        _close(qapp, dialog)


def test_similar_dialog_decision_flow_opens_cleanup_list_and_export(
    qapp: QApplication,
    decision_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = decision_context.translator.tr
    paths = [
        _image(tmp_path / "media" / "s1.png", (220, 30, 30)),
        _image(tmp_path / "media" / "s2.png", (220, 30, 30)),
        _image(tmp_path / "media" / "s3.png", (30, 220, 30)),
    ]
    report = _similar_report([tuple(paths)])
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
    dialog = SimilarImagesDialog(decision_context)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    dialog._render_report(report)
    qapp.processEvents()
    cleanup_dialogs: list[CleanupListDialog] = []
    try:
        panel = dialog.decision_panel
        toolbar = dialog.toolbar
        session = dialog.session
        assert session is not None and session.kind == KIND_SIMILAR
        assert dialog.results_list.count() == 1
        assert panel.isVisible() is False
        dialog.results_list.setCurrentRow(0)
        qapp.processEvents()
        assert panel.files_list.count() == 3
        assert toolbar.list_button.text() == t("decision.list_action", count=0)

        panel.files_list.setCurrentRow(0)
        panel.primary_button.click()
        qapp.processEvents()
        panel.files_list.setCurrentRow(1)
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_DUPLICATE))
        qapp.processEvents()
        panel.files_list.setCurrentRow(2)
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_ALTERNATIVE))
        qapp.processEvents()
        key = dialog.group_keys[0]
        assert session.primary(key) == str(paths[0])
        assert session.marks(key) == {
            str(paths[1]): MARK_DUPLICATE,
            str(paths[2]): MARK_ALTERNATIVE,
        }
        assert session.cleanup_paths() == (str(paths[1]),)
        assert toolbar.list_button.text() == t("decision.list_action", count=1)

        monkeypatch.setattr(
            "media_library.ui.features.storage.similar_images_dialog.exec_and_release",
            lambda dlg: (cleanup_dialogs.append(dlg), 0)[1],
        )
        toolbar.list_button.click()
        qapp.processEvents()
        assert len(cleanup_dialogs) == 1
        cleanup = cleanup_dialogs[0]
        assert cleanup._session is session
        assert cleanup.list_widget.count() == 1
        item_text = cleanup.list_widget.item(0).text()
        assert t("decision.badge.duplicate") in item_text
        assert "s2.png" in item_text
        assert cleanup.empty_state.isVisible() is False
        assert cleanup.copy_button.isEnabled() is True
        assert cleanup.export_button.isEnabled() is True
        summary = cleanup.summary_label.text()
        assert summary == t(
            "cleanup.summary",
            candidates=1,
            available=1,
            missing=0,
            alternative=1,
            unrelated=0,
            processed=1,
            groups=1,
        )

        # Copy paths copies only the available duplicate candidates.
        QApplication.clipboard().setText("")
        cleanup.copy_button.click()
        qapp.processEvents()
        assert QApplication.clipboard().text() == str(paths[1])
        assert t("cleanup.copy_done", count=1) == cleanup.status_label.text()

        # Export JSON writes the chosen file only.
        target = tmp_path / "exports" / "decisions.json"
        target.parent.mkdir()
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), "")
        )
        cleanup.export_button.click()
        qapp.processEvents()
        assert cleanup.last_export_path == target
        payload = json.loads(target.read_text(encoding="utf-8"))
        assert payload["format"] == "media-library-cleanup-decisions"
        assert payload["kind"] == KIND_SIMILAR
        assert payload["read_only"] is True
        assert payload["copy_paths"] == [str(paths[1])]
        assert payload["cleanup_candidates"][0]["path"] == str(paths[1])
        assert cleanup.status_label.text() == t("cleanup.export_done", path=str(target))
        after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        assert after == before
        _close(qapp, cleanup)
    finally:
        _close(qapp, dialog)


def test_cleanup_list_dialog_handles_missing_candidates_and_empty_session(
    qapp: QApplication,
    decision_context,
    tmp_path: Path,
) -> None:
    t = decision_context.translator.tr
    existing = _image(tmp_path / "media" / "keep.png", (10, 10, 10))
    missing = tmp_path / "media" / "gone.png"
    session = DecisionSession(
        KIND_DUPLICATE,
        (
            DecisionGroupSpec(
                key="dup:1",
                files=(
                    DecisionFile(path=str(existing), relative_path="album/keep.png", size_bytes=1),
                    DecisionFile(
                        path=str(missing), relative_path="album/gone.png", size_bytes=2048
                    ),
                ),
            ),
        ),
    )
    session.set_primary("dup:1", str(existing))
    session.set_mark("dup:1", str(missing), MARK_DUPLICATE)
    dialog = CleanupListDialog(decision_context, session)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog.list_widget.count() == 1
        item_text = dialog.list_widget.item(0).text()
        assert t("decision.badge.missing") in item_text
        assert "gone.png" in item_text
        assert t("decision.badge.duplicate") in item_text
        # Only missing candidates: nothing to copy, export stays available for the record.
        assert dialog.copy_button.isEnabled() is False
        assert dialog.export_button.isEnabled() is True
        dialog._copy_paths()
        assert dialog.status_label.text() == t("cleanup.copy_empty")
        assert QApplication.clipboard().text() != str(missing)
    finally:
        _close(qapp, dialog)

    empty_session = DecisionSession(KIND_DUPLICATE, ())
    empty = CleanupListDialog(decision_context, empty_session)
    empty.show()
    qapp.processEvents()
    try:
        assert empty.list_widget.isVisible() is False
        assert empty.empty_state.isVisible() is True
        assert empty.copy_button.isEnabled() is False
        assert empty.export_button.isEnabled() is False
    finally:
        _close(qapp, empty)


def test_decision_dialogs_layout_audit_all_languages_and_themes(
    qapp: QApplication,
    decision_context,
    tmp_path: Path,
) -> None:
    long_name = "a-very-long-file-name-used-to-check-wrapping-in-the-decision-panel-001.png"
    paths = [
        _image(tmp_path / "audit" / "album" / long_name, (200, 40, 40)),
        _image(tmp_path / "audit" / "album" / "second-shot.png", (40, 200, 40)),
        _image(tmp_path / "audit" / "album" / "third-shot.png", (40, 40, 200)),
    ]
    missing = tmp_path / "audit" / "album" / "missing-after-scan.png"
    duplicate_report = _duplicate_report([(paths[0], paths[1], missing), (paths[0], paths[2])])
    similar_report = _similar_report([tuple(paths), (paths[1], paths[2])])
    session = DecisionSession(
        KIND_DUPLICATE,
        (
            DecisionGroupSpec(
                key="dup:1",
                files=(
                    DecisionFile(str(paths[0]), f"album/{long_name}", 120),
                    DecisionFile(str(missing), "album/missing-after-scan.png", 120),
                ),
            ),
        ),
    )
    session.set_primary("dup:1", str(paths[0]))
    session.set_mark("dup:1", str(missing), MARK_DUPLICATE)

    try:
        for language in AUDIT_LANGUAGES:
            for theme in ("default", "dark"):
                decision_context.translator.set_language(language)
                apply_app_style(qapp, theme, language)
                for name, factory in (
                    ("duplicates", lambda: DuplicatesDialog(decision_context)),
                    ("similar", lambda: SimilarImagesDialog(decision_context)),
                ):
                    dialog = factory()
                    dialog.resize(840, 580)
                    dialog.show()
                    qapp.processEvents()
                    dialog._render_report(
                        duplicate_report if name == "duplicates" else similar_report
                    )
                    qapp.processEvents()
                    dialog.results_list.setCurrentRow(0)
                    qapp.processEvents()
                    try:
                        assert dialog.size().width() == 840 and dialog.size().height() == 580
                        assert dialog.decision_panel.isVisible()
                        findings = audit_layout(dialog)
                        assert findings == [], format_findings(
                            f"{name}-{language}-{theme}", findings
                        )
                    finally:
                        _close(qapp, dialog)
                cleanup = CleanupListDialog(decision_context, session)
                cleanup.resize(cleanup.minimumSize())
                cleanup.show()
                qapp.processEvents()
                try:
                    findings = audit_layout(cleanup)
                    assert findings == [], format_findings(f"cleanup-{language}-{theme}", findings)
                finally:
                    _close(qapp, cleanup)
    finally:
        decision_context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default", "zh_CN")


def test_decision_flow_does_not_register_write_or_delete_calls(
    qapp: QApplication,
    decision_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = [
        _image(tmp_path / "guard" / "x.png", (90, 90, 90)),
        _image(tmp_path / "guard" / "x_copy.png", (90, 90, 90)),
    ]
    report = _duplicate_report([tuple(paths)])
    dialog = DuplicatesDialog(decision_context)
    dialog.show()
    qapp.processEvents()
    dialog._render_report(report)
    qapp.processEvents()
    dialog.results_list.setCurrentRow(0)
    qapp.processEvents()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("cleanup decisions must stay in memory")

    for name in ("remove", "unlink", "rename", "replace", "rmdir"):
        monkeypatch.setattr(os, name, forbidden)
    for name in ("move", "rmtree", "copy", "copy2", "copytree"):
        monkeypatch.setattr(shutil, name, forbidden)
    for name in (
        "write_text",
        "write_bytes",
        "unlink",
        "rename",
        "replace",
        "mkdir",
        "rmdir",
        "touch",
    ):
        monkeypatch.setattr(Path, name, forbidden)
    try:
        panel = dialog.decision_panel
        panel.files_list.setCurrentRow(1)
        panel.primary_button.click()
        qapp.processEvents()
        panel.files_list.setCurrentRow(0)
        panel.mark_combo.setCurrentIndex(panel.mark_combo.findData(MARK_DUPLICATE))
        qapp.processEvents()
        dialog.toolbar.undo_button.click()
        qapp.processEvents()
        assert dialog.session.primary(dialog.group_keys[0]) == str(paths[1])
        assert dialog.session.marks(dialog.group_keys[0]) == {}
    finally:
        _close(qapp, dialog)
