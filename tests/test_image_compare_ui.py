"""N-10 compare dialog: layout audits and feature entry points."""

from __future__ import annotations

from pathlib import Path

import pytest
from image_compare_helpers import (
    GREEN,
    RED,
    _close,
    _files,
    _quadrants,
    _show_dialog,
    _solid,
)
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication
from ui_layout_audit import audit_layout, format_findings

from media_library.app import bootstrap
from media_library.storage import MediaFileRecord, SimilarImageGroup, SimilarImageReport
from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.features.storage.similar_images_dialog import SimilarImagesDialog
from media_library.ui.image_compare import MODE_DIFF, MODE_OVERLAY, MODE_SIDE, ImageCompareDialog
from media_library.ui.theme import apply_app_style


@pytest.fixture(scope="module")
def compare_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("compare_n10_home")
    home.mkdir(parents=True, exist_ok=True)
    context = bootstrap(home, console_log=False)
    yield context
    context.translator.set_language("zh_CN")


@pytest.mark.parametrize("mode", [MODE_SIDE, MODE_OVERLAY, MODE_DIFF])
def test_layout_audit_at_minimum_size_with_four_images_all_languages_themes(
    qapp: QApplication,
    compare_context,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    paths = [_quadrants(tmp_path / f"audit{i}.png", (240, 160)) for i in range(1, 5)]
    try:
        for language in ("zh_CN", "en", "ja"):
            for theme in ("default", "dark"):
                dialog = _show_dialog(
                    qapp,
                    monkeypatch,
                    compare_context,
                    _files(*paths),
                    mode=mode,
                    size=(720, 600),
                    language=language,
                    theme=theme,
                )
                try:
                    assert dialog.size().width() == 720 and dialog.size().height() == 600
                    findings = audit_layout(dialog)
                    assert findings == [], format_findings(
                        f"compare-{mode}-{language}-{theme}", findings
                    )
                finally:
                    _close(qapp, dialog)
    finally:
        compare_context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default", "zh_CN")


def test_layout_audit_default_size_and_modes_visible_controls(
    qapp: QApplication, compare_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = [_quadrants(tmp_path / f"default{i}.png") for i in range(1, 3)]
    dialog = _show_dialog(qapp, monkeypatch, compare_context, _files(*paths), size=(1120, 760))
    try:
        for mode in (MODE_SIDE, MODE_OVERLAY, MODE_DIFF):
            dialog.set_mode(mode)
            qapp.processEvents()
            findings = audit_layout(dialog)
            assert findings == [], format_findings(f"compare-default-{mode}", findings)
        assert dialog._target_prev_button.isEnabled() is False
        assert dialog._target_next_button.isEnabled() is False
    finally:
        _close(qapp, dialog)


# ------------------------------------------------------------------ entry points
def test_image_page_compare_entry_accepts_two_to_four_selected_images(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    album = home / "图片" / "相册"
    for index in range(1, 6):
        _solid(album / f"shot{index}.png", RED, (64, 48))
    _solid(album / "子夹" / "nested.png", GREEN, (64, 48))
    context = bootstrap(home, console_log=False)
    context.library.scan()
    widget = ImageBrowserWidget(context)
    widget.show()
    qapp.processEvents()
    seen: list[ImageCompareDialog] = []

    def fake_exec(self) -> int:
        seen.append(self)
        return 0

    monkeypatch.setattr(ImageCompareDialog, "exec", fake_exec)
    monkeypatch.setattr(
        "media_library.ui.image_compare.fit_dialog_to_screen", lambda *args, **kwargs: False
    )
    try:
        widget.show_folder(album, title="相册")
        qapp.processEvents()
        keys = list(widget._grid_row_keys)
        image_keys = [key for key in keys if key.startswith("image:")]
        folder_keys = [key for key in keys if key.startswith("folder:")]
        assert len(image_keys) == 5 and len(folder_keys) == 1
        assert widget.compare_button.isVisible()
        assert widget.compare_button.text() == context.translator.tr("compare.action")
        assert widget.compare_button.isEnabled() is False

        selection = widget.grid.selectionModel()

        def select(selected: list[str]) -> None:
            selection.clearSelection()
            for key in selected:
                row = widget._grid_row_index[key]
                index = widget._grid_model.index(row, 0)
                selection.select(
                    index,
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
            qapp.processEvents()

        select([image_keys[0]])
        assert widget.compare_button.isEnabled() is False
        select([image_keys[0], folder_keys[0]])
        assert widget.compare_button.isEnabled() is False
        select([image_keys[0], image_keys[1]])
        assert widget.compare_button.isEnabled() is True
        select([image_keys[0], image_keys[1], folder_keys[0]])
        assert widget.compare_button.isEnabled() is True
        widget.compare_button.click()
        qapp.processEvents()
        assert len(seen) == 1
        assert [Path(media.path) for media in seen[0].files] == [
            Path(image_keys[0].removeprefix("image:")),
            Path(image_keys[1].removeprefix("image:")),
        ]
        seen[0].close()
        seen[0].deleteLater()
        qapp.processEvents()

        select(image_keys[:4])
        assert widget.compare_button.isEnabled() is True
        select(image_keys)
        assert widget.compare_button.isEnabled() is False
    finally:
        _restore_compare_context(context)
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def _restore_compare_context(context) -> None:
    context.translator.set_language("zh_CN")


def _similar_record(path: Path) -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=path.name,
        size_bytes=path.stat().st_size,
        category="images",
        root_id="library:1",
        volume_key="v1",
    )


def test_similar_images_dialog_compare_entry_limits_to_four(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    paths = [_solid(home / "图片" / f"similar{i}.png", RED, (64, 48)) for i in range(1, 6)]
    more = [_solid(home / "图片" / f"pair{i}.png", GREEN, (64, 48)) for i in range(1, 3)]
    context = bootstrap(home, console_log=False)
    report = SimilarImageReport(
        scanned_files=7,
        image_files=7,
        hashed_images=7,
        groups=(
            SimilarImageGroup(
                files=tuple(_similar_record(path) for path in paths),
                max_distance=1,
                same_root=True,
                same_size=True,
            ),
            SimilarImageGroup(
                files=tuple(_similar_record(path) for path in more),
                max_distance=0,
                same_root=True,
                same_size=True,
            ),
        ),
        errors=(),
        cancelled=False,
    )
    dialog = SimilarImagesDialog(context)
    dialog.show()
    qapp.processEvents()
    seen: list[ImageCompareDialog] = []

    def fake_exec(self) -> int:
        seen.append(self)
        return 0

    monkeypatch.setattr(ImageCompareDialog, "exec", fake_exec)
    monkeypatch.setattr(
        "media_library.ui.image_compare.fit_dialog_to_screen", lambda *args, **kwargs: False
    )
    try:
        dialog._render_report(report)
        qapp.processEvents()
        assert dialog.results_list.count() == 2
        assert (
            dialog.results_list.selectionMode() == QAbstractItemView.SelectionMode.SingleSelection
        )
        assert dialog.compare_button.isEnabled() is False
        assert dialog.files_list.isVisible() is False

        dialog.results_list.setCurrentRow(0)
        qapp.processEvents()
        assert dialog.files_list.isVisible() is True
        assert dialog.files_list.count() == 5
        checked = [
            dialog.files_list.item(row)
            for row in range(dialog.files_list.count())
            if dialog.files_list.item(row).checkState() == Qt.CheckState.Checked
        ]
        assert len(checked) == 4
        assert dialog.compare_button.isEnabled() is True

        fifth = dialog.files_list.item(4)
        assert fifth.checkState() == Qt.CheckState.Unchecked
        fifth.setCheckState(Qt.CheckState.Checked)
        qapp.processEvents()
        assert fifth.checkState() == Qt.CheckState.Unchecked
        assert (
            sum(
                1
                for row in range(dialog.files_list.count())
                if dialog.files_list.item(row).checkState() == Qt.CheckState.Checked
            )
            == 4
        )
        assert dialog.files_title.text() == context.translator.tr("similar.compare_limit")

        dialog.files_list.item(1).setCheckState(Qt.CheckState.Unchecked)
        dialog.files_list.item(2).setCheckState(Qt.CheckState.Unchecked)
        dialog.files_list.item(3).setCheckState(Qt.CheckState.Unchecked)
        qapp.processEvents()
        assert dialog.compare_button.isEnabled() is False
        dialog.compare_button.click()
        assert seen == []
        dialog.files_list.item(1).setCheckState(Qt.CheckState.Checked)
        qapp.processEvents()
        assert dialog.compare_button.isEnabled() is True
        dialog.compare_button.click()
        qapp.processEvents()
        assert len(seen) == 1
        assert [Path(media.path) for media in seen[0].files] == [paths[0], paths[1]]
        seen[0].close()
        seen[0].deleteLater()
        qapp.processEvents()

        dialog.results_list.setCurrentRow(1)
        qapp.processEvents()
        assert dialog.files_list.count() == 2
        assert dialog.compare_button.isEnabled() is True
        assert dialog.files_title.text() == context.translator.tr("similar.files_title")

        for language in ("zh_CN", "en", "ja"):
            context.translator.set_language(language)
            apply_app_style(qapp, "default", language)
            dialog.resize(840, 580)
            qapp.processEvents()
            findings = audit_layout(dialog)
            assert findings == [], format_findings(f"similar-compare-{language}", findings)
    finally:
        _restore_compare_context(context)
        apply_app_style(qapp, "default", "zh_CN")
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
