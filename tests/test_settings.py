from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.credentials import CredentialError, MemoryCredentialStore
from media_library.filters import LibraryFilterState
from media_library.settings import (
    PROXY_CREDENTIAL_NAME,
    SETTINGS_SCHEMA_VERSION,
    TMDB_CREDENTIAL_NAME,
    AppSettings,
    SettingsStore,
    encode_proxy_credentials,
    normalize_proxy_url,
)


def test_missing_file_uses_defaults(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    assert store.load() == AppSettings(language="zh_CN")


def test_save_is_atomic_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "data" / "config.json"
    store = SettingsStore(path)

    store.save(AppSettings(language="en"))

    assert store.load() == AppSettings(language="en")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw == {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "language": "en",
        "theme": "default",
        "proxy_mode": "system",
        "proxy_url": "",
        "metadata_cache_ttl_days": 30,
        "watch_folders": False,
        "auto_build_fingerprints": True,
        "local_metadata_enabled": True,
        "fulltext_search_enabled": True,
        "subtitle_font_size": 44,
        "subtitle_outline": 2.0,
        "reader_font_size": 17,
        "reader_line_height": 185,
        "reader_measure": 640,
        "replaygain_mode": "off",
        "remember_window_state": True,
        "library_view_mode": "cards",
        "reader_comic_immersive": True,
        "reader_comic_direction": "ltr",
        "reader_comic_layout": "single",
        "reader_comic_fit": "height",
        "reader_comic_webtoon": False,
        "online_metadata_sources": ["steam", "bangumi", "vndb", "tmdb", "dlsite"],
        "view_state": {
            "category": "all",
            "tags": [],
            "excluded_tags": [],
            "tag_match": "any",
            "favorites_only": False,
            "rating_min": 0,
            "year_from": None,
            "year_to": None,
            "creator": "",
            "artists": "",
            "voice_actors": "",
            "availability": "all",
            "sort": "default",
            "completion": "all",
        },
    }
    assert not path.with_name("config.json.tmp").exists()


def test_corrupt_or_unknown_settings_fall_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()

    path.write_text('{"language": "fr"}', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()

    path.write_text('{"language": "en", "theme": "neon"}', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings(language="en")

    path.write_text('["unexpected"]', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings()


def test_save_rejects_unknown_language(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    with pytest.raises(ValueError):
        store.save(AppSettings(language="fr"))
    assert not store.path.exists()


def test_theme_round_trips_and_rejects_unknown_theme(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    store.save(AppSettings(language="en", theme="dark"))
    assert store.load() == AppSettings(language="en", theme="dark")
    with pytest.raises(ValueError):
        store.save(AppSettings(theme="neon"))


def test_v1_settings_load_with_new_network_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text('{"schema_version": 1, "language": "en", "theme": "dark"}', encoding="utf-8")
    assert SettingsStore(path).load() == AppSettings(language="en", theme="dark")


def test_proxy_settings_round_trip_normalize_and_validate(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json")
    settings = AppSettings(proxy_mode="custom", proxy_url="127.0.0.1:7890")
    store.save(settings)
    loaded = store.load()
    assert loaded.proxy_mode == "custom"
    assert loaded.proxy_url == "http://127.0.0.1:7890"

    store.save(AppSettings(proxy_mode="none"))
    assert store.load().proxy_mode == "none"
    assert store.load().proxy_url == ""

    with pytest.raises(ValueError):
        store.save(AppSettings(proxy_mode="custom", proxy_url=""))
    with pytest.raises(ValueError):
        store.save(AppSettings(proxy_mode="custom", proxy_url="ftp://127.0.0.1:21"))
    with pytest.raises(ValueError):
        store.save(AppSettings(proxy_mode="neon"))
    with pytest.raises(ValueError):
        store.save(AppSettings(metadata_cache_ttl_days=0))
    assert normalize_proxy_url("https://proxy.local:8443") == "https://proxy.local:8443"


def test_invalid_or_missing_network_fields_fall_back_safely(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        '{"language": "en", "proxy_mode": "custom", "proxy_url": "ftp://bad", '
        '"metadata_cache_ttl_days": -3}',
        encoding="utf-8",
    )
    loaded = SettingsStore(path).load()
    assert loaded.proxy_mode == "system"
    assert loaded.proxy_url == ""
    assert loaded.metadata_cache_ttl_days == 30

    path.write_text('{"proxy_mode": "weird", "proxy_url": 123}', encoding="utf-8")
    loaded = SettingsStore(path).load()
    assert loaded.proxy_mode == "system"
    assert loaded.proxy_url == ""


def test_watch_folders_defaults_to_false_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    assert SettingsStore(path).load().watch_folders is False
    store = SettingsStore(path)
    store.save(AppSettings(watch_folders=True))
    assert store.load().watch_folders is True
    path.write_text('{"watch_folders": "yes"}', encoding="utf-8")
    assert store.load().watch_folders is False


def test_view_state_round_trips_and_v3_config_loads_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "language": "en",
                "theme": "dark",
                "proxy_mode": "system",
                "proxy_url": "",
                "metadata_cache_ttl_days": 30,
                "watch_folders": True,
            }
        ),
        encoding="utf-8",
    )
    store = SettingsStore(path)
    legacy = store.load()
    assert legacy.language == "en" and legacy.theme == "dark" and legacy.watch_folders is True
    assert legacy.view_state == LibraryFilterState()

    state = LibraryFilterState(
        category="games",
        tags=(3, 1),
        tag_match="all",
        favorites_only=True,
        rating_min=4,
        year_from=2020,
        year_to=2024,
        creator="Valve",
        artists="Ellen",
        voice_actors="Narrator",
        availability="available",
        sort="rating_desc",
    )
    store.save(AppSettings(language="en", view_state=state))
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION == 13
    assert raw["view_state"]["tags"] == [3, 1]
    assert store.load().view_state == state


def test_online_metadata_sources_and_tmdb_key_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)
    store.save(
        AppSettings(
            online_metadata_sources=("tmdb", "steam"),
            tmdb_api_key="  test-key.value-value  ",
        )
    )
    loaded = store.load()
    assert loaded.online_metadata_sources == ("steam", "tmdb")
    assert loaded.tmdb_api_key == "test-key.value-value"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["online_metadata_sources"] == ["steam", "tmdb"]
    assert "tmdb_api_key" not in raw
    assert store.credential_store.get(TMDB_CREDENTIAL_NAME) == "test-key.value-value"

    # All sources may be disabled; checking none is a valid choice.
    store.save(AppSettings(online_metadata_sources=()))
    assert store.load().online_metadata_sources == ()
    with pytest.raises(ValueError):
        store.save(AppSettings(online_metadata_sources=("steam", "unknown")))
    with pytest.raises(ValueError):
        store.save(AppSettings(tmdb_api_key="bad key"))
    with pytest.raises(ValueError):
        store.save(AppSettings(tmdb_api_key="x" * 513))

    store.credential_store.delete(TMDB_CREDENTIAL_NAME)
    path.write_text(
        json.dumps(
            {
                "online_metadata_sources": ["steam", "unknown", 4],
                "tmdb_api_key": "bad key",
            }
        ),
        encoding="utf-8",
    )
    loaded = store.load()
    # No schema_version means a legacy file, so the new DLsite source defaults on.
    assert loaded.online_metadata_sources == ("steam", "dlsite")
    assert loaded.tmdb_api_key == ""
    assert "tmdb_api_key" not in json.loads(path.read_text(encoding="utf-8"))
    path.write_text('{"online_metadata_sources": "steam"}', encoding="utf-8")
    loaded = store.load()
    assert loaded.online_metadata_sources == ("steam", "bangumi", "vndb", "tmdb", "dlsite")
    assert loaded.tmdb_api_key == ""


def test_legacy_plaintext_tmdb_key_is_migrated_out_of_config(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    store = SettingsStore(path, credential_store=memory)
    path.write_text(
        json.dumps(
            {
                "schema_version": 5,
                "language": "en",
                "theme": "dark",
                "online_metadata_sources": ["tmdb"],
                "tmdb_api_key": "legacy-plaintext-key",
            }
        ),
        encoding="utf-8",
    )

    loaded = store.load()

    assert loaded.tmdb_api_key == "legacy-plaintext-key"
    assert loaded.language == "en" and loaded.theme == "dark"
    assert loaded.online_metadata_sources == ("tmdb", "dlsite")
    assert memory.get(TMDB_CREDENTIAL_NAME) == "legacy-plaintext-key"
    raw_text = path.read_text(encoding="utf-8")
    assert "legacy-plaintext-key" not in raw_text
    raw = json.loads(raw_text)
    assert "tmdb_api_key" not in raw
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION == 13
    # The credential rewrite must persist the migrated sources list, otherwise
    # the next load would read the missing "dlsite" as an explicit opt-out.
    assert raw["online_metadata_sources"] == ["tmdb", "dlsite"]
    assert store.load().online_metadata_sources == ("tmdb", "dlsite")

    # Removing the file must not lose the credential; it now comes from the store.
    path.unlink()
    assert store.load().tmdb_api_key == "legacy-plaintext-key"


def test_invalid_stored_tmdb_credential_is_ignored(tmp_path: Path) -> None:
    memory = MemoryCredentialStore()
    memory.set(TMDB_CREDENTIAL_NAME, "bad key")
    store = SettingsStore(tmp_path / "config.json", credential_store=memory)
    assert store.load().tmdb_api_key == ""


def test_corrupt_settings_keep_stored_tmdb_credential(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)

    path.write_text("{not json", encoding="utf-8")
    loaded = store.load()
    assert loaded.tmdb_api_key == "stored-key.value-value"
    # Saving the fallback settings afterward must not wipe the stored credential.
    store.save(loaded)
    assert memory.get(TMDB_CREDENTIAL_NAME) == "stored-key.value-value"

    path.write_text('["unexpected"]', encoding="utf-8")
    assert store.load().tmdb_api_key == "stored-key.value-value"

    unreadable = tmp_path / "config-dir"
    unreadable.mkdir()
    fallback = SettingsStore(unreadable, credential_store=memory).load()
    assert fallback.tmdb_api_key == "stored-key.value-value"


def test_corrupt_settings_and_unrelated_save_keep_stored_proxy_credentials(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    memory = MemoryCredentialStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)

    loaded = store.load()
    store.save(loaded)

    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")
    assert memory.get(TMDB_CREDENTIAL_NAME) == "stored-key.value-value"


def test_credential_read_failure_does_not_delete_secrets_on_unrelated_controller_save(
    tmp_path: Path,
) -> None:
    from media_library.ui.settings_controller import SettingsController

    class FailingReadStore(MemoryCredentialStore):
        def __init__(self) -> None:
            super().__init__()
            self.fail_reads = True

        def get(self, name: str) -> str | None:
            if self.fail_reads:
                raise OSError("temporary credential store read failure")
            return super().get(name)

    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": "http://proxy.local:8080",
            }
        ),
        encoding="utf-8",
    )
    memory = FailingReadStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)
    loaded = store.load()
    assert loaded.tmdb_api_key == "" and loaded.proxy_password == ""
    memory.fail_reads = False

    controller = SettingsController(
        SimpleNamespace(settings_store=store, settings=loaded, dlsite_sync=None)
    )
    assert controller.set_theme("dark") is True

    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")
    assert memory.get(TMDB_CREDENTIAL_NAME) == "stored-key.value-value"


