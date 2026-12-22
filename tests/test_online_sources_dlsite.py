"""DLsite as a real online-metadata source switch (settings schema 8).

DLsite keeps two independent roles:

* online metadata fetching -- ``DlsiteMetadataSync`` plus the main-window fetch
  actions, controlled by the ``"dlsite"`` entry of ``online_metadata_sources``
  (enabled by default);
* local RJ recognition -- ``DlsiteProvider`` in the metadata dialog/registry,
  which has to keep working even when online fetching is switched off.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from media_library.app import bootstrap
from media_library.credentials import MemoryCredentialStore
from media_library.metadata import (
    DlsiteMetadataSync,
    DlsiteProvider,
    DlsiteWork,
    MetadataMatcher,
    MetadataQuery,
    extract_rj_codes,
    online_registry,
)
from media_library.settings import (
    ONLINE_METADATA_SOURCE_IDS,
    SETTINGS_SCHEMA_VERSION,
    AppSettings,
    SettingsStore,
    normalize_online_metadata_sources,
)
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_dialog import MetadataDialog
from media_library.ui.metadata_health_dialog import MetadataHealthDialog
from media_library.ui.settings_dialog import SettingsDialog

ALL_SOURCES = ("steam", "bangumi", "vndb", "tmdb", "dlsite")
WITHOUT_DLSITE = ("steam", "bangumi", "vndb", "tmdb")
RJ_URL = "https://www.dlsite.com/maniax/work/=/product_id/RJ01234567.html"


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# --------------------------------------------------------------------------- settings schema


def test_default_settings_include_dlsite_and_save_writes_schema_8(tmp_path: Path) -> None:
    assert SETTINGS_SCHEMA_VERSION == 13
    assert ONLINE_METADATA_SOURCE_IDS == ALL_SOURCES
    assert AppSettings().online_metadata_sources == ALL_SOURCES
    assert normalize_online_metadata_sources(["dlsite", "steam", "dlsite"]) == ("steam", "dlsite")
    with pytest.raises(ValueError):
        normalize_online_metadata_sources(["dlsite", "unknown"])

    path = tmp_path / "config.json"
    store = SettingsStore(path)
    store.save(AppSettings())

    assert store.load().online_metadata_sources == ALL_SOURCES
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION == 13
    assert raw["online_metadata_sources"] == list(ALL_SOURCES)


def test_disabling_dlsite_persists_and_is_not_readded_on_load(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)
    store.save(AppSettings(online_metadata_sources=WITHOUT_DLSITE))

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 13
    assert raw["online_metadata_sources"] == list(WITHOUT_DLSITE)
    # Both the running store and a fresh store (next application start) keep it off.
    assert store.load().online_metadata_sources == WITHOUT_DLSITE
    assert SettingsStore(path).load().online_metadata_sources == WITHOUT_DLSITE

    # Checking only DLsite and checking nothing are both honoured.
    store.save(AppSettings(online_metadata_sources=("dlsite",)))
    assert SettingsStore(path).load().online_metadata_sources == ("dlsite",)
    store.save(AppSettings(online_metadata_sources=()))
    assert SettingsStore(path).load().online_metadata_sources == ()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Schema 7 (or earlier) could not know about the DLsite switch: default it on.
        ({"schema_version": 7, "online_metadata_sources": list(WITHOUT_DLSITE)}, ALL_SOURCES),
        ({"schema_version": 7, "online_metadata_sources": ["tmdb"]}, ("tmdb", "dlsite")),
        ({"schema_version": 5, "online_metadata_sources": ["steam"]}, ("steam", "dlsite")),
        ({"schema_version": 7, "online_metadata_sources": []}, ("dlsite",)),
        ({"online_metadata_sources": ["steam"]}, ("steam", "dlsite")),
        # No source list at all means the default (all sources, DLsite included).
        ({"schema_version": 7}, ALL_SOURCES),
        ({"schema_version": 4, "language": "en"}, ALL_SOURCES),
        ({}, ALL_SOURCES),
        # A malformed schema marker is treated as legacy, so the new source defaults on.
        ({"schema_version": "8", "online_metadata_sources": ["steam"]}, ("steam", "dlsite")),
        ({"schema_version": True, "online_metadata_sources": ["steam"]}, ("steam", "dlsite")),
        ({"schema_version": -1, "online_metadata_sources": ["steam"]}, ("steam", "dlsite")),
        # Schema 8+ files express an explicit opt-out by omitting "dlsite".
        ({"schema_version": 8, "online_metadata_sources": list(WITHOUT_DLSITE)}, WITHOUT_DLSITE),
        ({"schema_version": 8, "online_metadata_sources": []}, ()),
        ({"schema_version": 8, "online_metadata_sources": ["tmdb"]}, ("tmdb",)),
        # Future schema versions are never migrated again.
        ({"schema_version": 10, "online_metadata_sources": ["steam"]}, ("steam",)),
        # Invalid source containers keep the existing "enable all sources" fallback.
        ({"schema_version": 8, "online_metadata_sources": "steam"}, ALL_SOURCES),
        ({"schema_version": 7, "online_metadata_sources": "steam"}, ALL_SOURCES),
    ],
)
def test_dlsite_source_migration_is_one_time(
    tmp_path: Path, raw: dict, expected: tuple[str, ...]
) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert SettingsStore(path).load().online_metadata_sources == expected


def test_legacy_credential_rewrite_keeps_migrated_dlsite_source(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    store = SettingsStore(path, credential_store=memory)
    path.write_text(
        json.dumps(
            {
                "schema_version": 7,
                "language": "en",
                "online_metadata_sources": ["tmdb"],
                "tmdb_api_key": "legacy-plaintext-key",
            }
        ),
        encoding="utf-8",
    )

    first = store.load()

    assert first.online_metadata_sources == ("tmdb", "dlsite")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 13
    # The rewrite must persist the migrated list; a bare schema bump would make
    # the next load read the missing "dlsite" as an explicit opt-out.
    assert raw["online_metadata_sources"] == ["tmdb", "dlsite"]
    assert "tmdb_api_key" not in raw
    assert store.load().online_metadata_sources == ("tmdb", "dlsite")


# --------------------------------------------------------------------------- settings controller


def _controller_context(path: Path):
    store = SettingsStore(path)
    context = SimpleNamespace(settings_store=store, settings=AppSettings())
    return context, store


def test_settings_controller_toggles_dlsite(tmp_path: Path) -> None:
    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    context, store = _controller_context(path)
    controller = SettingsController(context)

    assert controller.set_online_metadata_sources(WITHOUT_DLSITE, "") is True
    assert controller.settings.online_metadata_sources == WITHOUT_DLSITE
    assert context.settings.online_metadata_sources == WITHOUT_DLSITE
    assert store.load().online_metadata_sources == WITHOUT_DLSITE
    assert json.loads(path.read_text(encoding="utf-8"))["online_metadata_sources"] == list(
        WITHOUT_DLSITE
    )
    assert controller.last_error_key is None

    assert controller.set_online_metadata_sources(ALL_SOURCES, "") is True
    assert controller.settings.online_metadata_sources == ALL_SOURCES
    assert context.settings.online_metadata_sources == ALL_SOURCES
    assert store.load().online_metadata_sources == ALL_SOURCES
    assert json.loads(path.read_text(encoding="utf-8"))["online_metadata_sources"] == list(
        ALL_SOURCES
    )


def test_settings_controller_keeps_dlsite_on_when_save_fails(tmp_path: Path, monkeypatch) -> None:
    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    context, store = _controller_context(path)
    controller = SettingsController(context)
    assert controller.set_online_metadata_sources(WITHOUT_DLSITE, "") is True
    assert controller.set_online_metadata_sources(ALL_SOURCES, "") is True
    before = path.read_text(encoding="utf-8")

    def fail_save(_settings: AppSettings) -> None:
        raise OSError("read only")

    monkeypatch.setattr(store, "save", fail_save)
    assert controller.set_online_metadata_sources(WITHOUT_DLSITE, "") is False
    assert controller.last_error_key == "error.save_metadata_sources"
    assert controller.settings.online_metadata_sources == ALL_SOURCES
    assert context.settings.online_metadata_sources == ALL_SOURCES
    assert path.read_text(encoding="utf-8") == before

    # Unknown source ids are rejected before touching the previous setting.
    assert controller.set_online_metadata_sources(("steam", "bogus"), "") is False
    assert controller.last_error_key == "error.save_metadata_sources"
    assert controller.settings.online_metadata_sources == ALL_SOURCES


# --------------------------------------------------------------------------- local RJ recognition


def test_dlsite_switch_off_keeps_local_rj_recognition_and_provider_active(monkeypatch) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_API_KEY", raising=False)
    monkeypatch.delenv("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", raising=False)
    assert extract_rj_codes("作品 RJ01234567 与 RJ02345678") == ["RJ01234567", "RJ02345678"]

    provider = DlsiteProvider()
    query = MetadataQuery(item_title="RJ01234567 夜の作品")
    candidates = provider.find_candidates(query)
    assert [candidate.provider_item_id for candidate in candidates] == ["RJ01234567"]
    assert candidates[0].provider_id == "dlsite"
    assert candidates[0].reason == "rj_in_title"
    assert candidates[0].source_url == RJ_URL

    calls: list[str] = []

    def fake_http(method, url, headers, body):
        del method, headers, body
        calls.append(url)
        return 404, b"{}"

    # With only Steam switched on, the other remote sources stay off while the
    # local DLsite identifier is still active and recognised.
    settings = AppSettings(online_metadata_sources=("steam",))
    registry = online_registry(settings_supplier=lambda: settings, http_request=fake_http)
    statuses = {status.provider_id: status for status in registry.statuses()}
    assert statuses["dlsite"].enabled is True
    assert statuses["dlsite"].state == "identify_only"
    assert statuses["steam"].state == "online"
    assert statuses["bangumi"].state == "disabled"
    assert statuses["vndb"].state == "disabled"
    assert statuses["tmdb"].state == "disabled"
    assert registry.get("steam").source_enabled is True
    assert registry.get("bangumi").source_enabled is False
    assert [item.provider_id for item in registry.active_providers()] == ["dlsite", "steam"]

    matcher = MetadataMatcher(registry)
    # A disabled source is never queried, even when explicitly requested.
    assert matcher.search(query, provider_ids=["bangumi", "vndb"]) == []
    assert calls == []
    results = matcher.search(query)
    assert [(item.provider_id, item.provider_item_id) for item in results] == [
        ("dlsite", "RJ01234567")
    ]
    assert calls and all("steampowered.com" in url for url in calls)

    # Disabling every online source leaves only the local DLsite identifier active;
    # it still recognises RJ codes without sending any request.
    calls.clear()
    none_enabled = AppSettings(online_metadata_sources=())
    off_registry = online_registry(settings_supplier=lambda: none_enabled, http_request=fake_http)
    assert [item.provider_id for item in off_registry.active_providers()] == ["dlsite"]
    results = MetadataMatcher(off_registry).search(query)
    assert [(item.provider_id, item.provider_item_id) for item in results] == [
        ("dlsite", "RJ01234567")
    ]
    assert calls == []


def test_metadata_dialog_local_dlsite_identify_still_works_with_source_off(
    qapp, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "音声" / "RJ01234567 夜の作品.mp3", b"audio")
    context.library.scan(categories=["voice"])
    context.settings_store.save(AppSettings(online_metadata_sources=WITHOUT_DLSITE))
    item = context.library.list_items("voice")[0]

    dialog = MetadataDialog(context, item)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog._candidate_list.count() == 1
        initial = dialog._candidates[0]
        assert initial.provider_id == "dlsite"
        assert initial.provider_item_id == "RJ01234567"
        assert initial.source_url == RJ_URL
        values = [
            dialog._source_combo.itemData(index) for index in range(dialog._source_combo.count())
        ]
        assert values[0] == "__identify__"
        # DLsite stays a local identifier here, never an online lookup entry.
        assert "dlsite" not in values
        assert {"steam", "bangumi", "vndb"} <= set(values)
        assert "DLsite — 仅识别编号 / 链接" in dialog._providers_label.text()

        dialog._bind_selected_candidate()
        qapp.processEvents()
        effective = context.metadata.effective(item.id)
        assert effective.link is not None and effective.link.provider_id == "dlsite"
        assert effective.link.provider_item_id == "RJ01234567"
        assert effective.link.source_url == RJ_URL
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- settings dialog


def test_settings_dialog_dlsite_checkbox_saves_and_restores_switch(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    dialog = None
    try:
        assert wait_for_scan(window) is True
        dialog = SettingsDialog(context, window)
        dialog.show()
        qapp.processEvents()

        assert list(dialog._source_checkboxes) == list(ALL_SOURCES)
        checkbox = dialog._source_checkboxes["dlsite"]
        assert checkbox.objectName() == "settingsCheck"
        assert checkbox.isChecked() is True
        assert checkbox.text() == "DLsite"
        assert checkbox.accessibleName() == "DLsite"
        assert "按 RJ 编号在线获取作品信息" in checkbox.toolTip()
        assert "关闭只停用在线获取" in checkbox.toolTip()
        assert "本地 RJ 编号识别" in checkbox.toolTip()
        assert "DLsite" in dialog._sources_hint.text()

        checkbox.setChecked(False)
        dialog._on_save_sources_clicked()
        qapp.processEvents()
        assert window._settings.online_metadata_sources == WITHOUT_DLSITE
        assert context.settings.online_metadata_sources == WITHOUT_DLSITE
        assert dialog._sources_status_label.text() == "来源设置已保存并立即生效。"
        assert checkbox.isChecked() is False
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["schema_version"] == 13
        assert saved["online_metadata_sources"] == list(WITHOUT_DLSITE)

        # English copy is translated from the same catalogue keys.
        dialog._language_combo.setCurrentIndex(dialog._language_combo.findData("en"))
        qapp.processEvents()
        assert window._translator.language == "en"
        checkbox = dialog._source_checkboxes["dlsite"]
        assert checkbox.text() == "DLsite"
        assert "Fetch work details online by RJ code" in checkbox.toolTip()
        assert "does not affect local RJ code recognition" in checkbox.toolTip()
        assert "DLsite" in dialog._sources_hint.text()
        assert checkbox.isChecked() is False

        # Re-checking and saving restores the previous enabled state.
        checkbox.setChecked(True)
        dialog._on_save_sources_clicked()
        qapp.processEvents()
        assert window._settings.online_metadata_sources == ALL_SOURCES
        assert context.settings.online_metadata_sources == ALL_SOURCES
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["schema_version"] == 13
        assert saved["online_metadata_sources"] == list(ALL_SOURCES)
        assert SettingsStore(home / "data" / "config.json").load().online_metadata_sources == (
            ALL_SOURCES
        )
    finally:
        if dialog is not None:
            dialog.close()
            qapp.processEvents()
        window.close()
        window.deleteLater()
        qapp.processEvents()


# --------------------------------------------------------------------------- main window gating


class _FakeClient:
    """DLsite client double that does not check cancellation after its request."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self.gate = gate
        self.started = threading.Event()
        self.calls: list[str] = []

    def fetch_work(self, product_id: str, *, cancel_event=None) -> DlsiteWork:
        del cancel_event
        self.calls.append(product_id)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(timeout=5.0)
        return DlsiteWork(
            product_id=product_id,
            title=f"取得标题 {product_id}",
            creator="取得社团",
            release_date="2024-05-06",
            description="取得的简介",
            genres=("ASMR",),
            cover_url=None,
            source_url=f"https://www.dlsite.com/maniax/work/=/product_id/{product_id}.html",
        )

    def download_cover(self, url: str, *, cancel_event=None) -> bytes:
        del url, cancel_event
        return b""


