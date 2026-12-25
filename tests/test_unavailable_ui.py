"""N-14: unavailable buffer view, entry, auto-recovery and layout audits."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication
from ui_layout_audit import audit_layout, format_findings

from media_library.app import bootstrap
from media_library.library.models import ROOT_STATE_ONLINE, ROOT_STATE_VOLUME_OFFLINE
from media_library.ui.main_window import MainWindow
from media_library.unavailable import (
    REASON_MOVING,
    REASON_VOLUME_OFFLINE,
    UnavailableEntry,
    UnavailableSnapshot,
)

STAMP = "2026-12-01T08:30:00+00:00"


def _write(path: Path, data: bytes = b"data") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _setup_library(tmp_path: Path, resolver_class) -> SimpleNamespace:
    home = tmp_path / "home"
    home.mkdir()
    drive_a = tmp_path / "drive_a"
    drive_b = tmp_path / "drive_b"
    drive_a.mkdir()
    drive_b.mkdir()
    _write(drive_a / "Games" / "Alpha" / "readme.txt")
    _write(drive_b / "Anime" / "Beta" / "readme.txt")
    context = bootstrap(home, console_log=False)
    context.translator.set_language("zh_CN")
    # Drop the bootstrap defaults (they live on the real system volume) so the
    # controllable fake volumes are the only roots in play.
    for existing in context.library.list_roots():
        context.library.remove_root(existing.id)
    resolver = resolver_class({"VOL1": drive_a, "VOL2": drive_b})
    context.library.resolver = resolver
    games_root = context.library.add_root("games", drive_a / "Games")
    anime_root = context.library.add_root("anime", drive_b / "Anime")
    return SimpleNamespace(
        home=home,
        context=context,
        resolver=resolver,
        drive_a=drive_a,
        drive_b=drive_b,
        games_root=games_root,
        anime_root=anime_root,
    )


def _open_window(qapp: QApplication, env: SimpleNamespace, wait_for_scan, size=(1280, 800)):
    window = MainWindow(env.context)
    window.resize(*size)
    window.show()
    assert wait_for_scan(window), "initial scan did not finish"
    qapp.processEvents()
    return window


def _rescan(qapp: QApplication, window, wait_for_scan) -> None:
    window._stats_dirty = True
    window._start_scan()
    assert wait_for_scan(window), "rescan did not finish"
    qapp.processEvents()


def _poll_and_wait(qapp: QApplication, window, timeout: float = 5.0) -> None:
    """Trigger one background root probe and deliver its result on the UI thread."""
    window._poll_unavailable_roots()
    deadline = time.monotonic() + timeout
    while window._unavailable_probe_running and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._unavailable_probe_running is False, "unavailable probe did not finish"


def _close(qapp: QApplication, window) -> None:
    window.close()
    window.deleteLater()
    qapp.processEvents()


def _decorate(context) -> tuple[int, int]:
    games_item = context.library.list_items("games")[0]
    anime_item = context.library.list_items("anime")[0]
    context.library.set_rating(games_item.id, 4)
    tag = context.tags.create_tag("RPG", "items", "#5ad5c6")
    context.tags.set_manual_tags(games_item.id, [tag.id])
    collection = context.collections.create_collection("周末清单")
    context.collections.add_items(collection.id, [games_item.id, anime_item.id])
    return games_item.id, anime_item.id


def test_entry_button_hidden_until_items_become_unavailable(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        window._apply_catalog_stats()
        qapp.processEvents()
        assert window._unavailable_button.isHidden() is True
        assert window._unavailable_counts is not None
        assert window._unavailable_counts.total == 0
        assert window._unavailable_timer.isActive() is False

        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        qapp.processEvents()
        assert window._unavailable_button.isVisible() is True
        assert window._unavailable_button.text() == "暂不可用 1"
        assert window._unavailable_counts.volume_offline_items == 1
        assert window._unavailable_counts.total == 1
        assert window._unavailable_root_states[env.games_root.id] == ROOT_STATE_VOLUME_OFFLINE
        assert window._unavailable_timer.isActive() is True
    finally:
        _close(qapp, window)


def test_unavailable_view_lists_groups_metadata_and_actions(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan, monkeypatch
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        games_id, anime_id = _decorate(env.context)
        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        import shutil

        shutil.rmtree(env.drive_b / "Anime" / "Beta")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        qapp.processEvents()
        assert window._unavailable_button.text() == "暂不可用 2"

        window._unavailable_button.click()
        qapp.processEvents()
        assert window.current_category == "unavailable"
        assert window._page_title.text() == "暂不可用"
        assert all(not button.isChecked() for button in window._nav_buttons.values())
        page = window._unavailable_page
        assert window._stack.currentWidget() is page
        assert page.row_count == 2
        assert page.group_count == 2
        assert page.snapshot.total == 2
        assert page._summary_label.text() == (
            "暂不可用 2 项 │ 卷未连接 1 │ 路径缺失 0 │ 条目缺失 1 │ 移动中 0"
        )
        assert window._results_label.text() == "暂不可用 2 项"
        assert window._detail_panel.isHidden() is True
        assert window._detail_toggle_button.isHidden() is True
        assert window._library_controls.isHidden() is True
        assert window._search_input.isEnabled() is False
        # Every workspace header keeps the whole-library strip, including the
        # unavailable buffer (top area matches All / 全部馆藏).
        assert window._telemetry_bar.isVisible() is True
        assert len(window._telemetry_bar.cells()) == 5
        assert window._title_column.geometry().x() == 32
        assert page._relocate_button.text() == "重新定位…"
        assert page._roots_button.text() == "打开根管理…"
        assert page._activity_button.text() == "查看活动"
        assert page._body_stack.currentIndex() == 0

        rows = [page._list.item(i).text() for i in range(page._list.count())]
        joined = "\n".join(rows)
        assert "卷未连接 │ 1 个根 / 1 项" in rows[0]
        assert "游戏 │ Fake VOL1（VOL1）" in rows[1]
        assert "Alpha │ 游戏 │ 卷未连接" in rows[2]
        assert "评分 4" in rows[2]
        assert "标签 RPG" in rows[2]
        assert "合集 周末清单" in rows[2]
        assert "最后可见" in rows[2]
        assert "路径缺失 │ 0 个根 / 0 项" not in joined
        assert "条目缺失 │ 1 项" in joined
        assert "Beta │ 番剧 │ 条目缺失" in joined
        # Group headers are not selectable; entry rows are.
        from PySide6.QtCore import Qt

        assert not (page._list.item(0).flags() & Qt.ItemFlag.ItemIsSelectable)
        assert page._list.item(2).flags() & Qt.ItemFlag.ItemIsSelectable

        calls: list[str] = []
        monkeypatch.setattr(window, "_open_maintenance_dialog", lambda: calls.append("relocate"))
        monkeypatch.setattr(window, "_open_roots_dialog", lambda: calls.append("roots"))
        monkeypatch.setattr(window, "_open_activity_panel", lambda: calls.append("activity"))
        page._relocate_button.click()
        page._roots_button.click()
        page._activity_button.click()
        qapp.processEvents()
        assert calls == ["relocate", "roots", "activity"]

        # Leaving the buffer view restores the normal library chrome and data.
        window._on_category_clicked("games")
        qapp.processEvents()
        assert window.current_category == "games"
        assert window._nav_buttons["games"].isChecked() is True
        assert window._page_title.text() == "游戏"
        assert window._stack.currentWidget() is not page
        assert window._search_input.isEnabled() is True
        assert window._detail_toggle_button.isHidden() is False
        offline_items = {
            item.id for item in env.context.library.list_items("games", availability="offline")
        }
        assert offline_items == {games_id}
        assert anime_id in {
            item.id for item in env.context.library.list_items("anime", availability="missing")
        }
        # The entry stays visible while items are unavailable.
        assert window._unavailable_button.isVisible() is True
    finally:
        _close(qapp, window)


def test_recovery_poll_rescans_and_returns_entries_automatically(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        games_id, anime_id = _decorate(env.context)
        collection = env.context.collections.list_collections()[0]
        before_stats = env.context.library.catalog_stats()
        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        window._open_unavailable_view()
        qapp.processEvents()
        page = window._unavailable_page
        assert page.row_count == 1
        assert page.snapshot.counts[REASON_VOLUME_OFFLINE] == 1
        assert env.context.library.catalog_stats().offline == 1
        excluded = env.context.collections.get_collection_stats(
            collection.id, offline_root_ids=[env.games_root.id]
        )
        assert excluded.member_count == 1
        assert excluded.unavailable_count == 1

        # Plug the volume back in, then let the timer tick run.
        env.resolver.register("VOL1", env.drive_a)
        states_before = dict(window._unavailable_root_states)
        assert window._unavailable_service.recovered_root_ids(states_before) == (env.games_root.id,)
        window._poll_unavailable_roots()
        assert window._unavailable_probe_running is True
        assert window._scanning is False
        deadline = time.monotonic() + 5.0
        while window._unavailable_probe_running and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert window._unavailable_probe_running is False
        assert wait_for_scan(window), "recovery rescan did not finish"
        qapp.processEvents()
        window._apply_catalog_stats()
        qapp.processEvents()

        assert window.current_category == "unavailable"
        assert page.row_count == 0
        assert page.group_count == 0
        assert page.snapshot.is_empty is True
        assert page._body_stack.currentIndex() == 1
        assert page._empty_title.text() == "当前没有暂不可用条目"
        assert page._empty_description.text().startswith("所有已登记的根与卷都在线")
        assert window._results_label.text() == "暂不可用 0 项"
        assert window._unavailable_button.text() == "暂不可用 0"
        assert window._unavailable_button.isVisible() is True
        assert window._unavailable_counts.total == 0
        assert window._unavailable_root_states[env.games_root.id] == ROOT_STATE_ONLINE
        assert window._unavailable_timer.isActive() is False

        restored_stats = env.context.library.catalog_stats()
        assert restored_stats.available == before_stats.available
        assert restored_stats.offline == 0
        assert restored_stats.missing == 0
        restored = env.context.collections.get_collection_stats(collection.id, offline_root_ids=[])
        assert restored.member_count == 2
        assert restored.unavailable_count == 0
        # Rating, tags and collection membership survived the round trip.
        restored_item = next(
            item for item in env.context.library.list_items("games") if item.id == games_id
        )
        assert restored_item.rating == 4
        assert env.context.library.list_items("games", availability="available")[0].id == games_id
        assert anime_id in {item.id for item in env.context.library.list_items("anime")}
    finally:
        _close(qapp, window)


def test_poll_noop_and_newly_offline_root_refreshes_without_recovery(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        window._open_unavailable_view()
        qapp.processEvents()
        page = window._unavailable_page
        assert page.row_count == 1

        # Nothing changed: polling must not start a rescan.
        _poll_and_wait(qapp, window)
        assert window._scanning is False
        assert page.row_count == 1

        # The second volume also disappears while the view is open.
        env.resolver.remove("VOL2")
        _poll_and_wait(qapp, window)
        assert window._scanning is False
        window._apply_catalog_stats()
        qapp.processEvents()
        assert page.snapshot.counts[REASON_VOLUME_OFFLINE] == 2
        assert page.group_count == 1
        assert len(page.snapshot.roots) == 2
        assert page.row_count == 2
    finally:
        _close(qapp, window)


def test_command_palette_entry_opens_unavailable_view(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        spec = window._commands.get("nav.unavailable")
        assert spec is not None
        assert spec.shortcut == ""
        assert spec.title_key == "nav.unavailable"
        from media_library.ui.command_registry import SURFACE_PALETTE, CommandContext

        assert SURFACE_PALETTE in spec.surfaces
        assert spec.action is not None
        spec.action(CommandContext())
        qapp.processEvents()
        assert window.current_category == "unavailable"
        assert window._stack.currentWidget() is window._unavailable_page
        assert window._unavailable_page._body_stack.currentIndex() == 1
        assert window._unavailable_page._empty_title.text() == "当前没有暂不可用条目"
        assert window._page_title.text() == "暂不可用"
    finally:
        _close(qapp, window)


def _snapshot_with_moving() -> UnavailableSnapshot:
    return UnavailableSnapshot(
        entries=(
            UnavailableEntry(
                reason=REASON_MOVING,
                item_id=None,
                root_id=None,
                category="videos",
                name="Very Long Clip Name For Wrapping.mp4",
                title="Very Long Clip Name For Wrapping.mp4",
                relative_path="",
                full_path=r"D:\Inbox\Very Long Clip Name For Wrapping.mp4",
                root_path=r"D:\Inbox",
                volume_label="",
                volume_serial="",
                last_seen_at=STAMP,
                destination_path=r"D:\Library\videos\Very Long Clip Name For Wrapping.mp4",
                move_method="copy_verify_delete",
                operation="move",
            ),
        ),
        generated_at=STAMP,
    )


@pytest.mark.parametrize("language", ["zh_CN", "en", "ja"])
@pytest.mark.parametrize("size", [(1120, 680), (1280, 800)])
def test_unavailable_view_layout_audit_all_languages(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan, language, size
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan, size=size)
    try:
        _decorate(env.context)
        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        window._open_unavailable_view()
        window._context.translator.set_language(language)
        qapp.processEvents()
        page = window._unavailable_page
        assert page.row_count == 1

        findings = audit_layout(page)
        assert findings == [], format_findings(f"{language} {size} unavailable", findings)

        # Moving entries render with destination / method / operation labels too.
        page.render_snapshot(_snapshot_with_moving())
        qapp.processEvents()
        assert page.row_count == 1
        assert page.group_count == 1
        text = page._list.item(1).text()
        assert "Very Long Clip Name For Wrapping.mp4" in text
        audit = audit_layout(page)
        assert audit == [], format_findings(f"{language} {size} moving", audit)
    finally:
        window._context.translator.set_language("zh_CN")
        _close(qapp, window)


def test_unavailable_view_moving_row_text_and_retranslation(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        window._open_unavailable_view()
        qapp.processEvents()
        page = window._unavailable_page
        page.render_snapshot(_snapshot_with_moving())
        zh = "\n".join(page._list.item(i).text() for i in range(page._list.count()))
        assert "移动中 │ 1 项" in zh
        assert "移动中" in zh
        assert "视频" in zh or "videos" in zh
        assert "移动至" in zh
        assert "复制校验后删除" in zh
        assert "移动" in zh
        env.context.translator.set_language("en")
        qapp.processEvents()
        page.render_snapshot(_snapshot_with_moving())
        qapp.processEvents()
        en = "\n".join(page._list.item(i).text() for i in range(page._list.count()))
        assert "Moving │ 1 item(s)" in en
        assert "Moving to" in en
        assert "Copy, verify, delete" in en
        assert page._summary_label.text().startswith("Unavailable 1")
        env.context.translator.set_language("ja")
        qapp.processEvents()
        page.render_snapshot(_snapshot_with_moving())
        qapp.processEvents()
        ja = "\n".join(page._list.item(i).text() for i in range(page._list.count()))
        assert "移動中 │ 1 件" in ja
        assert "移動先" in ja
        assert "複製して確認後に削除" in ja
        assert "パス" not in ja
    finally:
        env.context.translator.set_language("zh_CN")
        _close(qapp, window)


def test_unavailable_view_is_not_persisted_as_restored_view(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        window._open_unavailable_view()
        qapp.processEvents()
        assert window.current_category == "unavailable"
        assert window._settings.view_state.category == "all"
        # Switching via a regular category updates the persisted view again.
        window._on_category_clicked("anime")
        qapp.processEvents()
        assert window.current_category == "anime"
        assert window._settings.view_state.category == "anime"
    finally:
        _close(qapp, window)


def test_poll_waits_for_window_to_be_visible(
    qapp: QApplication, tmp_path, resolver_class, wait_for_scan
) -> None:
    env = _setup_library(tmp_path, resolver_class)
    window = _open_window(qapp, env, wait_for_scan)
    try:
        env.resolver.remove("VOL1")
        _rescan(qapp, window, wait_for_scan)
        window._apply_catalog_stats()
        assert window._unavailable_timer.isActive() is True
        env.resolver.register("VOL1", env.drive_a)
        _poll_and_wait(qapp, window)
        assert wait_for_scan(window)
        deadline = time.monotonic() + 2.0
        while window._scanning and time.monotonic() < deadline:
            qapp.processEvents()
        qapp.processEvents()
        window._apply_catalog_stats()
        assert window._unavailable_root_states[env.games_root.id] == ROOT_STATE_ONLINE
        assert window._unavailable_timer.isActive() is False
    finally:
        _close(qapp, window)