def test_controller_explicit_clears_still_remove_credentials(tmp_path: Path) -> None:
    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    memory.set(TMDB_CREDENTIAL_NAME, "stored-key.value-value")
    store = SettingsStore(path, credential_store=memory)
    store.save(
        AppSettings(
            online_metadata_sources=("steam",),
            proxy_mode="custom",
            proxy_url="http://proxy.local:8080",
            proxy_username="alice",
            proxy_password="hunter2",
            tmdb_api_key="stored-key.value-value",
        )
    )
    controller = SettingsController(
        SimpleNamespace(settings_store=store, settings=store.load(), dlsite_sync=None)
    )

    assert controller.set_online_metadata_sources(["steam"], "") is True
    assert memory.get(TMDB_CREDENTIAL_NAME) is None
    assert memory.get(PROXY_CREDENTIAL_NAME) is not None

    assert controller.set_network_settings("system", "") is True
    assert memory.get(PROXY_CREDENTIAL_NAME) is None


def test_network_save_after_credential_read_failure_preserves_matching_password(
    tmp_path: Path,
) -> None:
    class FailingReadStore(MemoryCredentialStore):
        def __init__(self) -> None:
            super().__init__()
            self.fail_reads = True

        def get(self, name: str) -> str | None:
            if self.fail_reads:
                raise OSError("temporary credential store read failure")
            return super().get(name)

    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": "http://proxy.local:8080",
            }
        ),
        encoding="utf-8",
    )
    memory = FailingReadStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    store = SettingsStore(path, credential_store=memory)
    loaded = store.load()
    assert loaded.proxy_username == "" and loaded.proxy_password == ""
    memory.fail_reads = False

    controller = SettingsController(
        SimpleNamespace(settings_store=store, settings=loaded, dlsite_sync=None)
    )
    assert (
        controller.set_network_settings(
            "custom",
            "http://proxy.local:8080",
            proxy_username="alice",
        )
        is True
    )
    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")
    assert controller.settings.proxy_password == "hunter2"


