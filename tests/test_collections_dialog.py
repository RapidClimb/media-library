"""Real offscreen widget tests for the virtual collections dialog (schema v14)."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QListWidgetItem, QMessageBox
from ui_layout_audit import audit_layout

from media_library.app import bootstrap
from media_library.collections import CollectionError, CollectionService
from media_library.ui.collections_dialog import CollectionItemPickerDialog, CollectionsDialog
from media_library.ui.list_rows import TwoLineRowWidget
from media_library.ui.main_window import MainWindow


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    drive.mkdir()
    resolver = resolver_class({"HOME": home, "VOL1": drive})
    context = bootstrap(home, console_log=False, volume_resolver=resolver, online_metadata=False)
    return SimpleNamespace(
        context=context,
        home=home,
        drive=drive,
        service=CollectionService(context.database),
    )


def _prepare_library(env: SimpleNamespace) -> dict[str, int]:
    """Scan three real synthetic game folders and return ``name -> item id``."""
    games_dir = env.drive / "games"
    for name in ("Alpha", "Beta", "Gamma"):
        folder = games_dir / name
        folder.mkdir(parents=True)
        (folder / "Game.exe").write_bytes(b"x")
    root = env.context.library.add_root("games", games_dir)
    env.context.library.scan(root_ids=[root.id])
    ids = {item.name: item.id for item in env.context.library.list_items("all")}
    assert set(ids) == {"Alpha", "Beta", "Gamma"}
    return ids


def _create_collection_via_ui(qapp, dialog: CollectionsDialog, name: str):
    dialog._new_name_edit.setText(name)
    dialog._create_button.click()
    qapp.processEvents()
    return next(record for record in dialog._service.list_collections() if record.name == name)


def _picker_row(picker: CollectionItemPickerDialog, item_id: int) -> int:
    for row in range(picker._items_list.count()):
        if picker._items_list.item(row).data(Qt.ItemDataRole.UserRole) == item_id:
            return row
    raise AssertionError(f"item {item_id} is not listed in the picker")


def _pick_items(monkeypatch, item_ids) -> list[CollectionItemPickerDialog]:
    """Make the next picker dialog tick ``item_ids`` and accept."""
    picked = {int(item_id) for item_id in item_ids}
    calls: list[CollectionItemPickerDialog] = []

    def fake_exec(picker):
        calls.append(picker)
        for row in range(picker._items_list.count()):
            entry = picker._items_list.item(row)
            if entry.data(Qt.ItemDataRole.UserRole) in picked and not entry.isHidden():
                entry.setCheckState(Qt.CheckState.Checked)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CollectionItemPickerDialog, "exec", fake_exec)
    return calls


def _member_ids(qapp, dialog: CollectionsDialog) -> list[int]:
    qapp.processEvents()
    ids: list[int] = []
    for row in range(dialog._members_list.count()):
        ids.append(dialog._members_list.item(row).data(Qt.ItemDataRole.UserRole))
    return ids


def _select_member(dialog: CollectionsDialog, item_id: int) -> None:
    for row in range(dialog._members_list.count()):
        entry = dialog._members_list.item(row)
        if entry.data(Qt.ItemDataRole.UserRole) == item_id:
            entry.setSelected(True)
            return
    raise AssertionError(f"member {item_id} is not listed")


def _answer_questions(monkeypatch, answer) -> list[dict[str, object]]:
    questions: list[dict[str, object]] = []

    def confirm(_parent, title: str, text: str, buttons=None, default=None):
        questions.append(
            {"title": title, "text": text, "buttons": buttons, "default_button": default}
        )
        return answer

    monkeypatch.setattr(QMessageBox, "question", confirm)
    return questions


def _execute_sql(context, sql: str, parameters: tuple = ()) -> None:
    with closing(context.database.connect()) as connection:
        connection.execute(sql, parameters)
        connection.commit()


def _insert_playback_session(
    context, item_id: int, duration_seconds: float, started_at: str
) -> None:
    _execute_sql(
        context,
        """
        INSERT INTO playback_sessions (item_id, started_at, ended_at, duration_seconds)
        VALUES (?, ?, ?, ?)
        """,
        (item_id, started_at, started_at, float(duration_seconds)),
    )


def _insert_game_session(context, item_id: int, duration_seconds: float, started_at: str) -> None:
    _execute_sql(
        context,
        """
        INSERT INTO game_sessions (item_id, started_at, ended_at, duration_seconds)
        VALUES (?, ?, ?, ?)
        """,
        (item_id, started_at, started_at, float(duration_seconds)),
    )


def _mark_completed(context, item_id: int, stamp: str) -> None:
    _execute_sql(
        context,
        """
        INSERT INTO playback_completion (item_id, completed_at, updated_at)
        VALUES (?, ?, ?)
        """,
        (item_id, stamp, stamp),
    )


@pytest.fixture
def env(tmp_path, resolver_class) -> SimpleNamespace:
    return _make_env(tmp_path, resolver_class)


@pytest.fixture
def open_dialog(qapp):
    opened: list[CollectionsDialog] = []

    def _open(context) -> CollectionsDialog:
        widget = CollectionsDialog(context)
        widget.show()
        qapp.processEvents()
        opened.append(widget)
        return widget

    yield _open
    for widget in opened:
        widget.close()
        qapp.processEvents()
        widget.deleteLater()
    qapp.processEvents()


# ------------------------------------------------------------------ opening and empty state
def test_dialog_opens_empty_with_safety_hints(qapp, env, open_dialog) -> None:
    _prepare_library(env)
    dialog = open_dialog(env.context)

    assert dialog.objectName() == "collectionsDialog"
    assert dialog.windowTitle() == "合集"
    assert dialog.isModal() is True
    assert dialog._collections_list.count() == 0
    assert dialog.current_collection_id is None
    assert dialog._collections_heading_label.text() == "合集（0）"
    assert dialog._empty_label.isHidden() is False
    assert dialog._empty_label.text() == "尚无合集。在上方输入名称并点击「新建合集」开始。"
    assert dialog._detail_heading_label.text() == "未选择合集"
    assert dialog._stats_label.text() == ""
    assert dialog._stats_label.isHidden() is True
    assert dialog._stats_label.accessibleName() == "合集统计汇总"
    assert dialog._members_list.count() == 0
    assert dialog._members_heading_label.text() == "成员（0）"
    assert dialog._cover_label.text() == "封面：未设置"
    assert dialog._status_label.text() == ""

    assert dialog._create_button.text() == "新建合集"
    assert dialog._create_button.isEnabled() is True
    assert dialog._add_button.text() == "添加条目…"
    for widget in (
        dialog._name_edit,
        dialog._description_edit,
        dialog._rating_spin,
        dialog._save_button,
        dialog._add_button,
        dialog._delete_button,
        dialog._remove_button,
        dialog._set_cover_button,
        dialog._clear_cover_button,
    ):
        assert widget.isEnabled() is False

    assert dialog._header.description_label is not None
    header_text = dialog._header.description_label.text()
    assert "一个条目可以同时属于多个合集" in header_text
    assert "不移动、改名或删除任何磁盘文件" in header_text
    assert dialog._list_hint_label.isHidden() is True
    assert dialog._hint_label.isHidden() is True
    assert dialog._collections_list.toolTip() == "一个条目可以加入多个合集；各合集的成员独立维护。"
    assert (
        dialog._delete_button.toolTip()
        == "合集只是数据库里的虚拟分组：删除合集只解除成员关系，不会删除任何馆藏条目或磁盘文件。"
    )


@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
@pytest.mark.parametrize(
    ("width", "height"), ((1120, 680), (1260, 860)), ids=("1120x680", "1260x860")
)
def test_collections_dialog_keeps_only_two_explanations(
    qapp, env, language: str, width: int, height: int
) -> None:
    """RV-25: modal keeps one general paragraph plus one members hint."""
    ids = _prepare_library(env)
    env.context.translator.set_language(language)
    record = env.service.create_collection("周末清单")
    env.service.add_items(record.id, [ids["Alpha"]])
    dialog = CollectionsDialog(env.context)
    try:
        dialog.show()
        qapp.processEvents()
        dialog.resize(width, height)
        qapp.processEvents()
        qapp.processEvents()
        assert dialog._header.description_label is not None
        assert dialog._header.description_label.isVisible() is True
        assert dialog._members_hint_label.isVisible() is True
        assert dialog._list_hint_label.isHidden() is True
        assert dialog._list_hint_label.isVisible() is False
        assert dialog._hint_label.isHidden() is True
        assert dialog._hint_label.isVisible() is False
        explanations = (
            dialog._header.description_label,
            dialog._list_hint_label,
            dialog._members_hint_label,
            dialog._hint_label,
        )
        assert sum(1 for label in explanations if label.isVisible()) == 2
        assert dialog._collections_list.toolTip() == dialog._t("collections.list.hint")
        assert dialog._delete_button.toolTip() == dialog._t("collections.hint")
        assert dialog._members_list.toolTip() == dialog._t("collections.members.hint")
        assert audit_layout(dialog) == []
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_dialog_uses_english_texts_when_translator_is_english(qapp, env, open_dialog) -> None:
    env.context.translator.set_language("en")
    dialog = open_dialog(env.context)

    assert dialog.windowTitle() == "Collections"
    assert dialog._detail_heading_label.text() == "No collection selected"
    assert dialog._stats_label.text() == ""
    assert dialog._stats_label.isHidden() is True
    assert dialog._stats_label.accessibleName() == "Collection statistics summary"
    assert (
        dialog._empty_label.text()
        == "No collections yet. Enter a name above and click New collection."
    )
    assert dialog._create_button.text() == "New collection"
    assert dialog._delete_button.text() == "Delete collection…"
    assert dialog._add_button.text() == "Add items…"
    assert dialog._save_button.text() == "Save changes"
    assert dialog._cover_label.text() == "Cover: not set"
    assert dialog._status_label.text() == ""

    picker = CollectionItemPickerDialog(env.context.library, (), env.context.translator, dialog)
    picker.show()
    qapp.processEvents()
    try:
        assert picker.windowTitle() == "Add items"
        assert picker._add_button.text() == "Add selected"
        assert picker._cancel_button.text() == "Cancel"
        assert picker._search_edit.placeholderText() == "Search titles, file names, or paths…"
    finally:
        picker.close()
        picker.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ collection CRUD
def test_create_requires_a_non_empty_name(qapp, env, open_dialog, monkeypatch) -> None:
    dialog = open_dialog(env.context)

    for text in ("", "   "):
        dialog._new_name_edit.setText(text)
        dialog._create_button.click()
        qapp.processEvents()
        assert env.service.list_collections() == []
        assert dialog._collections_list.count() == 0
        assert dialog._status_label.text() == "新建合集失败：合集名称不能为空。"

    def refuse(*_args, **_kwargs):
        raise CollectionError("name rejected by service")

    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "create_collection", refuse)
        dialog._new_name_edit.setText("Valid")
        dialog._create_button.click()
        qapp.processEvents()
    assert dialog._status_label.text() == "新建合集失败：name rejected by service"
    assert dialog.isVisible() is True
    assert env.service.list_collections() == []


def test_create_then_rename_describe_and_rate(qapp, env, open_dialog) -> None:
    dialog = open_dialog(env.context)

    dialog._new_name_edit.setText("RPG 精选")
    dialog._create_button.click()
    qapp.processEvents()

    records = env.service.list_collections()
    assert [record.name for record in records] == ["RPG 精选"]
    record = records[0]
    assert dialog._collections_list.count() == 1
    assert dialog.current_collection_id == record.id
    assert dialog._collections_list.currentRow() == 0
    entry_text = dialog._collections_list.item(0).text()
    assert entry_text.splitlines()[0] == "RPG 精选"
    assert "0 个条目" in entry_text
    assert "评分 0/5" in entry_text
    assert dialog._new_name_edit.text() == ""
    assert dialog._detail_heading_label.text() == "合集详情 / RPG 精选"
    assert dialog._name_edit.text() == "RPG 精选"
    assert dialog._description_edit.toPlainText() == ""
    assert dialog._rating_spin.value() == 0
    assert dialog._rating_spin.maximum() == 5
    assert dialog._status_label.text() == "已新建合集「RPG 精选」。"
    assert dialog._empty_label.isHidden() is True
    assert dialog._save_button.isEnabled() is True
    assert dialog._delete_button.isEnabled() is True

    dialog._name_edit.setText("RPG 经典")
    dialog._description_edit.setPlainText("收集喜欢的长篇角色扮演游戏。")
    dialog._rating_spin.setValue(4)
    dialog._save_button.click()
    qapp.processEvents()

    saved = env.service.get_collection(record.id)
    assert saved.name == "RPG 经典"
    assert saved.description == "收集喜欢的长篇角色扮演游戏。"
    assert saved.rating == 4
    assert dialog._status_label.text() == "已保存合集「RPG 经典」。"
    entry_text = dialog._collections_list.item(0).text()
    assert entry_text.splitlines()[0] == "RPG 经典"
    assert "评分 4/5" in entry_text
    assert dialog._detail_heading_label.text() == "合集详情 / RPG 经典"
    assert dialog._name_edit.text() == "RPG 经典"
    assert dialog._description_edit.toPlainText() == "收集喜欢的长篇角色扮演游戏。"
    assert dialog._rating_spin.value() == 4

    # A blank rename is refused in the UI and leaves the stored name untouched.
    dialog._name_edit.setText("   ")
    dialog._save_button.click()
    qapp.processEvents()
    assert env.service.get_collection(record.id).name == "RPG 经典"
    assert dialog._status_label.text() == "保存失败：合集名称不能为空。"


# ------------------------------------------------------------------ add, multi-collection, remove
def test_add_multiple_items_and_put_the_same_item_into_a_second_collection(
    qapp, env, open_dialog, monkeypatch
) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    first = _create_collection_via_ui(qapp, dialog, "RPG 精选")

    pickers = _pick_items(monkeypatch, {ids["Alpha"], ids["Beta"]})
    dialog._add_button.click()
    qapp.processEvents()

    assert len(pickers) == 1
    picker = pickers[0]
    assert picker.objectName() == "collectionItemPickerDialog"
    assert picker.windowTitle() == "添加条目"
    assert picker._items_list.count() == 3
    assert {picker._items_list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(3)} == {
        ids["Alpha"],
        ids["Beta"],
        ids["Gamma"],
    }
    assert [member.item_id for member in env.service.list_members(first.id)] == [
        ids["Alpha"],
        ids["Beta"],
    ]
    assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"]]
    assert dialog._members_list.count() == 2
    assert dialog._members_heading_label.text() == "成员（2）"
    assert dialog._status_label.text() == "已添加 2 个条目。"
    alpha_lines = dialog._members_list.item(0).text().splitlines()
    assert alpha_lines[0] == "Alpha"
    assert alpha_lines[1] == "游戏 / Alpha"
    assert dialog._collections_list.item(0).text().splitlines()[1].startswith("2 个条目")
    assert dialog._members_hint_label.text() == (
        "「添加条目…」支持一次勾选多个条目；已在当前合集中的条目不会重复出现。"
    )

    # The picker for the same collection leaves out items that are already members.
    pickers = _pick_items(monkeypatch, {ids["Gamma"]})
    dialog._add_button.click()
    qapp.processEvents()
    assert pickers[0]._items_list.count() == 1
    assert pickers[0]._items_list.item(0).data(Qt.ItemDataRole.UserRole) == ids["Gamma"]
    assert [member.item_id for member in env.service.list_members(first.id)] == [
        ids["Alpha"],
        ids["Beta"],
        ids["Gamma"],
    ]

    # A second collection may contain the very same item: there is no uniqueness rule.
    second = _create_collection_via_ui(qapp, dialog, "剧情收藏")
    pickers = _pick_items(monkeypatch, {ids["Alpha"], ids["Beta"]})
    dialog._add_button.click()
    qapp.processEvents()

    assert pickers[0]._items_list.count() == 3  # all three items are new to this collection
    assert [member.item_id for member in env.service.list_members(second.id)] == [
        ids["Alpha"],
        ids["Beta"],
    ]
    assert [member.item_id for member in env.service.list_members(first.id)] == [
        ids["Alpha"],
        ids["Beta"],
        ids["Gamma"],
    ]
    assert {record.id for record in env.service.list_collections_for_item(ids["Alpha"])} == {
        first.id,
        second.id,
    }
    assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"]]
    assert dialog._status_label.text() == "已添加 2 个条目。"
    # Selecting the first collection again shows its own members.
    dialog._collections_list.setCurrentRow(0)
    qapp.processEvents()
    assert dialog.current_collection_id == first.id
    assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"], ids["Gamma"]]


def test_remove_selected_members_keeps_library_items(qapp, env, open_dialog) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "待精简")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"], ids["Gamma"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"], ids["Gamma"]]
    assert dialog._remove_button.isEnabled() is False

    _select_member(dialog, ids["Alpha"])
    _select_member(dialog, ids["Gamma"])
    qapp.processEvents()
    assert dialog._remove_button.isEnabled() is True
    dialog._remove_button.click()
    qapp.processEvents()

    assert [member.item_id for member in env.service.list_members(record.id)] == [ids["Beta"]]
    assert _member_ids(qapp, dialog) == [ids["Beta"]]
    assert dialog._status_label.text() == "已移出 2 个条目（馆藏条目仍然保留）。"
    assert dialog._remove_button.isEnabled() is False
    remaining = {item.id for item in env.context.library.list_items("all")}
    assert {ids["Alpha"], ids["Beta"], ids["Gamma"]} <= remaining
    assert dialog._collections_list.item(0).text().splitlines()[1].startswith("1 个条目")


def test_delete_asks_for_confirmation_and_keeps_items(qapp, env, open_dialog, monkeypatch) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "待删除")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._collections_list.item(0).text().splitlines()[1].startswith("2 个条目")

    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.No)
    dialog._delete_button.click()
    qapp.processEvents()

    assert len(questions) == 1
    assert questions[0]["title"] == "删除合集"
    text = str(questions[0]["text"])
    assert "待删除" in text
    assert "2 个成员关系" in text
    assert "馆藏条目本身仍然保留" in text
    assert "不会删除任何条目或磁盘文件" in text
    assert questions[0]["default_button"] == QMessageBox.StandardButton.No
    assert env.service.get_collection(record.id).name == "待删除"
    assert dialog._collections_list.count() == 1
    assert dialog._status_label.text() == "已取消删除。"

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    dialog._delete_button.click()
    qapp.processEvents()

    assert env.service.list_collections() == []
    assert dialog._collections_list.count() == 0
    assert dialog.current_collection_id is None
    assert dialog._status_label.text() == "已删除合集「待删除」；馆藏条目仍然保留。"
    assert dialog._detail_heading_label.text() == "未选择合集"
    assert dialog._save_button.isEnabled() is False
    assert dialog._empty_label.isHidden() is False
    remaining = {item.id for item in env.context.library.list_items("all")}
    assert {ids["Alpha"], ids["Beta"], ids["Gamma"]} <= remaining
    with closing(env.context.database.connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM collection_items").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 3


# ------------------------------------------------------------------ covers
def test_cover_is_chosen_from_members_and_can_be_cleared(qapp, env, open_dialog) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "封面试炼")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    dialog._refresh_button.click()
    qapp.processEvents()

    assert dialog._cover_label.text() == "封面：未设置（默认取第一个成员）"
    assert dialog._set_cover_button.isEnabled() is False
    assert dialog._clear_cover_button.isEnabled() is False

    _select_member(dialog, ids["Beta"])
    qapp.processEvents()
    assert dialog._set_cover_button.isEnabled() is True
    assert dialog._clear_cover_button.isEnabled() is False
    dialog._set_cover_button.click()
    qapp.processEvents()

    assert env.service.get_collection(record.id).cover_item_id == ids["Beta"]
    assert dialog._cover_label.text() == "封面：Beta"
    assert dialog._members_list.item(1).text().splitlines()[0] == "Beta / 封面"
    assert "已设封面" in dialog._collections_list.item(0).text()
    assert dialog._status_label.text() == "已将「Beta」设为封面。"
    assert dialog._set_cover_button.isEnabled() is False  # Beta is already the cover
    assert dialog._clear_cover_button.isEnabled() is True

    dialog._clear_cover_button.click()
    qapp.processEvents()

    assert env.service.get_collection(record.id).cover_item_id is None
    assert dialog._cover_label.text() == "封面：未设置（默认取第一个成员）"
    assert dialog._members_list.item(1).text().splitlines()[0] == "Beta"
    assert "已设封面" not in dialog._collections_list.item(0).text()
    assert dialog._status_label.text() == "已清除封面。"
    assert dialog._clear_cover_button.isEnabled() is False


def test_removing_the_cover_member_clears_the_cover(qapp, env, open_dialog) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "封面清理")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    env.service.update_collection(record.id, cover_item_id=ids["Alpha"])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._cover_label.text() == "封面：Alpha"

    _select_member(dialog, ids["Alpha"])
    qapp.processEvents()
    assert dialog._remove_button.isEnabled() is True
    dialog._remove_button.click()
    qapp.processEvents()

    assert [member.item_id for member in env.service.list_members(record.id)] == [ids["Beta"]]
    assert env.service.get_collection(record.id).cover_item_id is None
    assert dialog._cover_label.text() == "封面：未设置（默认取第一个成员）"
    assert dialog._status_label.text() == (
        "已移出 1 个条目（馆藏条目仍然保留）。 由于移出的是封面，封面已清空。"
    )
    assert dialog._clear_cover_button.isEnabled() is False
    assert _member_ids(qapp, dialog) == [ids["Beta"]]


def test_cover_button_never_targets_an_item_that_is_not_a_member(
    qapp, env, open_dialog, monkeypatch
) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "仅限成员")
    env.service.add_items(record.id, [ids["Alpha"]])
    dialog._refresh_button.click()
    qapp.processEvents()

    # The service would accept a non-member as a cover; the dialog must not offer it.
    rogue = QListWidgetItem("Gamma")
    rogue.setData(Qt.ItemDataRole.UserRole, ids["Gamma"])
    dialog._members_list.addItem(rogue)
    rogue.setSelected(True)
    qapp.processEvents()
    assert dialog._set_cover_button.isEnabled() is False
    dialog._on_set_cover()
    qapp.processEvents()
    assert env.service.get_collection(record.id).cover_item_id is None

    # A cover set outside the UI to a non-member is surfaced, and can still be cleared.
    env.service.update_collection(record.id, cover_item_id=ids["Gamma"])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._cover_label.text() == f"封面：条目 #{ids['Gamma']}（不在成员中）"
    assert dialog._clear_cover_button.isEnabled() is True
    dialog._clear_cover_button.click()
    qapp.processEvents()
    assert env.service.get_collection(record.id).cover_item_id is None


# ------------------------------------------------------------------ the picker dialog
def test_item_picker_search_checkboxes_and_select_buttons(qapp, env) -> None:
    ids = _prepare_library(env)
    picker = CollectionItemPickerDialog(env.context.library, [ids["Alpha"]], env.context.translator)
    picker.show()
    qapp.processEvents()
    try:
        assert picker.objectName() == "collectionItemPickerDialog"
        assert picker.windowTitle() == "添加条目"
        assert picker.isModal() is True
        assert picker._items_list.count() == 2
        listed = {
            picker._items_list.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(picker._items_list.count())
        }
        assert listed == {ids["Beta"], ids["Gamma"]}  # existing member Alpha is not offered
        assert picker.selected_item_ids() == []
        assert picker._add_button.isEnabled() is False
        assert picker._count_label.text() == "已勾选 0 个 / 显示 2/2 个可选条目"

        beta_row = _picker_row(picker, ids["Beta"])
        picker._items_list.item(beta_row).setCheckState(Qt.CheckState.Checked)
        qapp.processEvents()
        assert picker.selected_item_ids() == [ids["Beta"]]
        assert picker._add_button.isEnabled() is True
        assert "已勾选 1 个" in picker._count_label.text()
        assert picker._message_label.text() == (
            "一个条目可以属于多个合集；这里只列出尚未加入当前合集的条目。"
        )

        # Search narrows the list; the check state of hidden rows is kept.
        picker._search_edit.setText("amma")
        qapp.processEvents()
        assert picker._items_list.item(_picker_row(picker, ids["Beta"])).isHidden() is True
        assert picker._items_list.item(_picker_row(picker, ids["Gamma"])).isHidden() is False
        assert picker._count_label.text() == "已勾选 1 个 / 显示 1/2 个可选条目"
        assert picker.selected_item_ids() == [ids["Beta"]]

        picker._select_all_button.click()
        qapp.processEvents()
        assert set(picker.selected_item_ids()) == {ids["Beta"], ids["Gamma"]}
        assert "已勾选 2 个" in picker._count_label.text()

        picker._select_none_button.click()
        qapp.processEvents()
        assert picker.selected_item_ids() == []
        assert picker._add_button.isEnabled() is False

        picker._search_edit.setText("zzz-no-such-item")
        qapp.processEvents()
        assert picker._message_label.text() == "没有匹配「zzz-no-such-item」的条目。"
        assert picker._count_label.text() == "已勾选 0 个 / 显示 0/2 个可选条目"

        # Clearing the search brings everything back; only the ticked row is returned.
        picker._search_edit.setText("")
        qapp.processEvents()
        gamma_row = _picker_row(picker, ids["Gamma"])
        picker._items_list.item(gamma_row).setCheckState(Qt.CheckState.Checked)
        qapp.processEvents()
        picker._add_button.click()
        qapp.processEvents()
        assert picker.result() == int(QDialog.DialogCode.Accepted)
        assert picker.selected_item_ids() == [ids["Gamma"]]
    finally:
        picker.close()
        picker.deleteLater()
        qapp.processEvents()


def test_item_picker_is_empty_when_every_item_is_already_a_member(qapp, env) -> None:
    ids = _prepare_library(env)
    picker = CollectionItemPickerDialog(env.context.library, ids.values(), env.context.translator)
    picker.show()
    qapp.processEvents()
    try:
        assert picker._items_list.count() == 0
        assert picker._message_label.text() == (
            "没有可添加的条目：馆藏为空，或所有条目都已在这个合集中。"
        )
        assert picker._count_label.text() == "已勾选 0 个 / 显示 0/0 个可选条目"
        assert picker._add_button.isEnabled() is False
        assert picker._select_all_button.isEnabled() is False
        assert picker._select_none_button.isEnabled() is False
    finally:
        picker.close()
        picker.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ error status
def test_collection_errors_are_shown_in_the_status_label(
    qapp, env, open_dialog, monkeypatch
) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "稳定测试")
    env.service.add_items(record.id, [ids["Alpha"]])
    dialog._refresh_button.click()
    qapp.processEvents()

    def refuse(*_args, **_kwargs):
        raise CollectionError("simulated collection failure")

    # Save failure: the dialog stays open and the stored collection is unchanged.
    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "update_collection", refuse)
        dialog._name_edit.setText("不会保存的名字")
        dialog._save_button.click()
        qapp.processEvents()
    assert dialog._status_label.text() == "保存失败：simulated collection failure"
    assert dialog.isVisible() is True
    assert env.service.get_collection(record.id).name == "稳定测试"

    # Add failure: no membership is added.
    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "add_items_with_snapshot", refuse)
        _pick_items(patch, {ids["Beta"]})
        dialog._add_button.click()
        qapp.processEvents()
    assert dialog._status_label.text() == "添加条目失败：simulated collection failure"
    assert [member.item_id for member in env.service.list_members(record.id)] == [ids["Alpha"]]
    assert dialog.isVisible() is True

    # Member load failure: shown in the status label, other operations keep working.
    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "list_members", refuse)
        dialog._refresh_button.click()
        qapp.processEvents()
    assert dialog._status_label.text() == "读取合集成员失败：simulated collection failure"
    assert dialog.isVisible() is True
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._status_label.text() == "已重新读取合集。"

    # Delete failure: confirmation was accepted but the collection is still there.
    questions = _answer_questions(monkeypatch, QMessageBox.StandardButton.Yes)
    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "delete_collection", refuse)
        dialog._delete_button.click()
        qapp.processEvents()
    assert len(questions) == 1
    assert dialog._status_label.text() == "删除合集失败：simulated collection failure"
    assert env.service.get_collection(record.id).name == "稳定测试"
    assert dialog._collections_list.count() == 1
    assert dialog.isVisible() is True


# ------------------------------------------------------------------ main window entry
def test_main_window_collections_nav_opens_workspace_and_refreshes(
    qapp, tmp_path, wait_for_scan
) -> None:
    from media_library.ui.main_window import MIXED_VIEW

    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    try:
        assert not hasattr(window, "_collections_action")
        window._nav_buttons[MIXED_VIEW].click()
        qapp.processEvents()

        workspace = window._collections_workspace
        assert window._stack.currentWidget() is workspace
        assert workspace.current_tab == "virtual"
        assert workspace.virtual_panel.objectName() == "collectionsWorkspacePanel"
        assert window._page_title.text() == "合集"
        assert workspace.virtual_panel.collection_count == 0
        assert window._results_label.text() == "共 0 个合集"

        # A library change made while the workspace is open must be visible
        # after the next refresh.
        folder = context.paths.home / "collection-games"
        game = folder / "New Game"
        game.mkdir(parents=True)
        (game / "Game.exe").write_bytes(b"x")
        root = context.library.add_root("games", folder)
        context.library.scan(root_ids=[root.id])
        window._nav_buttons["all"].click()
        qapp.processEvents()

        names = [window._model.item(row).name for row in range(window._model.rowCount())]
        assert "New Game" in names
        window._reload_items(preserve_selection=False)
        qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ statistics
_ZH_ZERO_STATS = "0 个成员 / 观看 0 次 / 00:00 / 游戏 0 次 / 00:00 / 已看完 0"
_EN_ZERO_STATS = "0 member(s) / Watched 0 time(s) / 00:00 / Played 0 time(s) / 00:00 / Finished 0"
_ZH_TWO_IDLE_STATS = "2 个成员 / 观看 0 次 / 00:00 / 游戏 0 次 / 00:00 / 已看完 0"


def test_dialog_shows_stats_for_selected_collection_and_refreshes_after_changes(
    qapp, env, open_dialog, monkeypatch
) -> None:
    ids = _prepare_library(env)
    context = env.context
    _insert_playback_session(context, ids["Alpha"], 60.0, "2026-12-17T10:00:00+00:00")
    _insert_playback_session(context, ids["Alpha"], 60.0, "2026-12-17T11:00:00+00:00")
    _insert_game_session(context, ids["Alpha"], 300.0, "2026-12-17T12:00:00+00:00")
    _insert_playback_session(context, ids["Beta"], 83.0, "2026-12-17T13:00:00+00:00")
    _insert_game_session(context, ids["Beta"], 3723.0, "2026-12-17T14:00:00+00:00")
    _insert_playback_session(context, ids["Gamma"], 500.0, "2026-12-17T15:00:00+00:00")
    _insert_game_session(context, ids["Gamma"], 700.0, "2026-12-17T16:00:00+00:00")
    _mark_completed(context, ids["Alpha"], "2026-12-17T17:00:00+00:00")
    _mark_completed(context, ids["Gamma"], "2026-12-17T18:00:00+00:00")

    dialog = open_dialog(context)
    record = _create_collection_via_ui(qapp, dialog, "统计测试")

    # A brand-new empty collection shows all zeros, even though non-member items
    # already have playback, game, and completion records.
    assert dialog._stats_label.isHidden() is False
    assert dialog._stats_label.text() == _ZH_ZERO_STATS

    # Adding members via the picker immediately shows their own records only.
    _pick_items(monkeypatch, {ids["Alpha"], ids["Beta"]})
    dialog._add_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "2 个成员 / 观看 3 次 / 03:23 / 游戏 2 次 / 1:07:03 / 已看完 1"
    )
    stats = env.service.get_collection_stats(record.id)
    assert stats.member_count == 2
    assert stats.view_count == 3
    assert stats.view_seconds == 203.0
    assert stats.game_count == 2
    assert stats.game_seconds == 4023.0
    assert stats.completed_count == 1

    # A membership change made outside the dialog appears after Reload.
    env.service.add_items(record.id, [ids["Gamma"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "3 个成员 / 观看 4 次 / 11:43 / 游戏 3 次 / 1:18:43 / 已看完 2"
    )

    # Removing the selected members immediately recalculates the summary.
    _select_member(dialog, ids["Alpha"])
    _select_member(dialog, ids["Gamma"])
    qapp.processEvents()
    dialog._remove_button.click()
    qapp.processEvents()
    assert _member_ids(qapp, dialog) == [ids["Beta"]]
    assert dialog._stats_label.text() == (
        "1 个成员 / 观看 1 次 / 01:23 / 游戏 1 次 / 1:02:03 / 已看完 0"
    )

    # New sessions written while the dialog is open show up after Reload.
    _insert_playback_session(context, ids["Beta"], 37.0, "2026-12-17T19:00:00+00:00")
    _mark_completed(context, ids["Beta"], "2026-12-17T19:05:00+00:00")
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "1 个成员 / 观看 2 次 / 02:00 / 游戏 1 次 / 1:02:03 / 已看完 1"
    )

    # Each collection has its own summary: the new empty one stays at zero.
    empty = _create_collection_via_ui(qapp, dialog, "空合集")
    assert dialog.current_collection_id == empty.id
    assert dialog._stats_label.isHidden() is False
    assert dialog._stats_label.text() == _ZH_ZERO_STATS
    target_row = next(
        row
        for row in range(dialog._collections_list.count())
        if dialog._collections_list.item(row).data(Qt.ItemDataRole.UserRole) == record.id
    )
    dialog._collections_list.setCurrentRow(target_row)
    qapp.processEvents()
    assert dialog.current_collection_id == record.id
    assert dialog._stats_label.text() == (
        "1 个成员 / 观看 2 次 / 02:00 / 游戏 1 次 / 1:02:03 / 已看完 1"
    )


def test_dialog_shows_english_stats_and_refreshes(qapp, env, open_dialog) -> None:
    ids = _prepare_library(env)
    context = env.context
    _insert_playback_session(context, ids["Alpha"], 125.0, "2026-12-17T10:00:00+00:00")
    _insert_game_session(context, ids["Beta"], 3661.0, "2026-12-17T11:00:00+00:00")
    _mark_completed(context, ids["Beta"], "2026-12-17T12:00:00+00:00")
    context.translator.set_language("en")

    dialog = open_dialog(context)
    record = _create_collection_via_ui(qapp, dialog, "RPG picks")
    assert dialog._stats_label.isHidden() is False
    assert dialog._stats_label.text() == _EN_ZERO_STATS

    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "2 member(s) / Watched 1 time(s) / 02:05 / Played 1 time(s) / 1:01:01 / Finished 1"
    )


def test_stats_failure_is_reported_without_hiding_members(
    qapp, env, open_dialog, monkeypatch
) -> None:
    ids = _prepare_library(env)
    dialog = open_dialog(env.context)
    record = _create_collection_via_ui(qapp, dialog, "统计出错")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == _ZH_TWO_IDLE_STATS

    def refuse(*_args, **_kwargs):
        raise CollectionError("simulated stats failure")

    with monkeypatch.context() as patch:
        patch.setattr(dialog._service, "get_collection_stats", refuse)
        dialog._refresh_button.click()
        qapp.processEvents()
        assert dialog._status_label.text() == "读取合集统计失败：simulated stats failure"
        assert dialog._stats_label.text() == "统计暂不可用"
        assert dialog.isVisible() is True
        # Members are still listed and other actions keep working.
        assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"]]
        _select_member(dialog, ids["Alpha"])
        qapp.processEvents()
        assert dialog._remove_button.isEnabled() is True

    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == _ZH_TWO_IDLE_STATS
    assert dialog._status_label.text() == "已重新读取合集。"


def test_stats_exclude_offline_root_members_and_restore_after_recovery(
    qapp, env, open_dialog
) -> None:
    ids = _prepare_library(env)
    context = env.context
    _insert_playback_session(context, ids["Alpha"], 65.0, "2026-12-17T10:00:00+00:00")
    _insert_game_session(context, ids["Beta"], 30.0, "2026-12-17T11:00:00+00:00")
    dialog = open_dialog(context)
    record = _create_collection_via_ui(qapp, dialog, "离线统计")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "2 个成员 / 观看 1 次 / 01:05 / 游戏 1 次 / 00:30 / 已看完 0"
    )

    # The games root lives on VOL1: unplugging it excludes both members from
    # the aggregate but keeps them listed as members.
    resolver = context.library.resolver
    resolver.remove("VOL1")
    dialog._refresh_button.click()
    qapp.processEvents()
    assert _member_ids(qapp, dialog) == [ids["Alpha"], ids["Beta"]]
    assert dialog._stats_label.text() == (
        "0 个可用成员 / 观看 0 次 / 00:00 / 游戏 0 次 / 00:00 / 已看完 0 / 2 项暂不可用"
    )

    resolver.register("VOL1", env.drive)
    dialog._refresh_button.click()
    qapp.processEvents()
    assert dialog._stats_label.text() == (
        "2 个成员 / 观看 1 次 / 01:05 / 游戏 1 次 / 00:30 / 已看完 0"
    )


def _assert_two_line_rows(qapp, view, expected_count: int) -> None:
    assert view.count() == expected_count
    for row in range(view.count()):
        item = view.item(row)
        lines = item.text().splitlines()
        assert len(lines) == 2
        widget = view.itemWidget(item)
        assert isinstance(widget, TwoLineRowWidget)
        primary = widget.layout().itemAt(0).widget()
        secondary = widget.layout().itemAt(1).widget()
        assert primary.text() == lines[0]
        assert secondary.text() == lines[1]
        assert primary.isVisible()
        assert secondary.isVisible()
        assert view.visualItemRect(item).height() >= widget.minimumHeight()
        assert secondary.geometry().bottom() < widget.height()


@pytest.mark.parametrize("language", ("zh_CN", "en", "ja"))
@pytest.mark.parametrize("embedded", (False, True), ids=("dialog", "workspace"))
def test_collections_and_member_rows_show_two_lines(
    qapp, env, language: str, embedded: bool
) -> None:
    """RV-20: both lines of collection and member rows stay visible at 1120x680."""
    ids = _prepare_library(env)
    env.context.translator.set_language(language)
    record = env.service.create_collection("周末清单")
    env.service.add_items(record.id, [ids["Alpha"], ids["Beta"]])
    env.service.update_collection(record.id, name="周末清单", description="", rating=4)
    dialog = CollectionsDialog(env.context, embedded=embedded)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.resize(1120, 680)
        qapp.processEvents()
        _assert_two_line_rows(qapp, dialog._collections_list, 1)
        _assert_two_line_rows(qapp, dialog._members_list, 2)
        assert audit_layout(dialog) == []
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
