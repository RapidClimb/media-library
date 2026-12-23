"""Real offscreen widget tests for the collection health dialog (schema v13)."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox
from shiboken6 import isValid

from media_library.app import bootstrap
from media_library.fingerprint_index import FingerprintRefreshReport
from media_library.maintenance import MaintenanceError, MaintenanceService
from media_library.ui.maintenance_dialog import MaintenanceDialog


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    drive.mkdir()
    resolver = resolver_class({"HOME": home, "VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver, online_metadata=False)
    maintenance = MaintenanceService(
        context.database, resolver=context.library.resolver, library=context.library
    )
    return SimpleNamespace(
        context=context,
        resolver=resolver,
        maintenance=maintenance,
        home=home,
        drive=drive,
    )


def _find_item(env: SimpleNamespace, name: str):
    return next(item for item in env.context.library.list_items("all") if item.name == name)


def _add_games_root(env: SimpleNamespace):
    games_dir = env.drive / "games"
    games_dir.mkdir()
    root = env.context.library.add_root("games", games_dir)
    return root, games_dir


def _prepare_missing_candidate(env: SimpleNamespace) -> SimpleNamespace:
    """Scan an old item, rename it, rescan, and fingerprint the new candidate."""
    root, games_dir = _add_games_root(env)
    _write(games_dir / "Old Game" / "Game.exe", b"identical game payload")
    env.context.library.scan()
    source = _find_item(env, "Old Game")
    env.maintenance.compute_fingerprint(source.id)
    (games_dir / "Old Game").rename(games_dir / "New Game")
    env.context.library.scan()
    candidate = _find_item(env, "New Game")
    env.maintenance.compute_fingerprint(candidate.id)
    return SimpleNamespace(
        root=root,
        games_dir=games_dir,
        source_id=source.id,
        candidate_id=candidate.id,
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


def _close_dialog(qapp, dialog: MaintenanceDialog) -> None:
    dialog.close()
    qapp.processEvents()
    _wait_until(qapp, lambda: not dialog._fingerprint_running)
    qapp.processEvents()
    dialog.deleteLater()
    qapp.processEvents()


def _row_for_root(dialog: MaintenanceDialog, root_id: int) -> int:
    for row in range(dialog._roots_list.count()):
        value = dialog._roots_list.item(row).data(Qt.ItemDataRole.UserRole)
        if value == root_id:
            return row
    raise AssertionError(f"root {root_id} is not listed")


def _choose_yes(monkeypatch) -> list[tuple[str, str]]:
    questions: list[tuple[str, str]] = []

    def confirm(_parent, title: str, text: str, *_args, **_kwargs):
        questions.append((title, text))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    return questions


def _relink_via_dialog(qapp, monkeypatch, dialog: MaintenanceDialog) -> None:
    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes
    )
    dialog._relink_button.click()
    qapp.processEvents()


@pytest.fixture
def env(tmp_path, resolver_class) -> SimpleNamespace:
    return _make_env(tmp_path, resolver_class)


@pytest.fixture
def open_dialog(qapp):
    opened: list[MaintenanceDialog] = []

    def _open(context) -> MaintenanceDialog:
        widget = MaintenanceDialog(context)
        widget.show()
        qapp.processEvents()
        opened.append(widget)
        return widget

    yield _open
    for widget in opened:
        _close_dialog(qapp, widget)


# ------------------------------------------------------------------ overview and lists
def test_dialog_shows_root_health_missing_item_and_fingerprint_overview(
    qapp, env, open_dialog
) -> None:
    prepared = _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)

    assert dialog.objectName() == "maintenanceDialog"
    assert dialog.windowTitle() == "文件与目录体检"
    assert dialog.isModal() is True
    # The dialog can now fit a 1280x720 logical screen (available height 680).
    assert dialog.minimumWidth() == 1000
    assert dialog.minimumHeight() == 640

    health = env.maintenance.list_root_health()
    # Five seeded home folders plus the games root on the fake volume drive.
    assert len(health) == 6
    assert {entry.state for entry in health} == {"online"}
    assert dialog._roots_list.count() == len(health)

    root_row = _row_for_root(dialog, prepared.root.id)
    root_text = dialog._roots_list.item(root_row).text()
    assert "游戏 / 在线" in root_text
    assert str(prepared.games_dir.resolve()) in root_text
    assert "相对路径：games" in root_text
    assert "Fake VOL1" in root_text
    assert dialog._roots_summary_label.text() == "根目录：在线 6 / 卷未连接 0 / 路径缺失 0"

    assert dialog._missing_list.count() == 1
    missing_lines = dialog._missing_list.item(0).text().splitlines()
    assert "Old Game" in missing_lines[0]
    assert "游戏" in missing_lines[0]
    assert "旧路径：" in missing_lines[1] and "Old Game" in missing_lines[1]
    assert "缺失时间：" in missing_lines[2] and "未知" not in missing_lines[2]
    assert dialog._missing_summary_label.text() == "缺失条目：1"

    assert "已建 2 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 0" in dialog._fingerprint_summary_label.text()
    assert dialog._fingerprint_section_summary_label.text() == "已建 2 / 共 2 / 待建 0"

    assert dialog._history_list.count() == 0
    assert dialog._candidates_list.count() == 0
    # Nothing is selected automatically, so every row-dependent action is disabled.
    assert dialog._missing_list.currentRow() == -1
    assert dialog._find_candidates_button.isEnabled() is False
    assert dialog._relink_button.isEnabled() is False
    assert dialog._relocate_button.isEnabled() is False
    assert dialog._undo_button.isEnabled() is False
    assert dialog._fingerprint_button.isEnabled() is True
    assert dialog._fingerprint_cancel_button.isEnabled() is False


def test_root_rows_distinguish_path_missing_and_volume_offline(qapp, env, open_dialog) -> None:
    root, _games_dir = _add_games_root(env)
    extra = env.drive / "extra"
    extra.mkdir()
    _write(extra / "Lost.bin", b"lost")
    extra_root = env.context.library.add_root("videos", extra)
    env.context.library.scan()
    extra.rename(env.drive / "extra-moved")
    env.context.library.scan()
    dialog = open_dialog(env.context)

    extra_row = _row_for_root(dialog, extra_root.id)
    assert "视频 / 路径缺失" in dialog._roots_list.item(extra_row).text()
    assert "路径缺失 1" in dialog._roots_summary_label.text()
    dialog._roots_list.setCurrentRow(extra_row)
    qapp.processEvents()
    assert dialog._relocate_button.isEnabled() is True

    # A healthy root cannot be relocated from this dialog.
    dialog._roots_list.setCurrentRow(_row_for_root(dialog, root.id))
    qapp.processEvents()
    assert dialog._relocate_button.isEnabled() is False

    # The volume going away is "volume offline", not a missing path.
    env.resolver.remove("VOL1")
    assert dialog._refresh_all() is True
    extra_row = _row_for_root(dialog, extra_root.id)
    assert "卷未连接" in dialog._roots_list.item(extra_row).text()
    assert dialog._roots_summary_label.text() == "根目录：在线 5 / 卷未连接 2 / 路径缺失 0"
    dialog._roots_list.setCurrentRow(extra_row)
    qapp.processEvents()
    assert dialog._relocate_button.isEnabled() is False


# ------------------------------------------------------------------ candidates and relink
def test_candidate_lookup_requires_manual_choice_and_relink_updates_the_ui(
    qapp, env, open_dialog, monkeypatch
) -> None:
    prepared = _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)

    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._find_candidates_button.isEnabled() is True
    assert dialog._candidate_hint_label.text() == "选择一条缺失条目后查找指纹一致的候选。"
    assert dialog._relink_button.isEnabled() is False

    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    # The candidate is never chosen automatically.
    assert dialog._candidates_list.currentRow() == -1
    assert dialog._relink_button.isEnabled() is False
    candidate_lines = dialog._candidates_list.item(0).text().splitlines()
    assert "New Game" in candidate_lines[0]
    assert "新路径：" in candidate_lines[1] and "New Game" in candidate_lines[1]
    assert "根目录：" in candidate_lines[2]
    assert "同一根目录" in candidate_lines[3] and "大小：" in candidate_lines[3]
    assert "指纹：tree-v1 " in candidate_lines[4]
    assert "找到 1 个候选" in dialog._candidate_hint_label.text()

    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._relink_button.isEnabled() is True

    # Declining the confirmation leaves the catalog untouched.
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    dialog._relink_button.click()
    qapp.processEvents()
    assert dialog._missing_list.count() == 1
    assert dialog._candidates_list.count() == 1
    assert dialog._history_list.count() == 0
    assert len(env.context.library.list_items("games")) == 2

    questions = _choose_yes(monkeypatch)
    dialog._relink_button.click()
    qapp.processEvents()
    assert questions and questions[0][0] == "确认归位"
    assert "Old Game" in questions[0][1] and "New Game" in questions[0][1]
    assert "tree-v1" in questions[0][1]

    assert dialog._missing_list.count() == 0
    assert dialog._candidates_list.count() == 0
    assert dialog._missing_summary_label.text() == "缺失条目：0"
    assert "已归位「Old Game」" in dialog._status_label.text()
    assert dialog._history_list.count() == 1
    history_text = dialog._history_list.item(0).text()
    # The target label follows the item's current (relinked) name.
    assert "条目归位" in history_text and "New Game" in history_text
    assert "可撤销" in history_text

    games = env.context.library.list_items("games")
    assert [item.id for item in games] == [prepared.source_id]
    relinked = games[0]
    assert relinked.name == "New Game"
    assert relinked.availability == "available"
    assert relinked.is_missing is False
    assert relinked.missing_at is None
    assert env.maintenance.get_fingerprint(prepared.source_id) is not None
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is None
    assert "已建 1 / 共 1" in dialog._fingerprint_summary_label.text()
    assert dialog._relink_button.isEnabled() is False


def test_find_candidates_without_a_fingerprint_hints_and_invalid_source_shows_error(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Lonely.bin", b"lonely")
    env.context.library.scan()
    (games_dir / "Lonely.bin").unlink()
    env.context.library.scan()
    dialog = open_dialog(env.context)

    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 0
    assert "没有找到指纹一致的候选" in dialog._candidate_hint_label.text()
    assert dialog._relink_button.isEnabled() is False
    assert dialog._missing_summary_label.text() == "缺失条目：1"

    def broken(_item_id: int):
        raise MaintenanceError("The library item does not exist.")

    monkeypatch.setattr(dialog._maintenance, "find_relocation_candidates", broken)
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert "查找候选失败" in dialog._status_label.text()
    assert "The library item does not exist." in dialog._status_label.text()
    assert dialog.isVisible() is True


def test_relink_error_is_shown_in_the_status_label_and_the_dialog_stays_usable(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()

    def refuse(_item_id: int, _candidate_id: int) -> int:
        raise MaintenanceError("The candidate item already has user data (tags).")

    monkeypatch.setattr(dialog._maintenance, "relink_item", refuse)
    _choose_yes(monkeypatch)
    dialog._relink_button.click()
    qapp.processEvents()

    assert dialog.isVisible() is True
    assert "归位失败" in dialog._status_label.text()
    assert "already has user data (tags)" in dialog._status_label.text()
    assert dialog._missing_list.count() == 1
    assert dialog._missing_list.currentRow() == 0
    assert dialog._candidates_list.count() == 1
    assert dialog._candidates_list.currentRow() == 0
    assert dialog._relink_button.isEnabled() is True
    assert dialog._history_list.count() == 0
    assert len(env.context.library.list_items("games")) == 2


def test_relink_success_with_refresh_failure_keeps_the_refresh_error(
    qapp, env, open_dialog, monkeypatch
) -> None:
    prepared = _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()
    _choose_yes(monkeypatch)
    real_history = dialog._maintenance.list_history

    def broken_history():
        raise sqlite3.Error("history unavailable")

    monkeypatch.setattr(dialog._maintenance, "list_history", broken_history)
    dialog._relink_button.click()
    qapp.processEvents()

    status = dialog._status_label.text()
    assert status == "读取馆藏状态失败：history unavailable"
    assert "已归位" not in status
    # The relink itself was committed; only the follow-up refresh failed.
    by_id = {item.id: item for item in env.context.library.list_items("games")}
    assert by_id[prepared.source_id].name == "New Game"
    assert by_id[prepared.source_id].is_missing is False
    assert prepared.candidate_id not in by_id
    assert dialog._candidates_list.count() == 0

    # A later manual refresh recovers the lists and shows the committed state.
    monkeypatch.setattr(dialog._maintenance, "list_history", real_history)
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._status_label.text() == "已重新读取。"
    assert dialog._missing_list.count() == 0
    assert dialog._history_list.count() == 1


def test_find_candidates_failure_after_a_success_clears_stale_candidates(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    dialog._missing_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._relink_button.isEnabled() is True
    assert dialog._candidate_source_id is not None
    real_find = dialog._maintenance.find_relocation_candidates

    def broken(_item_id: int):
        raise MaintenanceError("The database is locked.")

    monkeypatch.setattr(dialog._maintenance, "find_relocation_candidates", broken)
    dialog._find_candidates_button.click()
    qapp.processEvents()

    assert "查找候选失败" in dialog._status_label.text()
    assert "The database is locked." in dialog._status_label.text()
    assert dialog._candidates == []
    assert dialog._candidate_source_id is None
    assert dialog._candidates_list.count() == 0
    assert dialog._candidate_hint_label.text() == "选择一条缺失条目后查找指纹一致的候选。"
    assert dialog._relink_button.isEnabled() is False
    assert dialog._find_candidates_button.isEnabled() is True

    # The same missing item can be looked up again after the failure.
    monkeypatch.setattr(dialog._maintenance, "find_relocation_candidates", real_find)
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    assert "找到 1 个候选" in dialog._candidate_hint_label.text()


# ------------------------------------------------------------------ history and undo
def test_history_undo_restores_the_relinked_item_and_candidate(
    qapp, env, open_dialog, monkeypatch
) -> None:
    prepared = _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    _relink_via_dialog(qapp, monkeypatch, dialog)
    assert dialog._history_list.count() == 1
    assert dialog._undo_button.isEnabled() is False

    dialog._history_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._undo_button.isEnabled() is True
    questions = _choose_yes(monkeypatch)
    dialog._undo_button.click()
    qapp.processEvents()

    assert questions and questions[0][0] == "撤销维护操作"
    assert "条目归位" in questions[0][1] and "New Game" in questions[0][1]
    assert "已撤销该维护操作" in dialog._status_label.text()
    history_text = dialog._history_list.item(0).text()
    assert "已撤销" in history_text and "可撤销" not in history_text
    assert dialog._history_list.currentRow() == 0
    assert dialog._undo_button.isEnabled() is False

    by_id = {item.id: item for item in env.context.library.list_items("games")}
    assert set(by_id) == {prepared.source_id, prepared.candidate_id}
    assert by_id[prepared.source_id].is_missing is True
    assert by_id[prepared.source_id].availability == "missing"
    assert by_id[prepared.candidate_id].name == "New Game"
    assert by_id[prepared.candidate_id].is_missing is False
    assert dialog._missing_list.count() == 1
    assert "Old Game" in dialog._missing_list.item(0).text()
    assert env.maintenance.get_fingerprint(prepared.candidate_id) is not None


def test_undo_error_keeps_the_history_record_active(qapp, env, open_dialog, monkeypatch) -> None:
    _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    _relink_via_dialog(qapp, monkeypatch, dialog)
    dialog._history_list.setCurrentRow(0)
    qapp.processEvents()

    def refuse(_history_id: int) -> None:
        raise MaintenanceError("Cannot undo: this library item has changed since that relocation.")

    monkeypatch.setattr(dialog._maintenance, "undo", refuse)
    _choose_yes(monkeypatch)
    dialog._undo_button.click()
    qapp.processEvents()
    assert "撤销失败" in dialog._status_label.text()
    assert "has changed since that relocation" in dialog._status_label.text()
    assert "可撤销" in dialog._history_list.item(0).text()
    assert dialog._undo_button.isEnabled() is True
    assert dialog._missing_list.count() == 0


def test_undo_success_with_refresh_failure_keeps_the_refresh_error(
    qapp, env, open_dialog, monkeypatch
) -> None:
    prepared = _prepare_missing_candidate(env)
    dialog = open_dialog(env.context)
    _relink_via_dialog(qapp, monkeypatch, dialog)
    dialog._history_list.setCurrentRow(0)
    qapp.processEvents()
    _choose_yes(monkeypatch)
    real_history = dialog._maintenance.list_history

    def broken_history():
        raise sqlite3.Error("history unavailable")

    monkeypatch.setattr(dialog._maintenance, "list_history", broken_history)
    dialog._undo_button.click()
    qapp.processEvents()

    status = dialog._status_label.text()
    assert status == "读取馆藏状态失败：history unavailable"
    assert "已撤销" not in status
    by_id = {item.id: item for item in env.context.library.list_items("games")}
    assert by_id[prepared.source_id].is_missing is True
    assert by_id[prepared.candidate_id].name == "New Game"

    monkeypatch.setattr(dialog._maintenance, "list_history", real_history)
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._status_label.text() == "已重新读取。"
    assert dialog._history_list.count() == 1
    assert "已撤销" in dialog._history_list.item(0).text()


# ------------------------------------------------------------------ root relocation
def test_relocate_path_missing_root_with_mocked_file_dialog_scans_and_keeps_item_ids(
    qapp, env, open_dialog, monkeypatch
) -> None:
    root, games_dir = _add_games_root(env)
    _write(games_dir / "Old Game" / "Game.exe", b"content")
    env.context.library.scan()
    source = _find_item(env, "Old Game")
    moved = env.drive / "games-moved"
    games_dir.rename(moved)
    env.context.library.scan()
    dialog = open_dialog(env.context)

    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "path_missing"
    dialog._roots_list.setCurrentRow(_row_for_root(dialog, root.id))
    qapp.processEvents()
    assert dialog._relocate_button.isEnabled() is True
    assert "路径缺失 1" in dialog._roots_summary_label.text()

    # Cancelling the folder picker changes nothing.
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "")
    dialog._relocate_button.click()
    qapp.processEvents()
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "path_missing"
    assert dialog._history_list.count() == 0

    # A folder on a volume the resolver does not know raises MaintenanceError.
    outside = env.drive.parent / "unmounted"
    outside.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(outside))
    _choose_yes(monkeypatch)
    dialog._relocate_button.click()
    qapp.processEvents()
    assert "重新定位根目录失败" in dialog._status_label.text()
    assert "Could not identify the folder's volume" in dialog._status_label.text()
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "path_missing"
    assert dialog._history_list.count() == 0
    assert dialog.isVisible() is True
    assert dialog._relocate_button.isEnabled() is True

    seen: dict[str, str] = {}

    def picker(_parent, title: str, start: str, *_args, **_kwargs) -> str:
        seen["title"] = title
        seen["start"] = start
        return str(moved)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", picker)
    questions = _choose_yes(monkeypatch)
    dialog._relocate_button.click()
    qapp.processEvents()

    assert seen["title"] == "选择根目录的新位置"
    assert seen["start"] == str(env.drive.resolve())
    assert questions and questions[0][0] == "重新定位根目录"
    assert str(moved) in questions[0][1]
    assert "游戏" in questions[0][1]

    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "online"
    assert Path(health[root.id].resolved_root) == moved.resolve()
    assert health[root.id].relative_path == "games-moved"
    games = env.context.library.list_items("games")
    assert [item.id for item in games] == [source.id]
    assert games[0].availability == "available"
    assert Path(games[0].full_path) == moved.resolve() / "Old Game"
    assert "已重新定位并重新扫描" in dialog._status_label.text()
    assert "在线" in dialog._roots_list.item(_row_for_root(dialog, root.id)).text()
    assert "路径缺失 0" in dialog._roots_summary_label.text()
    assert dialog._missing_list.count() == 0
    assert dialog._relocate_button.isEnabled() is False
    assert dialog._history_list.count() == 1
    history_text = dialog._history_list.item(0).text()
    assert "根目录重定位" in history_text and "游戏 根目录" in history_text

    # Undoing the record points the root back at the old (still absent) folder.
    dialog._history_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._undo_button.isEnabled() is True
    _choose_yes(monkeypatch)
    dialog._undo_button.click()
    qapp.processEvents()
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "path_missing"
    assert "已撤销" in dialog._history_list.item(0).text()
    assert "路径缺失 1" in dialog._roots_summary_label.text()
    assert dialog._relocate_button.isEnabled() is True


def test_relocate_success_with_refresh_failure_keeps_the_refresh_error(
    qapp, env, open_dialog, monkeypatch
) -> None:
    root, games_dir = _add_games_root(env)
    _write(games_dir / "Old Game" / "Game.exe", b"content")
    env.context.library.scan()
    moved = env.drive / "games-moved"
    games_dir.rename(moved)
    env.context.library.scan()
    dialog = open_dialog(env.context)
    dialog._roots_list.setCurrentRow(_row_for_root(dialog, root.id))
    qapp.processEvents()
    assert dialog._relocate_button.isEnabled() is True
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(moved))
    _choose_yes(monkeypatch)
    real_history = dialog._maintenance.list_history

    def broken_history():
        raise sqlite3.Error("history unavailable")

    monkeypatch.setattr(dialog._maintenance, "list_history", broken_history)
    dialog._relocate_button.click()
    qapp.processEvents()

    status = dialog._status_label.text()
    assert status == "读取馆藏状态失败：history unavailable"
    assert "已重新定位并重新扫描" not in status
    # The relocation and rescan succeeded; the dialog just could not reload.
    health = {entry.root_id: entry for entry in env.maintenance.list_root_health()}
    assert health[root.id].state == "online"
    assert Path(health[root.id].resolved_root) == moved.resolve()

    monkeypatch.setattr(dialog._maintenance, "list_history", real_history)
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._status_label.text() == "已重新读取。"
    assert dialog._history_list.count() == 1
    assert "在线" in dialog._roots_list.item(_row_for_root(dialog, root.id)).text()


# ------------------------------------------------------------------ fingerprints in the background
@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
def test_fingerprint_progress_bar_is_hidden_while_idle(
    qapp, env, open_dialog, language: str
) -> None:
    env.context.translator.set_language(language)
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    env.context.library.scan()
    dialog = open_dialog(env.context)
    assert dialog._fingerprint_progress.isHidden() is True
    assert dialog._fingerprint_progress.isVisible() is False

    dialog._fingerprint_button.click()
    assert dialog._fingerprint_progress.isHidden() is False
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    assert dialog._fingerprint_progress.isVisible() is True
    assert dialog._fingerprint_progress.maximum() >= 1
    assert dialog._fingerprint_progress.value() == dialog._fingerprint_progress.maximum()

    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._fingerprint_progress.isVisible() is True
    assert dialog._fingerprint_progress.value() == dialog._fingerprint_progress.maximum()


def test_fingerprint_worker_builds_the_index_in_the_background_and_updates_the_ui(
    qapp, env, open_dialog
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    _write(games_dir / "Beta" / "inside.txt", b"beta")
    env.context.library.scan()
    dialog = open_dialog(env.context)
    assert "已建 0 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 2" in dialog._fingerprint_summary_label.text()
    assert dialog._fingerprint_button.isEnabled() is True
    assert dialog._fingerprint_cancel_button.isEnabled() is False

    dialog._fingerprint_button.click()
    assert dialog._fingerprint_running is True
    assert dialog._fingerprint_button.isEnabled() is False
    assert dialog._fingerprint_cancel_button.isEnabled() is True

    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    report = dialog._last_fingerprint_report
    assert report is not None
    assert (report.total, report.candidates, report.succeeded, report.failed) == (2, 2, 2, 0)
    assert report.skipped == 0 and report.cancelled is False
    assert dialog._fingerprint_progress.maximum() == 2
    assert dialog._fingerprint_progress.value() == 2
    assert "指纹索引完成：成功 2，失败 0，跳过 0" in dialog._fingerprint_status_label.text()
    assert "已建 2 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 0" in dialog._fingerprint_summary_label.text()
    assert dialog._fingerprint_button.isEnabled() is True
    assert dialog._fingerprint_cancel_button.isEnabled() is False
    items = {item.name: item for item in env.context.library.list_items("games")}
    alpha = env.maintenance.get_fingerprint(items["Alpha.bin"].id)
    beta = env.maintenance.get_fingerprint(items["Beta"].id)
    assert alpha is not None and alpha.algo == "file-v1"
    assert beta is not None and beta.algo == "tree-v1"


def test_fingerprint_worker_reports_failed_items_in_the_completion_status(
    qapp, env, open_dialog
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Good.bin", b"good")
    _write(games_dir / "Gone.bin", b"gone")
    env.context.library.scan()
    gone = _find_item(env, "Gone.bin")
    (games_dir / "Gone.bin").unlink()  # no rescan: the catalog still thinks it is available
    dialog = open_dialog(env.context)
    assert "待建 2" in dialog._fingerprint_summary_label.text()

    dialog._fingerprint_button.click()
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    report = dialog._last_fingerprint_report
    assert report is not None
    assert (report.succeeded, report.failed, report.skipped) == (1, 1, 0)
    assert [failure.item_id for failure in report.failures] == [gone.id]
    status = dialog._fingerprint_status_label.text()
    assert "成功 1，失败 1，跳过 0" in status
    assert f"ID {gone.id}" in status
    assert "已建 1 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 1" in dialog._fingerprint_summary_label.text()
    assert dialog._fingerprint_button.isEnabled() is True


def test_fingerprint_overview_counts_stale_snapshots_and_old_algorithms_as_pending(
    qapp, env, open_dialog
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    _write(games_dir / "Beta.bin", b"beta")
    env.context.library.scan()
    dialog = open_dialog(env.context)
    # The dialog reuses the application's shared index instead of building its own.
    assert dialog._fingerprints is env.context.fingerprints
    assert "已建 0 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 2" in dialog._fingerprint_summary_label.text()
    items = {item.name: item for item in env.context.library.list_items("games")}
    env.context.fingerprints.compute_fingerprint(items["Alpha.bin"].id)
    env.context.fingerprints.compute_fingerprint(items["Beta.bin"].id)
    dialog._refresh_button.click()
    qapp.processEvents()
    assert "已建 2 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 0" in dialog._fingerprint_summary_label.text()

    # A changed catalog size (Alpha) or an outdated algorithm (Beta) both make
    # the stored row stale even though it is still counted as stored.
    connection = env.context.database.connect()
    try:
        connection.execute(
            "UPDATE library_items SET size_bytes = size_bytes + 1 WHERE id = ?",
            (items["Alpha.bin"].id,),
        )
        connection.execute(
            "UPDATE library_items SET modified_ns = modified_ns + 1 WHERE id = ?",
            (items["Alpha.bin"].id,),
        )
        connection.execute(
            "UPDATE library_item_fingerprints SET algo = 'file-v0' WHERE item_id = ?",
            (items["Beta.bin"].id,),
        )
        connection.commit()
    finally:
        connection.close()
    dialog._refresh_button.click()
    qapp.processEvents()
    assert "已建 2 / 共 2" in dialog._fingerprint_summary_label.text()
    assert "待建 2" in dialog._fingerprint_summary_label.text()


def test_fingerprint_worker_exception_is_shown_and_the_dialog_can_retry(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    env.context.library.scan()
    dialog = open_dialog(env.context)
    original = dialog._fingerprints.refresh_missing_fingerprints
    calls: list[dict] = []

    def broken(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("fingerprint storage unavailable")

    monkeypatch.setattr(dialog._fingerprints, "refresh_missing_fingerprints", broken)
    dialog._fingerprint_button.click()
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True

    assert calls and callable(calls[0]["progress"]) and callable(calls[0]["cancel"])
    assert "建立指纹索引失败" in dialog._fingerprint_status_label.text()
    assert "fingerprint storage unavailable" in dialog._fingerprint_status_label.text()
    assert dialog._last_fingerprint_report is None
    assert dialog._fingerprint_progress.value() == 0
    assert dialog._fingerprint_progress.isHidden() is True
    assert dialog._fingerprint_button.isEnabled() is True
    assert dialog._fingerprint_cancel_button.isEnabled() is False
    assert dialog.isVisible() is True

    # The dialog still works after a failed run: the next attempt succeeds.
    monkeypatch.setattr(dialog._fingerprints, "refresh_missing_fingerprints", original)
    dialog._fingerprint_button.click()
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    assert "指纹索引完成：成功 1，失败 0，跳过 0" in dialog._fingerprint_status_label.text()
    item = _find_item(env, "Alpha.bin")
    assert env.maintenance.get_fingerprint(item.id) is not None


def test_fingerprint_worker_disables_and_guards_catalog_changing_actions(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Old Game" / "Game.exe", b"identical game payload")
    _write(games_dir / "Later Game" / "Later.exe", b"other game payload")
    env.context.library.scan()
    old_game = _find_item(env, "Old Game")
    later_game = _find_item(env, "Later Game")
    env.maintenance.compute_fingerprint(old_game.id)
    env.maintenance.compute_fingerprint(later_game.id)
    (games_dir / "Old Game").rename(games_dir / "New Game")
    (games_dir / "Later Game").rename(games_dir / "Found Game")
    env.context.library.scan()
    new_game = _find_item(env, "New Game")
    found_game = _find_item(env, "Found Game")
    env.maintenance.compute_fingerprint(new_game.id)
    env.maintenance.compute_fingerprint(found_game.id)
    # A relink record (undo) and a path-missing root (relocate) make all four
    # catalog-changing actions eligible at the same time.
    env.maintenance.relink_item(later_game.id, found_game.id)
    extra = env.drive / "extra"
    extra.mkdir()
    _write(extra / "Lost.bin", b"lost")
    extra_root = env.context.library.add_root("videos", extra)
    env.context.library.scan()
    extra.rename(env.drive / "extra-moved")
    env.context.library.scan()

    dialog = open_dialog(env.context)
    missing_row = next(
        row
        for row in range(dialog._missing_list.count())
        if dialog._missing_list.item(row).data(Qt.ItemDataRole.UserRole) == old_game.id
    )
    dialog._missing_list.setCurrentRow(missing_row)
    qapp.processEvents()
    dialog._find_candidates_button.click()
    qapp.processEvents()
    assert dialog._candidates_list.count() == 1
    dialog._candidates_list.setCurrentRow(0)
    qapp.processEvents()
    dialog._roots_list.setCurrentRow(_row_for_root(dialog, extra_root.id))
    qapp.processEvents()
    dialog._history_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog._find_candidates_button.isEnabled() is True
    assert dialog._relink_button.isEnabled() is True
    assert dialog._relocate_button.isEnabled() is True
    assert dialog._undo_button.isEnabled() is True

    started = threading.Event()

    def slow_refresh(*, progress=None, cancel=None):
        started.set()
        assert cancel is not None
        while not cancel():
            time.sleep(0.01)
        return FingerprintRefreshReport(
            total=0, candidates=0, succeeded=0, failed=0, skipped=0, cancelled=True
        )

    monkeypatch.setattr(dialog._fingerprints, "refresh_missing_fingerprints", slow_refresh)
    dialog._fingerprint_button.click()
    assert started.wait(5.0) is True
    assert dialog._fingerprint_running is True
    assert dialog._fingerprint_button.isEnabled() is False
    assert dialog._fingerprint_cancel_button.isEnabled() is True
    assert dialog._refresh_button.isEnabled() is True
    assert dialog._find_candidates_button.isEnabled() is False
    assert dialog._relink_button.isEnabled() is False
    assert dialog._relocate_button.isEnabled() is False
    assert dialog._undo_button.isEnabled() is False

    calls: list[str] = []

    def record(name: str, result=None):
        def handler(*_args, **_kwargs):
            calls.append(name)
            return result

        return handler

    monkeypatch.setattr(dialog._maintenance, "find_relocation_candidates", record("find", []))
    monkeypatch.setattr(dialog._maintenance, "relink_item", record("relink"))
    monkeypatch.setattr(dialog._maintenance, "relocate_root", record("relocate"))
    monkeypatch.setattr(dialog._maintenance, "undo", record("undo"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", record("choose", ""))
    monkeypatch.setattr(QMessageBox, "question", record("confirm", QMessageBox.StandardButton.Yes))
    status_before = dialog._status_label.text()
    dialog._on_find_candidates()
    dialog._on_relink()
    dialog._on_relocate_root()
    dialog._on_undo()
    qapp.processEvents()
    assert calls == []
    assert dialog._status_label.text() == status_before
    assert dialog._candidate_source_id == old_game.id
    assert dialog._candidates_list.count() == 1

    # Cancelling the fingerprint run is still available and re-enables the rest.
    dialog._fingerprint_cancel_button.click()
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    qapp.processEvents()
    assert dialog._fingerprint_button.isEnabled() is True
    assert dialog._fingerprint_cancel_button.isEnabled() is False
    assert dialog._find_candidates_button.isEnabled() is True
    assert dialog._relink_button.isEnabled() is True
    assert dialog._relocate_button.isEnabled() is True
    assert dialog._undo_button.isEnabled() is True


def test_closing_the_dialog_requests_cancel_and_ignores_late_fingerprint_callbacks(
    qapp, env, open_dialog, monkeypatch
) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    env.context.library.scan()
    dialog = open_dialog(env.context)
    started = threading.Event()
    cancelled = threading.Event()
    finished = threading.Event()

    def slow_refresh(*, progress=None, cancel=None):
        started.set()
        while not cancel():
            time.sleep(0.005)
        cancelled.set()
        progress(0, 1)
        finished.set()
        return FingerprintRefreshReport(
            total=1, candidates=1, succeeded=0, failed=0, skipped=1, cancelled=True
        )

    monkeypatch.setattr(dialog._fingerprints, "refresh_missing_fingerprints", slow_refresh)
    dialog._fingerprint_button.click()
    assert started.wait(5.0) is True
    assert dialog._fingerprint_running is True

    dialog.close()
    assert _wait_until(qapp, lambda: cancelled.is_set() and finished.is_set()) is True
    assert _wait_until(qapp, lambda: not dialog._fingerprint_running) is True
    qapp.processEvents()

    # The worker was asked to cancel and its late report did not touch widgets.
    assert dialog._closing is True
    assert dialog._last_fingerprint_report is None


def test_deleted_dialog_is_not_touched_by_a_late_fingerprint_result(qapp, env, monkeypatch) -> None:
    _root, games_dir = _add_games_root(env)
    _write(games_dir / "Alpha.bin", b"alpha")
    env.context.library.scan()
    dialog = MaintenanceDialog(env.context)
    dialog.show()
    qapp.processEvents()
    started = threading.Event()
    emitted = threading.Event()
    release = threading.Event()
    done = threading.Event()

    def slow_refresh(*, progress=None, cancel=None):
        started.set()
        while not cancel():
            time.sleep(0.005)
        progress(1, 2)
        emitted.set()
        release.wait(5.0)
        done.set()
        return FingerprintRefreshReport(
            total=2, candidates=2, succeeded=0, failed=0, skipped=2, cancelled=True
        )

    monkeypatch.setattr(dialog._fingerprints, "refresh_missing_fingerprints", slow_refresh)
    dialog._fingerprint_button.click()
    assert started.wait(5.0) is True
    dialog.reject()  # asks the worker to cancel
    assert emitted.wait(5.0) is True
    qapp.processEvents()

    dialog.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert isValid(dialog) is False

    release.set()
    assert done.wait(5.0) is True
    for _ in range(20):
        qapp.processEvents()
        time.sleep(0.01)
    # The destroyed receiver was never invoked: no state was written and
    # no RuntimeError about deleted widgets was raised.
    assert dialog._fingerprint_running is True