def test_network_save_with_unreadable_credentials_refuses_to_erase_password(
    tmp_path: Path,
) -> None:
    class AlwaysFailingReadStore(MemoryCredentialStore):
        def __init__(self) -> None:
            super().__init__()
            self.fail_reads = True

        def get(self, name: str) -> str | None:
            if self.fail_reads:
                raise OSError("credential store read failure")
            return super().get(name)

    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": "http://proxy.local:8080",
            }
        ),
        encoding="utf-8",
    )
    memory = AlwaysFailingReadStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    store = SettingsStore(path, credential_store=memory)
    controller = SettingsController(
        SimpleNamespace(settings_store=store, settings=store.load(), dlsite_sync=None)
    )

    assert (
        controller.set_network_settings(
            "custom",
            "http://proxy.local:8080",
            proxy_username="alice",
        )
        is False
    )
    memory.fail_reads = False
    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")


def test_store_proxy_username_only_reuses_matching_saved_password(tmp_path: Path) -> None:
    memory = MemoryCredentialStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    store = SettingsStore(tmp_path / "config.json", credential_store=memory)

    store.save(
        AppSettings(
            proxy_mode="custom",
            proxy_url="http://proxy.local:8080",
            proxy_username="alice",
            proxy_password="",
        )
    )

    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")


