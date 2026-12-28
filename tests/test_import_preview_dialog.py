"""Real offscreen widget tests for the import preview dialog."""

from __future__ import annotations

import shutil
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox
from shiboken6 import isValid

from media_library.app import bootstrap
from media_library.import_preview import ImportPreviewError
from media_library.library import LibraryError
from media_library.ui import import_preview_dialog as dialog_module
from media_library.ui.import_preview_dialog import ImportPreviewDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    drive.mkdir()
    resolver = resolver_class({"HOME": home, "VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver, online_metadata=False)
    return SimpleNamespace(context=context, home=home, drive=drive)


def _make_sample(env: SimpleNamespace) -> Path:
    """Two container folders; typeA also has non-candidate direct entries."""
    source = env.drive / "imports"
    _write(source / "typeA" / "Alpha" / "Alpha.exe", b"alpha")
    _write(source / "typeA" / "Multi" / "Start.exe", b"start")
    _write(source / "typeA" / "Multi" / "Config.exe", b"config")
    _write(source / "typeA" / "MarkerOnly" / "UnityPlayer.dll", b"unity")
    _write(source / "typeA" / "Notes" / "readme.txt", b"notes")
    _write(source / "typeA" / "loose.txt", b"loose")
    _write(source / "typeB" / "Gamma" / "Launch.exe", b"gamma")
    return source


def _catalog_snapshot(context) -> tuple[list[tuple], list[tuple]]:
    with closing(context.database.connect()) as connection:
        roots = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, category, last_known_path FROM library_roots ORDER BY id"
            )
        ]
        items = [
            tuple(row)
            for row in connection.execute(
                "SELECT id, root_id, relative_path, name FROM library_items ORDER BY id"
            )
        ]
    return roots, items


def _tree_snapshot(root: Path) -> list[tuple[str, int | None]]:
    return sorted(
        (
            path.relative_to(root).as_posix(),
            path.stat().st_size if path.is_file() else None,
        )
        for path in root.rglob("*")
    )