def _wait_for_metadata_idle(qapp, win: MainWindow, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not win._metadata_sync_active and win._metadata_sync_worker is None:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def _window_with_voice_items(
    qapp, tmp_path: Path, wait_for_scan, *, gate: threading.Event | None = None
):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "音声" / "RJ01234567 夜の作品.mp3", b"audio")
    _write(home / "音声" / "RJ02345678 朝の作品.mp3", b"audio")
    _write(home / "视频" / "RJ04567890 普通视频.mp4", b"video")
    client = _FakeClient(gate=gate)
    context.dlsite_sync = DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )
    win = MainWindow(context)
    win.show()
    assert wait_for_scan(win) is True
    qapp.processEvents()
    return win, client, context, home


def _close_window(qapp, win: MainWindow) -> None:
    win.close()
    win.deleteLater()
    qapp.processEvents()


def test_main_window_dlsite_switch_gates_buttons_and_fetch_entry_points(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    win, client, context, home = _window_with_voice_items(qapp, tmp_path, wait_for_scan)
    dialog = MetadataHealthDialog(context, win, sync_host=win)
    dialog.fetch_new_requested.connect(win._fetch_new_metadata)
    dialog.fetch_all_requested.connect(lambda: win._fetch_all_metadata(parent=dialog))
    dialog.retry_failed_requested.connect(win._retry_failed_metadata)
    dialog.show()
    qapp.processEvents()
    try:
        assert win._settings.online_metadata_sources == ALL_SOURCES
        assert dialog._sync_frame.isHidden() is False
        assert dialog._fetch_new_metadata_button.isHidden() is False
        assert dialog._fetch_new_metadata_button.isEnabled() is True
        assert dialog._fetch_new_metadata_button.text() == "获取新媒体（2）"
        assert dialog._fetch_all_metadata_button.isHidden() is False
        assert dialog._fetch_all_metadata_button.isEnabled() is True
        assert dialog._fetch_all_metadata_button.text() == "全量获取（2）"
        win._on_category_clicked("voice")
        qapp.processEvents()
        assert win._current_item is not None
        assert win._refetch_metadata_button.isHidden() is False
        assert win._refetch_metadata_button.isEnabled() is True

        # Switching the source off saves schema 8 without "dlsite" and hides every
        # DLsite online action at once.
        assert win.set_online_metadata_sources(WITHOUT_DLSITE, "") is True
        dialog.refresh_sync()
        qapp.processEvents()
        assert win._settings.online_metadata_sources == WITHOUT_DLSITE
        assert context.settings.online_metadata_sources == WITHOUT_DLSITE
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["schema_version"] == 13
        assert saved["online_metadata_sources"] == list(WITHOUT_DLSITE)
        assert dialog._sync_frame.isHidden() is True
        assert win._refetch_metadata_button.isHidden() is True
        # Detail repopulation calls this directly; it must keep the gate too.
        win._update_refetch_button()
        qapp.processEvents()
        assert win._refetch_metadata_button.isHidden() is True
        # The non-DLsite actions (selection-bar metadata match / health dialog) stay.
        assert win._selection_bar.metadata_button.isEnabled() is True
        assert "metadata_health" in win._tool_actions_by_key

        calls: list[str] = []
        with monkeypatch.context() as patch:
            patch.setattr(
                win._metadata_ctl, "start", lambda *a, **k: calls.append("start") or False
            )
            patch.setattr(
                win._metadata_ctl, "start_new", lambda *a, **k: calls.append("start_new") or False
            )
            patch.setattr(
                win._metadata_ctl,
                "retry_pending",
                lambda *a, **k: calls.append("retry_pending") or False,
            )
            patch.setattr(
                QMessageBox,
                "question",
                lambda *a, **k: calls.append("question") or QMessageBox.StandardButton.Yes,
            )
            win._fetch_new_metadata()
            win._fetch_all_metadata()
            win._refetch_current_metadata()
            win._retry_failed_metadata()
            qapp.processEvents()
        assert calls == []
        assert client.calls == []
        assert win._metadata_ctl.active is False

        # Re-checking restores the buttons and the real click path works again.
        assert win.set_online_metadata_sources(ALL_SOURCES, "") is True
        dialog.refresh_sync()
        qapp.processEvents()
        saved = json.loads((home / "data" / "config.json").read_text(encoding="utf-8"))
        assert saved["schema_version"] == 13
        assert saved["online_metadata_sources"] == list(ALL_SOURCES)
        assert dialog._sync_frame.isHidden() is False
        assert dialog._fetch_new_metadata_button.isHidden() is False
        assert dialog._fetch_new_metadata_button.isEnabled() is True
        assert dialog._fetch_new_metadata_button.text() == "获取新媒体（2）"
        assert dialog._fetch_all_metadata_button.isHidden() is False
        assert dialog._fetch_all_metadata_button.isEnabled() is True
        assert win._refetch_metadata_button.isHidden() is False
        assert win._refetch_metadata_button.isEnabled() is True

        dialog._fetch_new_metadata_button.click()
        assert _wait_for_metadata_idle(qapp, win) is True
        assert sorted(client.calls) == ["RJ01234567", "RJ02345678"]
        assert dialog._fetch_new_metadata_button.text() == "获取新媒体（0）"
    finally:
        dialog.close()
        dialog.deleteLater()
        _close_window(qapp, win)


def test_window_started_with_dlsite_off_keeps_actions_hidden(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "音声" / "RJ01234567 夜の作品.mp3", b"audio")
    context.settings_store.save(AppSettings(online_metadata_sources=WITHOUT_DLSITE))
    context.settings = context.settings_store.load()
    client = _FakeClient()
    context.dlsite_sync = DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )
    win = MainWindow(context)
    win.show()
    qapp.processEvents()
    dialog = MetadataHealthDialog(context, win, sync_host=win)
    dialog.show()
    qapp.processEvents()
    try:
        assert wait_for_scan(win) is True
        qapp.processEvents()
        assert win._settings.online_metadata_sources == WITHOUT_DLSITE
        assert dialog._sync_frame.isHidden() is True
        assert dialog._fetch_new_metadata_button.isVisible() is False
        assert dialog._fetch_all_metadata_button.isVisible() is False
        assert dialog._retry_failed_metadata_button.isVisible() is False

        win._on_category_clicked("voice")
        qapp.processEvents()
        assert win._current_item is not None
        assert win._refetch_metadata_button.isHidden() is True

        win._fetch_new_metadata()
        win._fetch_all_metadata()
        win._refetch_current_metadata()
        win._retry_failed_metadata()
        qapp.processEvents()
        assert client.calls == []
        assert win._metadata_ctl.active is False
        # Local recognition is independent: the RJ item is still in the library and
        # its title is unchanged by the online switch.
        voice = next(item for item in context.library.list_items("voice"))
        assert "RJ01234567" in voice.name
        assert context.metadata.effective(voice.id).link is None
    finally:
        dialog.close()
        dialog.deleteLater()
        _close_window(qapp, win)