def test_store_proxy_password_required_when_changing_saved_account(tmp_path: Path) -> None:
    memory = MemoryCredentialStore()
    memory.set(PROXY_CREDENTIAL_NAME, encode_proxy_credentials("alice", "hunter2"))
    store = SettingsStore(tmp_path / "config.json", credential_store=memory)

    with pytest.raises(CredentialError):
        store.save(
            AppSettings(
                proxy_mode="custom",
                proxy_url="http://proxy.local:8080",
                proxy_username="bob",
                proxy_password="",
            )
        )
    assert memory.get(PROXY_CREDENTIAL_NAME) == encode_proxy_credentials("alice", "hunter2")


def test_credential_failure_is_reported_and_config_is_not_written(tmp_path: Path) -> None:
    class FailingStore:
        def get(self, name: str) -> str | None:
            raise CredentialError(5, "CredReadW failed")

        def set(self, name: str, value: str) -> None:
            raise CredentialError(5, "CredWriteW failed")

        def delete(self, name: str) -> None:
            raise CredentialError(5, "CredDeleteW failed")

    path = tmp_path / "config.json"
    store = SettingsStore(path, credential_store=FailingStore())
    with pytest.raises(CredentialError):
        store.save(AppSettings(language="en", tmdb_api_key="secret-value"))
    assert not path.exists()
    # Reading must not crash when Credential Manager is unavailable.
    assert store.load() == AppSettings()