def _wait_until(qapp, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _close_dialog(qapp, dialog: ImportPreviewDialog) -> None:
    dialog.close()
    qapp.processEvents()
    _wait_until(qapp, lambda: not dialog._analysis_running and not dialog._importing)
    qapp.processEvents()
    dialog.deleteLater()
    qapp.processEvents()


def _wait_for_import(qapp, dialog: ImportPreviewDialog) -> None:
    """Wait for the confirmed-import worker (apply + preview refresh) to finish."""
    assert _wait_until(qapp, lambda: not dialog._importing) is True
    qapp.processEvents()


def _answer_questions(monkeypatch, answer) -> list[dict[str, object]]:
    questions: list[dict[str, object]] = []

    def confirm(_parent, title: str, text: str, buttons=None, default=None):
        questions.append(
            {"title": title, "text": text, "buttons": buttons, "default_button": default}
        )
        return answer

    monkeypatch.setattr(QMessageBox, "question", confirm)
    return questions


def _analyze(
    qapp,
    dialog: ImportPreviewDialog,
    source: Path,
    *,
    category: str = "games",
    depth: int = 1,
) -> None:
    dialog._source_edit.setText(str(source))
    index = dialog._category_combo.findData(category)
    assert index >= 0
    dialog._category_combo.setCurrentIndex(index)
    dialog._depth_spin.setValue(depth)
    qapp.processEvents()
    dialog._analyze_button.click()
    qapp.processEvents()
    assert _wait_until(qapp, lambda: not dialog._analysis_running) is True
    qapp.processEvents()


def _row_for_root(dialog: ImportPreviewDialog, path: Path) -> int:
    key = str(path.resolve())
    for row in range(dialog._roots_list.count()):
        if dialog._roots_list.item(row).data(Qt.ItemDataRole.UserRole) == key:
            return row
    raise AssertionError(f"root {key} is not listed")


def _candidate_texts(dialog: ImportPreviewDialog) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in range(dialog._candidates_list.count()):
        text = dialog._candidates_list.item(row).text()
        name = text.splitlines()[0].split(" / ", 1)[0]
        result[name] = text
    return result


@pytest.fixture
def env(tmp_path, resolver_class) -> SimpleNamespace:
    return _make_env(tmp_path, resolver_class)


@pytest.fixture
def open_dialog(qapp):
    opened: list[ImportPreviewDialog] = []

    def _open(context) -> ImportPreviewDialog:
        widget = ImportPreviewDialog(context)
        widget.show()
        qapp.processEvents()
        opened.append(widget)
        return widget

    yield _open
    for widget in opened:
        _close_dialog(qapp, widget)


# ------------------------------------------------------------------ opening and defaults
def test_dialog_opens_with_defaults_and_zero_write_safety_hints(qapp, env, open_dialog) -> None:
    before = _catalog_snapshot(env.context)
    dialog = open_dialog(env.context)

    assert dialog.objectName() == "importPreviewDialog"
    assert dialog.windowTitle() == "导入预览"
    assert dialog.isModal() is True
    # The dialog can now fit a 1280x720 logical screen (available height 680).
    assert dialog.minimumWidth() == 1000
    assert dialog.minimumHeight() == 640
    assert dialog._source_edit.text() == ""
    assert dialog._source_edit.placeholderText() == "选择或粘贴要预览的来源文件夹…"
    assert [
        dialog._category_combo.itemData(index) for index in range(dialog._category_combo.count())
    ] == ["games", "anime", "videos", "images", "voice"]
    assert [
        dialog._category_combo.itemText(index) for index in range(dialog._category_combo.count())
    ] == ["游戏", "番剧", "视频", "图片", "音声"]
    assert dialog._category_combo.currentData() == "games"
    assert dialog._depth_spin.value() == 1
    assert dialog._depth_spin.minimum() == 0
    assert dialog._depth_spin.isEnabled() is True

    assert dialog._summary_label.text() == "尚未分析。选择来源文件夹与分类后点击「分析预览」。"
    assert dialog._status_label.text() == ""
    assert dialog._candidates_hint_label.text() == "在左侧选择一个根以查看它的候选。"
    assert dialog._roots_list.count() == 0
    assert dialog._candidates_list.count() == 0
    # Empty previews show the designed empty state instead of a blank box.
    assert dialog._roots_stack.currentWidget() is dialog._roots_empty
    assert dialog._candidates_stack.currentWidget() is dialog._candidates_empty
    assert dialog._roots_empty.title_label.text() == "还没有可导入的根"
    assert dialog._candidates_empty.title_label.text() == "未选择根"
    assert dialog._analyze_button.text() == "分析预览"
    assert dialog._analyze_button.isEnabled() is True
    assert dialog._confirm_button.text() == "确认导入"
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._select_all_button.text() == "全选"
    assert dialog._select_none_button.text() == "全不选"
    assert dialog._select_all_button.isEnabled() is False
    assert dialog._select_none_button.isEnabled() is False

    hints = " ".join(label.text() for label in dialog.findChildren(QLabel, "dialogHint"))
    assert "直属条目" in hints
    assert "不只是下方列出的候选" in hints
    assert "预览只读取" in hints

    # Without a preview there is nothing to import, even if the slot is called directly.
    dialog._on_confirm_import()
    assert dialog._status_label.text() == "请先分析预览，再确认导入。"
    assert dialog.preview is None
    assert _catalog_snapshot(env.context) == before


# ------------------------------------------------------------------ analyze, roots, candidates
def test_analyze_lists_roots_candidates_and_checkbox_selection(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    before_db = _catalog_snapshot(env.context)
    before_tree = _tree_snapshot(source)

    picked: dict[str, str] = {}

    def picker(_parent, title: str, start: str, *_args, **_kwargs) -> str:
        picked["title"] = title
        picked["start"] = start
        return str(source)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", picker)
    dialog._choose_button.click()
    qapp.processEvents()

    assert picked["title"] == "选择来源文件夹"
    assert picked["start"] == str(env.context.paths.home)
    assert dialog._source_edit.text() == str(source)
    # Choosing a source only fills the field; the preview still requires Analyze.
    assert dialog.preview is None
    assert dialog._confirm_button.isEnabled() is False

    dialog._analyze_button.click()
    qapp.processEvents()
    assert _wait_until(qapp, lambda: not dialog._analysis_running) is True
    qapp.processEvents()

    preview = dialog.preview
    assert preview is not None
    assert preview.root_count == 2
    assert dialog._roots_list.count() == 2
    assert dialog._roots_stack.currentWidget() is dialog._roots_list
    root_a_row = _row_for_root(dialog, source / "typeA")
    root_b_row = _row_for_root(dialog, source / "typeB")
    assert (root_a_row, root_b_row) == (0, 1)
    assert dialog._roots_list.currentRow() == root_a_row

    text_a = dialog._roots_list.item(root_a_row).text()
    assert text_a.splitlines() == [
        "typeA / 新增根",
        "3 个候选 / 新增 3 / 已存在 0",
        str((source / "typeA").resolve()),
    ]
    text_b = dialog._roots_list.item(root_b_row).text()
    assert text_b.splitlines() == [
        "typeB / 新增根",
        "1 个候选 / 新增 1 / 已存在 0",
        str((source / "typeB").resolve()),
    ]
    for row in (root_a_row, root_b_row):
        item = dialog._roots_list.item(row)
        assert item.flags() & Qt.ItemFlag.ItemIsUserCheckable
        assert item.checkState() == Qt.CheckState.Checked
    assert dialog._selected_roots_label.text() == "已选 2 / 2 个根"
    assert dialog._summary_label.text() == (
        "根建议 2（新增 2 / 已存在 0） / 候选 4（新增 4 / 已存在 0 / 多候选 1 / 无主程序 1）"
    )
    assert dialog._analysis_running is False
    assert dialog._analyze_button.isEnabled() is True
    assert dialog._confirm_button.isEnabled() is True
    assert dialog._select_all_button.isEnabled() is True
    assert dialog._select_none_button.isEnabled() is True
    assert dialog._status_label.text() == "分析完成：2 个根建议，4 个候选。"

    # The first root is selected automatically and its candidates are shown.
    assert dialog._candidates_hint_label.text() == "「typeA」的候选：3 个（新增 3 / 已存在 0）"
    assert dialog._candidates_list.count() == 3
    assert dialog._candidates_stack.currentWidget() is dialog._candidates_list
    texts = _candidate_texts(dialog)
    assert set(texts) == {"Alpha", "MarkerOnly", "Multi"}

    alpha = texts["Alpha"]
    assert alpha.splitlines()[0] == "Alpha / 可导入（ready）"
    assert f"路径：{(source / 'typeA' / 'Alpha').resolve()}" in alpha
    assert "类型：文件夹" in alpha
    assert "引擎：未识别" in alpha
    assert "建议 exe：Alpha.exe" in alpha

    marker = texts["MarkerOnly"]
    assert marker.splitlines()[0] == "MarkerOnly / 无主程序（no_exe）"
    assert "引擎：Unity" in marker
    assert "引擎标记：UnityPlayer.dll" in marker
    assert "建议 exe：—" in marker
    assert "没有可用的顶层 exe（仅凭引擎标记列为候选）" in marker

    multi = texts["Multi"]
    assert multi.splitlines()[0] == "Multi / 需要选择主程序（needs_exe_choice）"
    assert "建议 exe：Config.exe" in multi
    assert "排序理由：" in multi
    assert "需要选择主程序：2 个候选 exe（Config.exe, Start.exe）" in multi

    # Selecting the other root swaps the candidate list.
    dialog._roots_list.setCurrentRow(root_b_row)
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    gamma = dialog._candidates_list.item(0).text()
    assert gamma.splitlines()[0] == "Gamma / 可导入（ready）"
    assert "建议 exe：Launch.exe" in gamma
    assert dialog._candidates_hint_label.text() == "「typeB」的候选：1 个（新增 1 / 已存在 0）"

    # Select none / select all / a single checkbox all drive the imported roots.
    dialog._select_none_button.click()
    qapp.processEvents()
    assert dialog._selected_root_paths() == []
    assert all(
        dialog._roots_list.item(row).checkState() == Qt.CheckState.Unchecked
        for row in range(dialog._roots_list.count())
    )
    assert dialog._selected_roots_label.text() == "已选 0 / 2 个根"

    dialog._select_all_button.click()
    qapp.processEvents()
    assert dialog._selected_root_paths() == [
        str((source / "typeA").resolve()),
        str((source / "typeB").resolve()),
    ]
    assert dialog._selected_roots_label.text() == "已选 2 / 2 个根"

    dialog._roots_list.item(root_b_row).setCheckState(Qt.CheckState.Unchecked)
    qapp.processEvents()
    assert dialog._selected_root_paths() == [str((source / "typeA").resolve())]
    assert dialog._selected_roots_label.text() == "已选 1 / 2 个根"

    # Analysis and selection are strictly read-only, on disk and in the catalog.
    assert _catalog_snapshot(env.context) == before_db
    assert _tree_snapshot(source) == before_tree


def test_container_depth_control_is_forwarded_to_the_preview(qapp, env, open_dialog) -> None:
    source = env.drive / "deep"
    _write(source / "container" / "category" / "Deep Game" / "Game.exe", b"deep")
    dialog = open_dialog(env.context)

    _analyze(qapp, dialog, source, depth=1)
    assert dialog.preview is not None
    assert dialog.preview.container_depth == 1
    assert dialog.preview.root_count == 0
    assert dialog._roots_list.count() == 0
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._status_label.text() == (
        "分析完成，但没有找到可导入的根建议。请检查来源文件夹或分类设置。"
    )

    dialog._depth_spin.setValue(2)
    qapp.processEvents()
    assert dialog.preview is None
    assert dialog._status_label.text() == "来源、分类或容器深度已更改，请重新点击「分析预览」。"
    assert dialog._depth_spin.isEnabled() is True

    dialog._analyze_button.click()
    qapp.processEvents()
    assert _wait_until(qapp, lambda: not dialog._analysis_running) is True
    assert dialog.preview is not None
    assert dialog.preview.container_depth == 2
    assert dialog.preview.root_paths == ((source / "container" / "category").resolve(),)
    assert dialog._roots_list.count() == 1
    assert "Deep Game" in dialog._candidates_list.item(0).text()


def test_confirm_import_indexes_all_direct_children_of_only_the_selected_root(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)

    root_b_row = _row_for_root(dialog, source / "typeB")
    dialog._roots_list.item(root_b_row).setCheckState(Qt.CheckState.Unchecked)
    qapp.processEvents()

    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    assert len(questions) == 1
    assert questions[0]["title"] == "确认导入"
    assert questions[0]["default_button"] == QMessageBox.StandardButton.No
    assert questions[0]["buttons"] == (
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    )
    text = str(questions[0]["text"])
    assert "游戏" in text
    assert "新增根 1 / 复用已有根 0" in text
    assert "预览候选 3 个" in text
    assert str((source / "typeA").resolve()) in text
    assert str((source / "typeB").resolve()) not in text
    assert "直属条目" in text and "不只是预览候选" in text

    result = dialog.last_result
    assert result is not None
    assert (result.added_roots, result.reused_roots, result.failed_roots) == (1, 0, 0)
    assert (result.added_items, result.existing_items, result.indexed_items) == (5, 0, 5)
    assert result.skipped_roots == 1
    assert result.selected_root_paths == (str((source / "typeA").resolve()),)

    roots = env.context.library.list_roots("games")
    imported = next(root for root in roots if root.resolved_root == (source / "typeA").resolve())
    assert imported.id == result.root_ids[0]
    assert all(root.resolved_root != (source / "typeB").resolve() for root in roots)
    items = [
        item for item in env.context.library.list_items("games") if item.root_id == imported.id
    ]
    # The scan indexed every direct child of typeA, including the loose file and
    # the ordinary folder that were never previewed as game candidates.
    assert sorted(item.name for item in items) == [
        "Alpha",
        "MarkerOnly",
        "Multi",
        "Notes",
        "loose.txt",
    ]

    status = dialog._status_label.text()
    assert "导入完成" in status
    assert "新增根 1，复用根 0" in status
    assert "新增条目 5，已有条目 0（扫描刷新 5）" in status
    assert "失败 0，跳过 1" in status

    # The preview is refreshed after the import: typeA is now an existing root
    # and its candidates are existing, while the unselected typeB stays new.
    # typeB was unticked by the user and is not selected, so it stays unticked.
    refreshed = dialog.preview
    assert refreshed is not None
    by_path = {str(root.path): root for root in refreshed.roots}
    root_a = by_path[str((source / "typeA").resolve())]
    root_b = by_path[str((source / "typeB").resolve())]
    assert root_a.existing is True
    assert root_b.existing is False
    assert all(candidate.existing for candidate in root_a.candidates)
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeA")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeB")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.currentRow() == _row_for_root(dialog, source / "typeA")
    root_a_text = dialog._roots_list.item(_row_for_root(dialog, source / "typeA")).text()
    assert "typeA / 已存在根（将复用）" in root_a_text
    assert "3 个候选 / 新增 0 / 已存在 3" in root_a_text
    assert dialog._candidates_hint_label.text() == "「typeA」的候选：3 个（新增 0 / 已存在 3）"
    alpha = _candidate_texts(dialog)["Alpha"]
    assert alpha.splitlines()[0] == "Alpha / 已存在（existing）"
    assert "已在馆藏中（条目 #" in alpha
    assert dialog.isVisible() is True


def test_refresh_after_import_keeps_unchecked_roots_and_the_current_root(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    root_a = str((source / "typeA").resolve())
    root_b = str((source / "typeB").resolve())

    # The user unticks typeB (which will not be imported) and keeps it as the
    # current root, then imports only typeA.
    row_b = _row_for_root(dialog, source / "typeB")
    dialog._roots_list.item(row_b).setCheckState(Qt.CheckState.Unchecked)
    dialog._roots_list.setCurrentRow(row_b)
    qapp.processEvents()
    assert dialog._selected_root_paths() == [root_a]
    assert dialog._candidates_hint_label.text() == "「typeB」的候选：1 个（新增 1 / 已存在 0）"

    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    assert dialog._importing is True
    assert dialog._confirm_button.isEnabled() is False
    _wait_for_import(qapp, dialog)

    result = dialog.last_result
    assert result is not None
    assert result.selected_root_paths == (root_a,)
    # Imported + now existing → Unchecked; user-unchecked and unselected → still
    # Unchecked; and the current root is still typeB rather than row 0.
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeA")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeB")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.currentRow() == _row_for_root(dialog, source / "typeB")
    assert dialog._candidates_hint_label.text() == "「typeB」的候选：1 个（新增 1 / 已存在 0）"
    assert dialog._selected_root_paths() == []

    # Ticking typeB again and importing it keeps typeA's state as it was.
    dialog._roots_list.item(_row_for_root(dialog, source / "typeB")).setCheckState(
        Qt.CheckState.Checked
    )
    qapp.processEvents()
    assert dialog._selected_root_paths() == [root_b]
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    result = dialog.last_result
    assert result is not None
    assert result.selected_root_paths == (root_b,)
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeB")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.item(_row_for_root(dialog, source / "typeA")).checkState() == (
        Qt.CheckState.Unchecked
    )
    assert dialog._roots_list.currentRow() == _row_for_root(dialog, source / "typeB")
    assert dialog._candidates_hint_label.text() == "「typeB」的候选：1 个（新增 0 / 已存在 1）"


