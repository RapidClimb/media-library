from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QScrollArea

from media_library.app import bootstrap
from media_library.metadata import (
    MetadataCandidate,
    MetadataMatcher,
    MetadataProviderRegistry,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_dialog import MetadataDialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def metadata_window(qapp, tmp_path: Path, wait_for_scan):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    voice = home / "音声"
    _write(voice / "clip.mp3")
    _write(voice / "RJ01234567 夜のサンプル.mp3")
    context.library.scan(categories=["voice"])
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    assert wait_for_scan(win) is True
    yield win, context, home
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _select(win: MainWindow, qapp, category: str, name: str):
    win._nav_buttons[category].click()
    qapp.processEvents()
    items = win._model.items()
    row = next(index for index, item in enumerate(items) if item.name == name)
    win._list_view.setCurrentIndex(win._model.index(row, 0))
    qapp.processEvents()
    return win._model.item(row)


def test_metadata_button_summary_title_and_search_in_main_window(qapp, metadata_window) -> None:
    win, context, _home = metadata_window
    item = _select(win, qapp, "voice", "clip.mp3")
    assert win._metadata_button.isHidden() is False
    assert win._metadata_button.text() == "元数据…"
    assert win._detail_title.text() == "clip"
    assert win._detail_field_widgets["metadata"].isHidden() is True

    context.metadata.set_manual_fields(
        item.id,
        {
            "title": "手动标题",
            "original_title": "原文标题",
            "creator": "某社团",
            "release_date": "2026-12-01",
            "description": "一段简介",
        },
    )
    win._reload_items(preserve_selection=True)
    qapp.processEvents()
    current = win._current_item
    assert current.title == "clip"
    assert current.display_title == "手动标题"
    assert current.effective_title == "手动标题"
    assert win._detail_title.text() == "手动标题"
    assert win._detail_field_widgets["metadata"].isHidden() is False
    summary = win._detail_values["metadata"].text()
    assert "原文标题：原文标题" in summary
    assert "作者 / 社团：某社团" in summary
    assert "发售日期：2026-12-01" in summary
    assert "简介：一段简介" in summary
    assert win._metadata_button.text() == "元数据…"
    row = next(index for index, entry in enumerate(win._model.items()) if entry.id == item.id)
    assert win._model.data(win._model.index(row, 0), Qt.ItemDataRole.DisplayRole) == "手动标题"

    win._search_input.setText("手动标题")
    qapp.processEvents()
    assert [item.name for item in win._model.items()] == ["clip.mp3"]
    assert win._results_label.text() == "找到 1 个条目"
    win._search_input.clear()
    qapp.processEvents()
    _select(win, qapp, "voice", "clip.mp3")

    assert win.set_language("en") is True
    qapp.processEvents()
    assert win._detail_title.text() == "手动标题"
    summary_en = win._detail_values["metadata"].text()
    assert "Original title: 原文标题" in summary_en
    assert "Creator: 某社团" in summary_en
    assert "Release date: 2026-12-01" in summary_en
    assert "Description: 一段简介" in summary_en
    assert win._metadata_button.text() == "Metadata…"


def test_metadata_dialog_dlsite_candidate_manual_roundtrip(
    qapp, metadata_window, monkeypatch
) -> None:
    win, context, _home = metadata_window
    del win
    item = next(
        item
        for item in context.library.list_items("voice")
        if item.name == "RJ01234567 夜のサンプル.mp3"
    )
    dialog = MetadataDialog(context, item)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        assert dialog._candidate_list.isHidden() is False
        assert dialog._candidate_empty_label.isHidden() is True
        initial = dialog._candidates[0]
        assert initial.provider_id == "dlsite"
        assert initial.provider_item_id == "RJ01234567"
        assert initial.confidence == 95
        assert dialog._candidate_list.currentRow() == 0
        assert dialog._bind_button.isEnabled() is True
        candidate_text = dialog._candidate_list.item(0).text()
        assert "DLsite" in candidate_text
        assert "RJ01234567" in candidate_text
        assert "置信度 95%" in candidate_text
        assert "不会在对话框中联网查询" in candidate_text
        assert "获取新媒体 / 重新获取 / 全量获取" in candidate_text
        assert dialog._unbind_button.isEnabled() is False
        assert dialog._binding_label.text() == "尚未绑定来源。"
        assert (
            "DLsite — 仅识别编号 / 链接（对话框不联网；请用主界面的获取按钮）"
            in dialog._providers_label.text()
        )
        assert "IGDB — 未配置（接口已预留）" in dialog._providers_label.text()

        dialog._inputs["title"].setText("手动标题")
        dialog._inputs["creator"].setText("手动社团")
        dialog._save_manual()
        qapp.processEvents()
        assert dialog._status_label.text() == "手动元数据已保存。"
        assert context.metadata.manual_fields(item.id) == {
            "title": "手动标题",
            "creator": "手动社团",
        }
        assert dialog._title_label.text() == "手动标题"

        dialog._bind_selected_candidate()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.link is not None
        assert effective.link.provider_item_id == "RJ01234567"
        assert effective.link.confidence == 95
        assert effective.fields["title"] == "手动标题"
        assert effective.fields["creator"] == "手动社团"
        assert dialog._unbind_button.isEnabled() is True
        assert "DLsite / RJ01234567" in dialog._binding_label.text()
        assert "置信度：95%" in dialog._binding_label.text()
        assert "https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html" in (
            dialog._binding_label.text()
        )
        assert dialog._status_label.text() == (
            "已绑定 DLsite / RJ01234567。来源字段已应用，手动字段保持不变。"
        )

        dialog._lookup_input.setText(
            "https://www.dlsite.com/maniax/work/=/product_id/RJ02345678.html"
        )
        dialog._search_clicked()
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        assert dialog._candidates[0].provider_item_id == "RJ02345678"
        assert dialog._candidates[0].confidence == 100
        assert "置信度 100%" in dialog._candidate_list.item(0).text()
        dialog._bind_selected_candidate()
        effective = context.metadata.effective(item.id)
        assert effective.link is not None
        assert effective.link.provider_item_id == "RJ02345678"
        assert effective.link.confidence == 100
        assert effective.fields["title"] == "手动标题"

        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        dialog._unbind()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.link is None
        assert effective.fields["title"] == "手动标题"
        assert effective.fields["creator"] == "手动社团"
        assert dialog._binding_label.text() == "尚未绑定来源。"
        assert dialog._unbind_button.isEnabled() is False
        assert dialog._status_label.text() == "已解除来源绑定，手动字段已保留。"
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()

    reopened = MetadataDialog(context, item)
    try:
        assert reopened._inputs["title"].text() == "手动标题"
        assert reopened._inputs["creator"].text() == "手动社团"
        assert reopened._inputs["description"].toPlainText() == ""
        assert reopened._candidate_list.count() == 1
        assert reopened._candidate_list.item(0).text().count("置信度 95%") == 1
    finally:
        reopened.close()
        reopened.deleteLater()
        qapp.processEvents()


class FakeMetadataProvider:
    configured = True
    online_lookup_enabled = True
    identify_only = False
    provider_id = "fake"
    display_name = "Fake Source"

    def find_candidates(self, query):
        if "lookup" not in query.text:
            return []
        return [
            MetadataCandidate(
                provider_id="fake",
                provider_item_id="F-001",
                confidence=73,
                reason="test_match",
                title="来源标题",
                original_title="来源原文",
                creator="来源社团",
                release_date="2026-02-03",
                description="来源简介",
                source_url="https://example.test/work/F-001",
            )
        ]


def test_metadata_dialog_applies_provider_fields_and_validates_manual(
    qapp, metadata_window, monkeypatch
) -> None:
    win, context, _home = metadata_window
    del win
    context.metadata_matcher = MetadataMatcher(MetadataProviderRegistry([FakeMetadataProvider()]))
    item = next(item for item in context.library.list_items("voice") if item.name == "clip.mp3")
    dialog = MetadataDialog(context, item)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._candidate_list.isHidden() is True
        assert dialog._candidate_empty_label.isHidden() is False
        assert dialog._bind_button.isEnabled() is False
        assert "Fake Source — 在线查询可用" in dialog._providers_label.text()

        dialog._inputs["title"].setText("手动标题")
        dialog._save_manual()
        dialog._inputs["description"].setPlainText("x" * 6001)
        warnings: list[tuple] = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
        dialog._save_manual()
        assert len(warnings) == 1
        assert warnings[0][1] == "无法保存元数据"
        assert context.metadata.manual_fields(item.id) == {"title": "手动标题"}

        dialog._lookup_input.setText("lookup text")
        dialog._search_clicked()
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        text = dialog._candidate_list.item(0).text()
        assert "Fake Source" in text
        assert "F-001" in text
        assert "置信度 73%" in text
        assert "来源标题" in text
        assert dialog._bind_button.isEnabled() is True

        dialog._bind_button.click()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.link is not None
        assert effective.link.provider_id == "fake"
        assert effective.link.provider_item_id == "F-001"
        assert effective.link.source_url == "https://example.test/work/F-001"
        assert effective.fields["title"] == "手动标题"
        assert effective.origins["title"] == "manual"
        assert effective.fields["original_title"] == "来源原文"
        assert effective.origins["original_title"] == "provider"
        assert effective.fields["creator"] == "来源社团"
        assert effective.fields["release_date"] == "2026-02-03"
        assert effective.fields["description"] == "来源简介"
        assert dialog._inputs["title"].text() == "手动标题"
        assert dialog._inputs["description"].placeholderText() == "来源简介"
        assert dialog._inputs["original_title"].placeholderText() == "来源原文"
        assert "Fake Source / F-001" in dialog._binding_label.text()
        assert "置信度：73%" in dialog._binding_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_metadata_dialog_manual_fields_scroll_and_keep_save_button_visible(
    qapp, metadata_window
) -> None:
    # RV-2 regression: at the default 1120x800 the nine manual fields must
    # scroll inside the left column instead of overlapping each other, and the
    # status/save row stays pinned below the scroll area.
    win, context, _home = metadata_window
    item = _select(win, qapp, "voice", "clip.mp3")
    dialog = MetadataDialog(context, item, win)
    try:
        dialog.show()
        dialog.resize(1120, 800)
        qapp.processEvents()
        scroll = dialog.findChild(QScrollArea, "metadataManualScroll")
        assert scroll is not None
        assert scroll.widgetResizable() is True
        assert scroll.widget().isAncestorOf(dialog._inputs["description"]) is True
        assert scroll.isAncestorOf(dialog._save_button) is False
        scroll_bottom = scroll.mapTo(dialog, scroll.rect().bottomLeft()).y()
        button_top = dialog._save_button.mapTo(dialog, dialog._save_button.rect().topLeft()).y()
        assert scroll_bottom < button_top
        assert button_top + dialog._save_button.height() <= dialog.height()
        assert dialog._save_button.isVisible() is True
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


def test_metadata_button_opens_dialog(qapp, metadata_window, monkeypatch) -> None:
    import media_library.ui.main_window_detail as main_window_module

    win, _context, _home = metadata_window
    _select(win, qapp, "voice", "clip.mp3")
    calls: list[tuple] = []

    class FakeDialog:
        def __init__(self, context, item, parent) -> None:
            calls.append((item.name, parent is win))

        def exec(self) -> int:
            calls.append(("exec",))
            return 0

    monkeypatch.setattr(main_window_module, "MetadataDialog", FakeDialog)
    win._metadata_button.click()
    qapp.processEvents()
    assert calls[0] == ("clip.mp3", True)
    assert ("exec",) in calls