def test_legacy_settings_default_to_all_online_sources(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text('{"schema_version": 4, "language": "en"}', encoding="utf-8")
    loaded = SettingsStore(path).load()
    assert loaded.language == "en"
    assert loaded.online_metadata_sources == ("steam", "bangumi", "vndb", "tmdb", "dlsite")
    assert loaded.tmdb_api_key == ""


def test_auto_build_fingerprints_defaults_to_true_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)
    assert AppSettings().auto_build_fingerprints is True
    assert store.load().auto_build_fingerprints is True

    store.save(AppSettings(auto_build_fingerprints=False))
    assert store.load().auto_build_fingerprints is False
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION == 13
    assert raw["auto_build_fingerprints"] is False
    store.save(AppSettings(auto_build_fingerprints=True))
    assert store.load().auto_build_fingerprints is True
    assert json.loads(path.read_text(encoding="utf-8"))["auto_build_fingerprints"] is True

    # Legacy files have no key and non-boolean values fall back to the default.
    path.write_text('{"schema_version": 6, "language": "en"}', encoding="utf-8")
    assert store.load().auto_build_fingerprints is True
    for invalid in ('"yes"', "0", "1", "null", "[]"):
        path.write_text('{"auto_build_fingerprints": ' + invalid + "}", encoding="utf-8")
        assert store.load().auto_build_fingerprints is True

    with pytest.raises(ValueError, match="auto_build_fingerprints must be a boolean"):
        store.save(AppSettings(auto_build_fingerprints="yes"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="auto_build_fingerprints must be a boolean"):
        store.save(AppSettings(auto_build_fingerprints=1))  # type: ignore[arg-type]


def _controller_context(path: Path):
    store = SettingsStore(path)
    context = SimpleNamespace(settings_store=store, settings=AppSettings())
    return context, store


def test_settings_controller_saves_auto_build_fingerprints(tmp_path: Path) -> None:
    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    context, store = _controller_context(path)
    controller = SettingsController(context)
    assert controller.settings.auto_build_fingerprints is True

    assert controller.set_auto_build_fingerprints(False) is True
    assert controller.settings.auto_build_fingerprints is False
    assert context.settings.auto_build_fingerprints is False
    assert store.load().auto_build_fingerprints is False
    assert json.loads(path.read_text(encoding="utf-8"))["auto_build_fingerprints"] is False
    assert controller.last_error_key is None

    # The same value is an accepted no-op.
    assert controller.set_auto_build_fingerprints(False) is True
    assert controller.set_auto_build_fingerprints(True) is True
    assert controller.settings.auto_build_fingerprints is True
    assert store.load().auto_build_fingerprints is True

    for invalid in (1, 0, "yes", None):
        with pytest.raises(ValueError, match="auto_build_fingerprints must be a boolean"):
            controller.set_auto_build_fingerprints(invalid)  # type: ignore[arg-type]
    assert controller.settings.auto_build_fingerprints is True


def test_settings_controller_keeps_auto_build_fingerprints_on_save_failure(
    tmp_path: Path, monkeypatch
) -> None:
    from media_library.ui.settings_controller import SettingsController

    path = tmp_path / "config.json"
    context, store = _controller_context(path)
    controller = SettingsController(context)

    def fail_save(_settings):
        raise OSError("read only")

    monkeypatch.setattr(store, "save", fail_save)
    assert controller.set_auto_build_fingerprints(False) is False
    assert controller.last_error_key == "error.save_auto_fingerprints"
    assert controller.settings.auto_build_fingerprints is True
    assert context.settings.auto_build_fingerprints is True
    assert not path.exists()


def test_player_settings_defaults_round_trip_and_legacy_v9_files(tmp_path: Path) -> None:
    defaults = AppSettings()
    assert defaults.subtitle_font_size == 44
    assert defaults.subtitle_outline == 2.0
    assert defaults.replaygain_mode == "off"

    # A schema v9 file predates the player fields and must load their defaults.
    path = tmp_path / "config.json"
    path.write_text('{"schema_version": 9, "language": "en", "theme": "dark"}', encoding="utf-8")
    legacy = SettingsStore(path).load()
    assert legacy.language == "en" and legacy.theme == "dark"
    assert legacy.subtitle_font_size == 44
    assert legacy.subtitle_outline == 2.0
    assert legacy.replaygain_mode == "off"

    store = SettingsStore(path)
    store.save(
        AppSettings(
            subtitle_font_size=52,
            subtitle_outline=3.5,
            replaygain_mode="track",
        )
    )
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == SETTINGS_SCHEMA_VERSION == 13
    assert raw["subtitle_font_size"] == 52
    assert raw["subtitle_outline"] == 3.5
    assert raw["replaygain_mode"] == "track"
    loaded = store.load()
    assert loaded.subtitle_font_size == 52
    assert loaded.subtitle_outline == 3.5
    assert loaded.replaygain_mode == "track"


def test_player_settings_reject_invalid_values_and_load_falls_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    store = SettingsStore(path)

    bad_payloads = [
        {"subtitle_font_size": 23},
        {"subtitle_font_size": 73},
        {"subtitle_font_size": True},
        {"subtitle_font_size": "44"},
        {"subtitle_font_size": 44.0},
        {"subtitle_outline": -0.5},
        {"subtitle_outline": 6.5},
        {"subtitle_outline": True},
        {"subtitle_outline": "2.0"},
        {"replaygain_mode": "clip"},
        {"replaygain_mode": None},
    ]
    for payload in bad_payloads:
        path.write_text(json.dumps(payload), encoding="utf-8")
        loaded = store.load()
        assert loaded.subtitle_font_size == 44, payload
        assert loaded.subtitle_outline == 2.0, payload
        assert loaded.replaygain_mode == "off", payload

    # Integer outline values are accepted and normalized to float.
    path.write_text('{"subtitle_outline": 3}', encoding="utf-8")
    assert store.load().subtitle_outline == 3.0

    with pytest.raises(ValueError, match="Subtitle font size"):
        store.save(AppSettings(subtitle_font_size=100))
    with pytest.raises(ValueError, match="Subtitle font size"):
        store.save(AppSettings(subtitle_font_size=True))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Subtitle outline"):
        store.save(AppSettings(subtitle_outline=7.0))
    with pytest.raises(ValueError, match="Subtitle outline"):
        store.save(AppSettings(subtitle_outline=float("nan")))
    with pytest.raises(ValueError, match="Unsupported replaygain_mode"):
        store.save(AppSettings(replaygain_mode="clip"))
    assert not path.exists() or "schema_version" not in json.loads(path.read_text("utf-8"))