def test_existing_root_and_candidates_are_marked_and_reused(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = env.drive / "imports"
    _write(source / "typeA" / "Alpha" / "Alpha.exe", b"alpha")
    _write(source / "typeA" / "Beta" / "Beta.exe", b"beta")
    existing_root = env.context.library.add_root("games", source / "typeA")
    env.context.library.scan()
    items = {item.name: item for item in env.context.library.list_items("games")}
    roots_before = env.context.library.list_roots("games")
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)

    preview = dialog.preview
    assert preview is not None
    assert preview.root_count == 1
    assert preview.roots[0].existing is True
    assert preview.roots[0].existing_root_id == existing_root.id
    assert [candidate.name for candidate in preview.roots[0].candidates] == ["Alpha", "Beta"]
    assert all(candidate.existing for candidate in preview.roots[0].candidates)

    assert dialog._roots_list.count() == 1
    root_text = dialog._roots_list.item(0).text()
    assert root_text.splitlines()[0] == "typeA / 已存在根（将复用）"
    assert root_text.splitlines()[1] == "2 个候选 / 新增 0 / 已存在 2"
    assert dialog._summary_label.text() == (
        "根建议 1（新增 0 / 已存在 1） / 候选 2（新增 0 / 已存在 2 / 多候选 0 / 无主程序 0）"
    )
    alpha = _candidate_texts(dialog)["Alpha"]
    assert alpha.splitlines()[0] == "Alpha / 已存在（existing）"
    assert f"已在馆藏中（条目 #{items['Alpha'].id}）" in alpha

    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)
    assert "新增根 0 / 复用已有根 1" in str(questions[0]["text"])

    result = dialog.last_result
    assert result is not None
    assert (result.added_roots, result.reused_roots, result.failed_roots) == (0, 1, 0)
    assert (result.added_items, result.existing_items, result.indexed_items) == (0, 2, 2)
    assert result.skipped_roots == 0
    assert result.root_ids == (existing_root.id,)
    assert dialog._status_label.text() == (
        "导入完成：新增根 0，复用根 1；新增条目 0，已有条目 2（扫描刷新 2）；失败 0，跳过 0。"
        "\n已为 2 个游戏写入默认启动方式。"
    )
    assert result.game_actions_created == 2
    # The root is reused rather than added again (last_scan_at is refreshed).
    assert [(root.id, root.last_known_path) for root in roots_before] == [
        (root.id, root.last_known_path) for root in env.context.library.list_roots("games")
    ]
    assert sorted(item.name for item in env.context.library.list_items("games")) == [
        "Alpha",
        "Beta",
    ]