def test_disabling_dlsite_cancels_in_flight_sync_and_discards_late_answer(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    gate = threading.Event()
    win, client, context, _home = _window_with_voice_items(qapp, tmp_path, wait_for_scan, gate=gate)
    cancel_calls: list[str] = []
    original_cancel = win._metadata_ctl.cancel
    dialog = MetadataHealthDialog(context, win, sync_host=win)
    dialog.fetch_new_requested.connect(win._fetch_new_metadata)
    dialog.fetch_all_requested.connect(lambda: win._fetch_all_metadata(parent=dialog))
    dialog.retry_failed_requested.connect(win._retry_failed_metadata)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog._fetch_new_metadata_button.isEnabled() is True
        dialog._fetch_new_metadata_button.click()
        assert client.started.wait(timeout=3.0) is True
        assert win._metadata_ctl.active is True
        first_rj = client.calls[0]
        assert win._metadata_ctl.total == 2

        def tracked_cancel() -> None:
            cancel_calls.append("cancel")
            original_cancel()

        monkeypatch.setattr(win._metadata_ctl, "cancel", tracked_cancel)
        assert win.set_online_metadata_sources(WITHOUT_DLSITE, "") is True
        qapp.processEvents()
        assert cancel_calls == ["cancel"]
        assert win._task_center._metadata_cancel is not None
        assert win._task_center._metadata_cancel.is_set() is True
        dialog.refresh_sync()
        assert dialog._sync_frame.isHidden() is True
        assert win._refetch_metadata_button.isHidden() is True

        # Let the in-flight request finish. The worker must stop at that boundary:
        # no second target is requested and the late answer is not applied.
        gate.set()
        assert _wait_for_metadata_idle(qapp, win) is True
        assert client.calls == [first_rj]
        assert win._metadata_ctl.stop_reason == "cancelled"
        assert win._task_center.metadata_active is False
        for item in context.library.list_items("voice"):
            assert context.metadata.effective(item.id).link is None
        assert win._metadata_ctl.pending_count() == 0
        # Actions stay hidden after the worker reports its cancelled result.
        dialog.refresh_sync()
        assert dialog._sync_frame.isHidden() is True
        assert win._refetch_metadata_button.isHidden() is True

        # Re-enabling is enough to offer both targets again.
        assert win.set_online_metadata_sources(ALL_SOURCES, "") is True
        dialog.refresh_sync()
        qapp.processEvents()
        assert dialog._sync_frame.isHidden() is False
        assert dialog._fetch_new_metadata_button.isHidden() is False
        assert dialog._fetch_new_metadata_button.isEnabled() is True
        assert dialog._fetch_new_metadata_button.text() == "获取新媒体（2）"
    finally:
        dialog.close()
        dialog.deleteLater()
        gate.set()
        _close_window(qapp, win)
