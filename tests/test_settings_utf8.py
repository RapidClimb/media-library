"""Regression tests for invalid UTF-8 and corrupt local JSON state (S3 / F-06)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_library.activity import ActivityStore
from media_library.app import bootstrap
from media_library.credentials import MemoryCredentialStore
from media_library.onboarding import OnboardingState, OnboardingStore
from media_library.playback.volumes import PlaybackVolumeStore
from media_library.settings import TMDB_CREDENTIAL_NAME, AppSettings, SettingsStore
from media_library.tasks.pending import PendingTaskStore
from media_library.ui.main_window import MainWindow
from media_library.ui_state import UiStateStore

_BAD_ENCODED_PAYLOADS = (
    ("invalid_utf8", b"\xff\xfe\x00broken"),
    ("utf16_bom", '{"language": "en"}'.encode("utf-16")),
    ("truncated_multibyte", b'{"language": "zh", "theme": "\xe4\xb8'),
    ("utf8_bom", b"\xef\xbb\xbf" + b'{"language": "en"}'),
)


@pytest.mark.parametrize(("label", "payload"), _BAD_ENCODED_PAYLOADS)
def test_settings_invalid_encoding_falls_back_and_keeps_stored_credential(
    tmp_path: Path, label: str, payload: bytes
) -> None:
    del label
    path = tmp_path / "config.json"
    path.write_bytes(payload)
    memory = MemoryCredentialStore()
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)

    loaded = store.load()

    assert loaded == AppSettings(tmdb_api_key="stored-key.value-value")
    assert path.read_bytes() == payload
    store.save(loaded)
    assert memory.get(TMDB_CREDENTIAL_NAME) == "stored-key.value-value"
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 13


@pytest.mark.parametrize(
    "payload",
    (b"{broken", b"[]", b"null", b'"text"', b'{"language": "en"} trailing'),
)
def test_settings_broken_json_or_wrong_root_falls_back(tmp_path: Path, payload: bytes) -> None:
    path = tmp_path / "config.json"
    path.write_bytes(payload)
    memory = MemoryCredentialStore()
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)

    loaded = store.load()

    assert loaded == AppSettings(tmdb_api_key="stored-key.value-value")
    assert path.read_bytes() == payload


def test_settings_valid_utf8_json_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"schema_version": 13, "language": "en", "theme": "dark"}),
        encoding="utf-8",
    )
    loaded = SettingsStore(path, credential_store=MemoryCredentialStore()).load()
    assert loaded.language == "en"
    assert loaded.theme == "dark"


@pytest.mark.parametrize(("label", "payload"), _BAD_ENCODED_PAYLOADS)
def test_ui_state_invalid_encoding_returns_default_without_deleting_file(
    tmp_path: Path, label: str, payload: bytes
) -> None:
    del label
    path = tmp_path / "ui_state.json"
    path.write_bytes(payload)
    store = UiStateStore(path)

    assert store.load() is None
    assert store.last_error == "read"
    assert path.read_bytes() == payload


@pytest.mark.parametrize(
    "payload",
    (
        json.dumps(["unexpected"]).encode(),
        json.dumps("unexpected").encode(),
        json.dumps({"schema_version": 2, "window": "bad"}).encode(),
    ),
)
def test_ui_state_wrong_root_or_window_shape_is_ignored(tmp_path: Path, payload: bytes) -> None:
    path = tmp_path / "ui_state.json"
    path.write_bytes(payload)
    store = UiStateStore(path)

    assert store.load() is None
    assert store.last_error == "invalid"
    assert path.read_bytes() == payload


def test_ui_state_valid_json_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    payload = {
        "schema_version": 2,
        "window": {
            "x": 10,
            "y": 20,
            "width": 1200,
            "height": 800,
            "maximized": False,
            "screen": "Primary",
        },
        "detail_panel_collapsed": True,
        "categories": {},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = UiStateStore(path).load()
    assert loaded is not None
    assert loaded.window.screen == "Primary"
    assert loaded.detail_panel_collapsed is True


@pytest.mark.parametrize(("label", "payload"), _BAD_ENCODED_PAYLOADS)
def test_volume_store_invalid_encoding_get_falls_back_and_can_save_again(
    tmp_path: Path, label: str, payload: bytes
) -> None:
    del label
    path = tmp_path / "playback_volumes.json"
    path.write_bytes(payload)
    media = tmp_path / "Episode 01.mkv"
    store = PlaybackVolumeStore(path)

    assert store.get(media) is None
    assert len(store) == 0
    assert store.last_error in {"read", "invalid"}
    assert path.read_bytes() == payload

    assert store.set(media, 42) == 42
    assert store.get(media) == 42
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == 1
    assert list(saved["volumes"].values()) == [42]


@pytest.mark.parametrize("payload", (b"{broken", b"[]", b'"text"', b'{"volume": 10}'))
def test_volume_store_broken_json_or_wrong_root_falls_back(tmp_path: Path, payload: bytes) -> None:
    path = tmp_path / "playback_volumes.json"
    path.write_bytes(payload)
    media = tmp_path / "Episode 02.mkv"
    store = PlaybackVolumeStore(path)

    assert store.get(media) is None
    assert len(store) == 0


@pytest.mark.parametrize(("label", "payload"), _BAD_ENCODED_PAYLOADS)
def test_other_local_json_stores_degrade_without_raising_or_deleting(
    tmp_path: Path, label: str, payload: bytes
) -> None:
    del label
    activity_path = tmp_path / "activity.json"
    activity_path.write_bytes(payload)
    activity = ActivityStore(activity_path)
    assert activity.load() == []
    assert activity.last_error in {"read", "invalid"}
    assert activity_path.read_bytes() == payload

    onboarding_path = tmp_path / "onboarding.json"
    onboarding_path.write_bytes(payload)
    onboarding = OnboardingStore(onboarding_path)
    assert onboarding.load() == OnboardingState()
    assert onboarding.last_error in {"read", "invalid"}
    assert onboarding_path.read_bytes() == payload

    pending_path = tmp_path / "pending_tasks.json"
    pending_path.write_bytes(payload)
    pending = PendingTaskStore(pending_path)
    assert pending.load() == ()
    assert pending.last_error is not None
    assert pending.is_readable() is False
    assert pending_path.read_bytes() == payload


def test_bootstrap_with_invalid_utf8_config_keeps_tmdb_credential(
    tmp_path: Path, memory_credential_store
) -> None:
    memory_credential_store.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    home = tmp_path / "home"
    home.mkdir()
    config = home / "data" / "config.json"
    config.parent.mkdir(parents=True)
    payload = b"\xff\xfe\x00broken"
    config.write_bytes(payload)

    context = bootstrap(home, console_log=False)

    assert context.settings.tmdb_api_key == "stored-key.value-value"
    assert config.read_bytes() == payload


def test_settings_huge_numeric_value_falls_back_without_crashing(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    payload = '{"schema_version": 13, "subtitle_outline": 1' + "0" * 400 + "}"
    path.write_text(payload, encoding="utf-8")
    store = SettingsStore(path, credential_store=MemoryCredentialStore())

    loaded = store.load()

    assert loaded.subtitle_outline == AppSettings().subtitle_outline
    assert path.read_text(encoding="utf-8") == payload


def test_activity_store_skips_unhashable_non_finite_and_huge_records(tmp_path: Path) -> None:
    path = tmp_path / "activity.json"
    valid = {
        "id": "ok",
        "kind": "scan",
        "title_key": "activity.task.scan",
        "status": "failed",
        "started_at": 1.0,
        "finished_at": 2.0,
        "done": 1,
        "total": 2,
    }
    records = [
        valid,
        {**valid, "id": "nan-done", "done": float("nan")},
        {**valid, "id": "inf-total", "total": float("inf")},
        {**valid, "id": "huge-time", "started_at": 10**400},
        {**valid, "id": "unhashable-status", "status": []},
        {**valid, "id": "inf-finished", "finished_at": float("inf")},
    ]
    payload = json.dumps({"schema": 1, "records": records})
    path.write_text(payload, encoding="utf-8")
    store = ActivityStore(path)

    loaded = store.load()

    assert [record.id for record in loaded] == ["ok", "nan-done", "inf-total"]
    assert loaded[1].done == 0
    assert loaded[2].total == 0
    assert store.last_error == "invalid"
    assert path.read_text(encoding="utf-8") == payload


@pytest.mark.parametrize("raw_value", ["NaN", "Infinity", "1" + "0" * 400])
def test_onboarding_store_rejects_non_finite_completed_at(tmp_path: Path, raw_value: str) -> None:
    path = tmp_path / "onboarding.json"
    payload = f'{{"schema": 1, "completed": true, "completed_at": {raw_value}}}'
    path.write_text(payload, encoding="utf-8")
    store = OnboardingStore(path)

    assert store.load() == OnboardingState()
    assert store.last_error == "invalid"
    assert path.read_text(encoding="utf-8") == payload


def test_pending_store_rejects_non_finite_bool_and_future_version(tmp_path: Path) -> None:
    path = tmp_path / "pending_tasks.json"
    entry = {"rj_code": "RJ01234567", "category": "voice"}
    payload = json.dumps(
        {
            "version": 1,
            "metadata_failures": [
                {**entry, "item_id": 1},
                {**entry, "item_id": float("inf")},
                {**entry, "item_id": True},
            ],
        }
    )
    path.write_text(payload, encoding="utf-8")
    store = PendingTaskStore(path)

    assert [task.item_id for task in store.load()] == [1]
    assert store.is_readable() is False
    assert path.read_text(encoding="utf-8") == payload

    future_payload = json.dumps({"version": 2, "metadata_failures": []})
    path.write_text(future_payload, encoding="utf-8")
    future_store = PendingTaskStore(path)

    assert future_store.load() == ()
    assert future_store.is_readable() is False
    assert path.read_text(encoding="utf-8") == future_payload


def test_main_window_starts_with_corrupt_ui_state_then_saves_new_state(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    ui_state_path = context.paths.data_dir / "ui_state.json"
    corrupt = b"\xff\xfe\x00broken"
    ui_state_path.write_bytes(corrupt)

    window = MainWindow(context)
    try:
        assert ui_state_path.read_bytes() == corrupt
        window.show()
        qapp.processEvents()
        assert wait_for_scan(window) is True
        assert window.isVisible()

        window._save_session_state_now()

        saved = json.loads(ui_state_path.read_text(encoding="utf-8"))
        assert saved["schema_version"] == 2
        assert saved["window"]["width"] > 0
        assert saved["window"]["height"] > 0
        reloaded = UiStateStore(ui_state_path)
        assert reloaded.load() is not None
        assert reloaded.last_error is None
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
