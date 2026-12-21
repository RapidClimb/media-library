"""UI coverage for phase 2 local metadata, manual covers, rules, and settings."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from media_library.app import bootstrap
from media_library.settings import SettingsStore
from media_library.ui import metadata_dialog as metadata_dialog_module
from media_library.ui.local_metadata_dialog import LocalMetadataDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_derivation_dialog import MetadataDerivationDialog
from media_library.ui.metadata_dialog import MetadataDialog
from media_library.ui.metadata_health_dialog import MetadataHealthDialog
from media_library.ui.settings_dialog import SettingsDialog

NFO_TEXT = """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>NFO 标题</title>
  <studio>NFO 社团</studio>
  <plot>来自本地 NFO 的简介。</plot>
  <releasedate>2026-12-19</releasedate>
</movie>
"""


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def local_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    voice = home / "音声"
    voice.mkdir(parents=True, exist_ok=True)
    stem = "[社团A] 标题"
    _write(voice / f"{stem}.mp3")
    (voice / f"{stem}.nfo").write_text(NFO_TEXT, encoding="utf-8")
    Image.new("RGB", (48, 48), (140, 90, 60)).save(voice / f"{stem}.png")
    context.library.scan(categories=["voice"])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home, voice, stem
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _item(context, stem: str):
    return next(item for item in context.library.list_items("voice") if item.name == f"{stem}.mp3")


def test_metadata_dialog_local_button_cover_and_apply(qapp, local_window) -> None:
    _win, context, _home, voice, stem = local_window
    item = _item(context, stem)
    assert item.cover_path is not None and Path(str(item.cover_path)).is_file()
    assert Path(str(item.cover_path)) == voice / f"{stem}.png"

    dialog = MetadataDialog(context, item)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._local_button.text().startswith("本地元数据")
        assert "候选字段" in dialog._local_button.toolTip()
        assert dialog._cover_button.text() == "封面：本地…"
        assert "只读" in dialog._cover_button.toolTip()
        assert len(dialog._local_probe.candidates) >= 2

        local = LocalMetadataDialog(context, item)
        local.show()
        qapp.processEvents()
        assert local._stack.currentWidget() is local._content_page
        assert local._candidate_list.count() == len(dialog._local_probe.candidates)
        assert "本地封面" in local._summary_label.text()
        assert local._apply_button.isEnabled() is True
        assert local._apply_button.text().startswith("写入所选为本地字段")
        # Select the NFO candidate explicitly (first candidate in source order).
        local._candidate_list.setCurrentRow(0)
        qapp.processEvents()
        local._apply_button.click()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.fields["title"] == "NFO 标题"
        assert effective.origins["title"] == "local"
        assert effective.source_details["title"] == f"nfo: {stem}.nfo"
        assert effective.fields["creator"] == "NFO 社团"
        assert "已写入" in local._status_label.text()
        assert local._apply_button.isEnabled() is False
        local.close()
    finally:
        dialog.close()
        qapp.processEvents()


def test_local_dialog_keeps_manual_fields_and_conflict_unchecked(qapp, local_window) -> None:
    _win, context, _home, _voice, stem = local_window
    item = _item(context, stem)
    context.metadata.set_manual_fields(item.id, {"creator": "手填社团"})

    local = LocalMetadataDialog(context, item)
    local.show()
    qapp.processEvents()
    try:
        local._candidate_list.setCurrentRow(0)
        qapp.processEvents()
        creator_row = None
        for row in range(local._field_list.count()):
            entry = local._field_list.item(row)
            if entry.data(Qt.ItemDataRole.UserRole) == "creator":
                creator_row = entry
                break
        assert creator_row is not None
        assert "手填社团" in creator_row.text()
        assert "手动字段保持不变" in creator_row.text()
        assert not creator_row.flags() & Qt.ItemFlag.ItemIsUserCheckable

        local._apply_button.click()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.fields["creator"] == "手填社团"
        assert effective.origins["creator"] == "manual"
        assert "creator" not in context.metadata.local_fields(item.id)
        assert effective.fields["title"] == "NFO 标题"
        assert effective.origins["title"] == "local"
        assert "已写入" in local._status_label.text()
    finally:
        local.close()
        qapp.processEvents()


def test_manual_cover_choose_and_clear_never_touches_local_file(
    qapp, local_window, tmp_path: Path, monkeypatch
) -> None:
    _win, context, _home, voice, stem = local_window
    item = _item(context, stem)
    local_cover = voice / f"{stem}.png"
    original_bytes = local_cover.read_bytes()
    custom = tmp_path / "custom.png"
    Image.new("RGB", (96, 64), (30, 120, 200)).save(custom)

    dialog = MetadataDialog(context, item)
    dialog.show()
    qapp.processEvents()
    try:
        monkeypatch.setattr(
            metadata_dialog_module.QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(custom), ""),
        )
        dialog._choose_manual_cover()
        qapp.processEvents()
        assert dialog._cover_state.source == "manual"
        assert dialog._cover_button.text() == "封面：手动…"
        stored = context.metadata_covers.manual_cover_path(item.id)
        assert stored is not None and stored.is_file()
        assert "已设置手动封面" in dialog._status_label.text()
        assert local_cover.read_bytes() == original_bytes
        assert custom.is_file()

        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        dialog._clear_manual_cover()
        qapp.processEvents()
        assert dialog._cover_state.source == "local"
        assert dialog._cover_button.text() == "封面：本地…"
        assert "已清除手动封面" in dialog._status_label.text()
        assert local_cover.read_bytes() == original_bytes
        assert context.metadata_covers.manual_cover_path(item.id) is None
    finally:
        dialog.close()
        qapp.processEvents()


def test_derivation_dialog_crud_and_live_preview(qapp, local_window) -> None:
    _win, context, _home, _voice, stem = local_window
    item = _item(context, stem)
    dialog = MetadataDerivationDialog(context, item)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._rule_list.count() == 4
        assert dialog._rule_list.currentRow() == 0
        preview = dialog._preview_label.text()
        assert "匹配成功" in preview
        assert "社团A" in preview

        dialog._pattern_edit.setText("[")
        qapp.processEvents()
        assert "规则无法预览" in dialog._preview_label.text()

        dialog._start_new_rule()
        qapp.processEvents()
        dialog._name_edit.setText("我的标题规则")
        dialog._pattern_edit.setText(r"^(.+?)\s*标题$")
        dialog._template_edits["title"].setText("{1}")
        qapp.processEvents()
        assert "匹配成功" in dialog._preview_label.text()
        assert "[社团A]" in dialog._preview_label.text()
        dialog._save_rule()
        qapp.processEvents()
        assert dialog._status_label.text() == "规则已保存。"
        assert dialog._rule_list.count() == 5
        saved = [
            rule for rule in context.derivation_rules.list_rules() if rule.name == "我的标题规则"
        ]
        assert len(saved) == 1 and saved[0].fields == {"title": "{1}"}

        dialog._start_new_rule()
        dialog._save_rule()
        qapp.processEvents()
        assert "无法保存规则" in dialog._status_label.text()
    finally:
        dialog.close()
        qapp.processEvents()


def test_settings_local_metadata_toggle_disables_reading(qapp, local_window) -> None:
    win, context, _home, _voice, stem = local_window
    item = _item(context, stem)
    dialog = SettingsDialog(context, win)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._local_metadata_checkbox.isChecked() is True
        assert dialog._local_metadata_top_level_hint.text() == context.translator.tr(
            "settings.local_metadata.top_level_hint"
        )
        dialog._local_metadata_checkbox.click()
        qapp.processEvents()
        assert context.settings.local_metadata_enabled is False
        assert win._settings.local_metadata_enabled is False
        persisted = SettingsStore(context.paths.settings_path).load()
        assert persisted.local_metadata_enabled is False

        local = LocalMetadataDialog(context, item)
        local.show()
        qapp.processEvents()
        assert local._stack.currentWidget() is local._empty_state
        assert local._empty_state.text() == "本地元数据读取已关闭"
        assert local._top_level_hint.text() == context.translator.tr(
            "local_metadata.top_level_hint"
        )
        assert local._rules_button.isEnabled() is False
        assert local._apply_button.isEnabled() is False
        local.close()

        dialog._local_metadata_checkbox.click()
        qapp.processEvents()
        assert context.settings.local_metadata_enabled is True
    finally:
        dialog.close()
        qapp.processEvents()


def test_health_dialog_shows_category_and_voice_specific_issues(qapp, local_window) -> None:
    _win, context, _home, _voice, _stem = local_window
    # No fields applied yet: a voice item needs cover, creator, artists, voice actors,
    # description, tags, link, and release date.
    health = MetadataHealthDialog(context)
    health.show()
    qapp.processEvents()
    try:
        text = health._list.item(0).text()
        assert text.startswith("[音声] ")
        assert "缺画师" in text
        assert "缺声优" in text
        assert "缺画师" in health._summary_label.text()
    finally:
        health.close()
        qapp.processEvents()


def test_derivation_dialog_follows_language_until_user_renames(qapp, local_window) -> None:
    _win, context, _home, _voice, stem = local_window
    item = _item(context, stem)
    dialog = MetadataDerivationDialog(context, item)
    dialog.show()
    qapp.processEvents()
    try:
        first = dialog._rule_list.item(0).text()
        assert "方括号社团 + 标题" in first
        assert dialog._name_edit.text() == "方括号社团 + 标题"

        context.translator.set_language("en")
        dialog._refresh_rules()
        qapp.processEvents()
        assert "Bracket creator + title" in dialog._rule_list.item(0).text()
        assert dialog._name_edit.text() == "Bracket creator + title"
        dialog._save_rule()
        qapp.processEvents()

        context.translator.set_language("ja")
        dialog._refresh_rules()
        qapp.processEvents()
        assert "角かっこサークル + タイトル" in dialog._rule_list.item(0).text()
        assert dialog._name_edit.text() == "角かっこサークル + タイトル"

        dialog._name_edit.setText("我的自定义名称")
        dialog._save_rule()
        qapp.processEvents()
        context.translator.set_language("en")
        dialog._refresh_rules()
        qapp.processEvents()
        assert "我的自定义名称" in dialog._rule_list.item(0).text()
        assert dialog._name_edit.text() == "我的自定义名称"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