def test_declining_the_confirmation_leaves_the_catalog_and_files_untouched(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    before_db = _catalog_snapshot(env.context)
    before_tree = _tree_snapshot(source)

    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.No)
    dialog._confirm_button.click()
    qapp.processEvents()

    assert len(questions) == 1
    assert questions[0]["title"] == "确认导入"
    assert questions[0]["default_button"] == QMessageBox.StandardButton.No
    text = str(questions[0]["text"])
    assert "直属条目" in text and "不只是预览候选" in text
    assert str((source / "typeA").resolve()) in text
    assert str((source / "typeB").resolve()) in text
    assert "新增根 2 / 复用已有根 0" in text
    assert "预览候选 4 个" in text

    assert dialog._status_label.text() == "已取消导入，没有写入任何内容。"
    assert dialog.isVisible() is True
    assert dialog.preview is not None
    assert dialog._roots_list.count() == 2
    assert dialog.last_result is None
    assert _catalog_snapshot(env.context) == before_db
    assert _tree_snapshot(source) == before_tree


def test_confirm_with_an_empty_selection_reports_an_error_and_writes_nothing(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    before_db = _catalog_snapshot(env.context)

    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._select_none_button.click()
    qapp.processEvents()
    assert dialog._selected_root_paths() == []
    assert dialog._confirm_button.isEnabled() is True

    dialog._confirm_button.click()
    qapp.processEvents()

    assert questions == []
    assert dialog._status_label.text() == "请先勾选至少一个要导入的根。"
    assert dialog.isVisible() is True
    assert dialog.preview is not None
    assert dialog.last_result is None
    assert _catalog_snapshot(env.context) == before_db


def test_changing_inputs_discards_the_old_preview_and_requires_reanalysis(
    qapp, env, open_dialog
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    assert dialog.preview is not None
    assert dialog._roots_list.count() == 2

    dialog._category_combo.setCurrentIndex(dialog._category_combo.findData("images"))
    qapp.processEvents()
    assert dialog.preview is None
    assert dialog._roots_list.count() == 0
    assert dialog._candidates_list.count() == 0
    assert dialog._candidates_hint_label.text() == "在左侧选择一个根以查看它的候选。"
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._select_all_button.isEnabled() is False
    assert dialog._summary_label.text() == "尚未分析。选择来源文件夹与分类后点击「分析预览」。"
    assert dialog._status_label.text() == "来源、分类或容器深度已更改，请重新点击「分析预览」。"
    assert dialog._depth_spin.isEnabled() is False

    dialog._category_combo.setCurrentIndex(dialog._category_combo.findData("games"))
    qapp.processEvents()
    assert dialog._depth_spin.isEnabled() is True
    _analyze(qapp, dialog, source)
    assert dialog.preview is not None
    assert dialog._roots_list.count() == 2

    dialog._source_edit.setText(str(env.drive / "other-source"))
    qapp.processEvents()
    assert dialog.preview is None
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._status_label.text() == "来源、分类或容器深度已更改，请重新点击「分析预览」。"


def test_changing_inputs_after_a_successful_import_clears_last_result(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)
    assert dialog.last_result is not None
    assert dialog.preview is not None

    dialog._depth_spin.setValue(2)
    qapp.processEvents()

    assert dialog.preview is None
    assert dialog.last_result is None
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._status_label.text() == "来源、分类或容器深度已更改，请重新点击「分析预览」。"


def test_clearing_the_preview_clears_last_result(qapp, env, open_dialog, monkeypatch) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)
    assert dialog.last_result is not None

    dialog._clear_preview()
    qapp.processEvents()

    assert dialog.preview is None
    assert dialog.last_result is None


def test_a_failed_import_clears_the_previous_successful_result(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    dialog._roots_list.item(_row_for_root(dialog, source / "typeB")).setCheckState(
        Qt.CheckState.Unchecked
    )
    qapp.processEvents()
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)
    first = dialog.last_result
    assert first is not None
    assert (first.added_roots, first.reused_roots) == (1, 0)

    # Tick the imported root again and make the next confirmed import fail.
    dialog._roots_list.item(_row_for_root(dialog, source / "typeA")).setCheckState(
        Qt.CheckState.Checked
    )
    qapp.processEvents()
    assert dialog._selected_root_paths() == [str((source / "typeA").resolve())]

    def failing(_preview, _selected, _library, *, exe_choices=None):
        raise LibraryError("database is locked")

    monkeypatch.setattr(dialog_module, "apply_import", failing)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    assert dialog._status_label.text() == "导入失败：database is locked"
    assert dialog.last_result is None
    assert dialog.preview is not None
    assert dialog._confirm_button.isEnabled() is True


# ------------------------------------------------------------------ errors
def test_analyze_error_is_shown_in_the_status_label_and_the_dialog_can_retry(
    qapp, env, open_dialog
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    missing = env.drive / "does-not-exist"
    _analyze(qapp, dialog, missing)

    assert dialog.isVisible() is True
    status = dialog._status_label.text()
    assert status.startswith("分析预览失败：")
    assert "does not exist" in status
    assert "<path>" in status
    assert str(missing) not in status
    assert dialog.preview is None
    assert dialog._roots_list.count() == 0
    assert dialog._summary_label.text() == "尚未分析。选择来源文件夹与分类后点击「分析预览」。"
    assert dialog._analyze_button.isEnabled() is True
    assert dialog._confirm_button.isEnabled() is False

    _analyze(qapp, dialog, source)
    assert dialog.preview is not None
    assert dialog._status_label.text() == "分析完成：2 个根建议，4 个候选。"
    assert dialog._roots_list.count() == 2


@pytest.mark.parametrize(
    "error",
    [
        ImportPreviewError("preview refused the selection"),
        LibraryError("database is locked"),
    ],
)
def test_import_errors_are_shown_in_the_status_label_and_the_dialog_can_retry(
    qapp, env, open_dialog, monkeypatch, error
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    before_db = _catalog_snapshot(env.context)
    real_apply = dialog_module.apply_import
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)

    def broken(_preview, _selected, _library, *, exe_choices=None):
        raise error

    monkeypatch.setattr(dialog_module, "apply_import", broken)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    assert dialog.isVisible() is True
    assert dialog._status_label.text() == f"导入失败：{error}"
    assert dialog.preview is not None
    assert dialog._roots_list.count() == 2
    assert dialog._confirm_button.isEnabled() is True
    assert dialog.last_result is None
    assert _catalog_snapshot(env.context) == before_db

    # The dialog stays usable after the failure and a retry succeeds.
    monkeypatch.setattr(dialog_module, "apply_import", real_apply)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)
    assert dialog.last_result is not None
    assert "导入完成" in dialog._status_label.text()
    assert len(env.context.library.list_roots("games")) == 3


def test_import_failure_details_are_listed_in_the_summary(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    type_b = (source / "typeB").resolve()
    # The second root disappears between preview and confirmation: apply_import
    # records this as an ImportFailure and continues with the other root.
    shutil.rmtree(type_b)
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    result = dialog.last_result
    assert result is not None
    assert (result.added_roots, result.reused_roots) == (1, 0)
    assert result.added_items == 5
    assert result.failed_roots == 1
    failure = result.failures[0]
    assert failure.root_path == str(type_b)
    assert failure.message
    status = dialog._status_label.text()
    assert (
        "导入完成：新增根 1，复用根 0；新增条目 5，已有条目 0（扫描刷新 5）；失败 1，跳过 0。"
        in status
    )
    assert f"失败详情：{type_b} — {failure.message}" in status
    assert dialog.isVisible() is True
    refreshed = dialog.preview
    assert refreshed is not None
    assert refreshed.root_count == 1
    assert refreshed.roots[0].existing is True


# ------------------------------------------------------------------ non-game category and language
def test_non_game_category_previews_direct_entries_and_archives(qapp, env, open_dialog) -> None:
    source = env.drive / "media-src"
    _write(source / "album" / "one.png", b"png")
    _write(source / "cover.jpg", b"jpg")
    _write(source / "pack.zip", b"zip")
    dialog = open_dialog(env.context)
    dialog._category_combo.setCurrentIndex(dialog._category_combo.findData("images"))
    qapp.processEvents()
    assert dialog._depth_spin.isEnabled() is False

    _analyze(qapp, dialog, source, category="images")
    preview = dialog.preview
    assert preview is not None
    assert preview.category == "images"
    assert preview.root_count == 1
    assert preview.root_paths == (source.resolve(),)
    assert [candidate.name for candidate in preview.roots[0].candidates] == [
        "album",
        "cover.jpg",
        "pack.zip",
    ]
    assert dialog._roots_list.count() == 1
    root_text = dialog._roots_list.item(0).text()
    assert root_text.splitlines()[0] == "media-src / 新增根"
    assert root_text.splitlines()[1] == "3 个候选 / 新增 3 / 已存在 0"

    texts = _candidate_texts(dialog)
    assert texts["pack.zip"].splitlines()[0] == "pack.zip / 可导入（ready）"
    assert "类型：zip" in texts["pack.zip"]
    assert "压缩包：不会自动解压" in texts["pack.zip"]
    assert "引擎：" not in texts["pack.zip"]
    assert "建议 exe：" not in texts["pack.zip"]
    assert "类型：文件夹" in texts["album"]
    assert "压缩包" not in texts["album"]

    dialog._select_none_button.click()
    qapp.processEvents()
    assert dialog._selected_root_paths() == []
    assert dialog._confirm_button.isEnabled() is True


def test_english_catalog_is_used_when_the_interface_language_is_english(
    qapp, env, open_dialog
) -> None:
    env.context.translator.set_language("en")
    dialog = open_dialog(env.context)

    assert dialog.windowTitle() == "Import preview"
    assert dialog._source_edit.placeholderText() == "Choose or paste a source folder to preview…"
    assert dialog._analyze_button.text() == "Analyze preview"
    assert dialog._confirm_button.text() == "Confirm import"
    assert dialog._select_all_button.text() == "Select all"
    assert dialog._select_none_button.text() == "Select none"
    assert dialog._summary_label.text() == (
        "Nothing analyzed yet. Choose a source folder and category, then click Analyze preview."
    )
    assert (
        dialog._candidates_hint_label.text() == "Select a root on the left to see its candidates."
    )

    source = _make_sample(env)
    _analyze(qapp, dialog, source)
    assert dialog._summary_label.text() == (
        "Proposed roots 2 (new 2 / existing 0) / candidates 4 "
        "(new 4 / existing 0 / choose exe 1 / no exe 1)"
    )
    root_text = dialog._roots_list.item(0).text()
    assert root_text.splitlines()[0] == "typeA / New root"
    assert root_text.splitlines()[1] == "3 candidate(s) / new 3 / existing 0"
    texts = _candidate_texts(dialog)
    assert texts["Alpha"].splitlines()[0] == "Alpha / Ready (ready)"
    assert "Suggested exe: Alpha.exe" in texts["Alpha"]
    assert "Engine: Unrecognized" in texts["Alpha"]
    assert texts["Multi"].splitlines()[0] == "Multi / Choose exe (needs_exe_choice)"
    assert (
        "Main executable needs a choice: 2 candidate exe(s) (Config.exe, Start.exe)"
        in (texts["Multi"])
    )
    assert texts["MarkerOnly"].splitlines()[0] == "MarkerOnly / No exe (no_exe)"
    assert dialog._status_label.text() == ("Analysis complete: 2 proposed root(s), 4 candidate(s).")


# ------------------------------------------------------------------ background worker lifecycle
def test_analysis_runs_in_background_and_close_cancels_it(qapp, env, monkeypatch) -> None:
    source = _make_sample(env)
    real_preview = dialog_module.preview_import
    started = threading.Event()
    release = threading.Event()
    stopped = threading.Event()

    def slow(source_dir, category, library, *, container_depth=1, cancel=None):
        started.set()
        assert cancel is not None
        while not cancel():
            if release.wait(0.01):
                break
        stopped.set()
        # With cancel() already true the real service raises immediately, which
        # proves a closed dialog does not scan any more candidates.
        return real_preview(
            source_dir, category, library, container_depth=container_depth, cancel=cancel
        )

    monkeypatch.setattr(dialog_module, "preview_import", slow)
    dialog = ImportPreviewDialog(env.context)
    dialog.show()
    qapp.processEvents()
    dialog._source_edit.setText(str(source))
    dialog._analyze_button.click()
    assert started.wait(5.0) is True

    assert dialog._analysis_running is True
    assert dialog._analysis_worker is not None
    assert dialog._analyze_button.isEnabled() is False
    assert dialog._source_edit.isEnabled() is False
    assert dialog._choose_button.isEnabled() is False
    assert dialog._category_combo.isEnabled() is False
    assert dialog._depth_spin.isEnabled() is False
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._select_all_button.isEnabled() is False
    assert dialog._select_none_button.isEnabled() is False
    assert dialog._summary_label.text() == "正在分析预览…"
    assert dialog._status_label.text() == "正在分析预览…"
    worker = dialog._analysis_worker
    assert worker is not None
    assert worker.cancelled is False

    dialog.close()
    qapp.processEvents()
    assert dialog._closing is True
    assert worker.cancelled is True
    assert _wait_until(qapp, lambda: stopped.is_set()) is True
    # The worker stopped because of the cancel request, not because the test
    # released the event it was waiting on.
    assert release.is_set() is False
    assert _wait_until(qapp, lambda: not dialog._analysis_running) is True
    qapp.processEvents()

    # The cancelled worker's result never touches the UI.
    assert dialog.preview is None
    assert dialog._roots_list.count() == 0
    assert dialog._candidates_list.count() == 0
    dialog.deleteLater()
    qapp.processEvents()


def test_deleted_dialog_is_not_touched_by_a_late_analysis_result(qapp, env, monkeypatch) -> None:
    source = _make_sample(env)
    real_preview = dialog_module.preview_import
    started = threading.Event()
    release = threading.Event()
    done = threading.Event()

    def slow(source_dir, category, library, *, container_depth=1, cancel=None):
        started.set()
        assert release.wait(5.0) is True
        preview = real_preview(
            source_dir, category, library, container_depth=container_depth, cancel=cancel
        )
        done.set()
        return preview

    monkeypatch.setattr(dialog_module, "preview_import", slow)
    dialog = ImportPreviewDialog(env.context)
    dialog.show()
    qapp.processEvents()
    dialog._source_edit.setText(str(source))
    dialog._analyze_button.click()
    assert started.wait(5.0) is True

    dialog.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert isValid(dialog) is False

    release.set()
    assert done.wait(5.0) is True
    for _ in range(20):
        qapp.processEvents()
        time.sleep(0.01)
    # No exception was raised while the worker delivered its result to the
    # destroyed dialog; the pool simply dropped the queued signal.


def test_confirmed_import_and_refresh_run_off_the_ui_thread(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    main_thread = threading.get_ident()
    seen: dict[str, object] = {}
    started = threading.Event()
    release = threading.Event()
    real_apply = dialog_module.apply_import
    real_preview = dialog_module.preview_import

    def blocking_apply(preview, selected, library, *, exe_choices=None):
        seen["apply_thread"] = threading.get_ident()
        seen["exe_choices"] = exe_choices
        started.set()
        assert release.wait(5.0) is True
        return real_apply(preview, selected, library, exe_choices=exe_choices)

    def recording_preview(source_dir, category, library, *, container_depth=1, cancel=None):
        seen["preview_thread"] = threading.get_ident()
        seen["cancel"] = cancel
        return real_preview(
            source_dir, category, library, container_depth=container_depth, cancel=cancel
        )

    monkeypatch.setattr(dialog_module, "apply_import", blocking_apply)
    monkeypatch.setattr(dialog_module, "preview_import", recording_preview)
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    assert started.wait(5.0) is True
    qapp.processEvents()

    # The GUI thread keeps processing events while the confirmed import runs.
    ticks: list[str] = []
    QTimer.singleShot(0, lambda: ticks.append("tick"))
    qapp.processEvents()
    assert ticks == ["tick"]
    assert dialog._importing is True
    assert dialog._import_applied is False
    assert dialog._confirm_button.isEnabled() is False
    assert dialog._analyze_button.isEnabled() is False
    assert dialog._close_button.isEnabled() is False
    assert dialog._status_label.text() == "正在导入并扫描所选根目录…"

    # Closing is refused until the confirmed write/scan has finished.
    dialog.close()
    qapp.processEvents()
    assert dialog.isVisible() is True
    assert dialog._closing is False
    assert dialog._importing is True

    release.set()
    _wait_for_import(qapp, dialog)
    assert seen["apply_thread"] != main_thread
    assert seen["preview_thread"] != main_thread
    assert callable(seen["cancel"])
    result = dialog.last_result
    assert result is not None
    assert (result.added_roots, result.reused_roots) == (2, 0)
    assert dialog.preview is not None
    assert dialog._confirm_button.isEnabled() is True
    assert dialog._close_button.isEnabled() is True


def test_closing_during_the_post_import_refresh_cancels_only_the_refresh(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    started = threading.Event()
    stopped = threading.Event()
    real_preview = dialog_module.preview_import

    def slow_refresh(source_dir, category, library, *, container_depth=1, cancel=None):
        started.set()
        assert cancel is not None
        while not cancel():
            time.sleep(0.01)
        stopped.set()
        return real_preview(
            source_dir, category, library, container_depth=container_depth, cancel=cancel
        )

    monkeypatch.setattr(dialog_module, "preview_import", slow_refresh)
    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    assert started.wait(5.0) is True
    assert _wait_until(qapp, lambda: dialog._import_applied) is True
    # The write/scan is done, so the dialog may close; only the read-only
    # refresh is cancelled.
    assert dialog._importing is True
    assert dialog._close_button.isEnabled() is True

    dialog.close()
    qapp.processEvents()
    assert dialog._closing is True
    assert dialog.isVisible() is False
    assert _wait_until(qapp, lambda: stopped.is_set()) is True
    assert _wait_until(qapp, lambda: not dialog._importing) is True
    qapp.processEvents()

    result = dialog.last_result
    assert result is not None
    assert (result.added_roots, result.reused_roots) == (2, 0)
    assert dialog._import_worker is None


def test_exe_combo_choice_is_used_for_the_default_game_action(
    qapp, env, open_dialog, monkeypatch
) -> None:
    source = _make_sample(env)
    dialog = open_dialog(env.context)
    _analyze(qapp, dialog, source)
    multi_row = next(
        row
        for row in range(dialog._candidates_list.count())
        if dialog._candidates_list.item(row).text().startswith("Multi / ")
    )
    dialog._candidates_list.setCurrentRow(multi_row)
    qapp.processEvents()
    assert dialog._exe_row.isVisible() is True
    assert [dialog._exe_combo.itemText(index) for index in range(dialog._exe_combo.count())] == [
        "Config.exe",
        "Start.exe",
    ]
    start_index = dialog._exe_combo.findText("Start.exe")
    assert start_index >= 0
    dialog._exe_combo.setCurrentIndex(start_index)
    qapp.processEvents()
    multi_item = dialog._candidates_list.item(multi_row)
    assert "建议 exe：Start.exe" in multi_item.text()
    assert "常见启动文件名" in multi_item.text()

    _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    dialog._confirm_button.click()
    qapp.processEvents()
    _wait_for_import(qapp, dialog)

    result = dialog.last_result
    assert result is not None
    assert result.game_actions_created >= 1
    multi_item_model = next(
        item for item in env.context.library.list_items("games") if item.name == "Multi"
    )
    actions = env.context.games.list_actions(multi_item_model.id)
    assert [action.executable_relative_path for action in actions] == ["Start.exe"]
    assert actions[0].is_default is True
