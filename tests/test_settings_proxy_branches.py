"""Branch coverage for proxy, credential and validation paths in settings.py."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.credentials import CredentialError, MemoryCredentialStore
from media_library.settings import (
    MAX_PROXY_CREDENTIAL_CHARS,
    AppSettings,
    SettingsStore,
    build_proxy_url_with_credentials,
    decode_proxy_credentials,
    effective_proxy_url,
    normalize_api_key,
    normalize_online_metadata_sources,
    normalize_proxy_url,
    split_proxy_url_credentials,
)


class _FakeCredentialStore:
    """Configurable public get/set/delete store for failure path tests."""

    def __init__(
        self,
        *,
        values: dict[str, str] | None = None,
        get_error: BaseException | None = None,
        set_error: BaseException | None = None,
        delete_error: BaseException | None = None,
    ) -> None:
        self.values = dict(values or {})
        self.get_error = get_error
        self.set_error = set_error
        self.delete_error = delete_error

    def get(self, name: str) -> str | None:
        if self.get_error is not None:
            raise self.get_error
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        if self.set_error is not None:
            raise self.set_error
        self.values[name] = value

    def delete(self, name: str) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        self.values.pop(name, None)


def _write_config(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_proxy_url_validation_url_helpers_and_ipv6_brackets() -> None:
    for value in ("http://host:99999", "http://host:abc"):
        with pytest.raises(ValueError, match="Proxy URL has an invalid port"):
            normalize_proxy_url(value)

    assert split_proxy_url_credentials("http://user:pass@[::1]:8080") == (
        "http://[::1]:8080",
        "user",
        "pass",
    )
    assert split_proxy_url_credentials("http://[::1]") == ("http://[::1]", "", "")
    assert build_proxy_url_with_credentials("http://proxy.local:8080", "", "") == (
        "http://proxy.local:8080"
    )
    assert build_proxy_url_with_credentials("http://proxy.local:8080", "alice", "") == (
        "http://alice@proxy.local:8080"
    )
    assert build_proxy_url_with_credentials("http://[::1]:8080", "alice", "secret") == (
        "http://alice:secret@[::1]:8080"
    )
    assert build_proxy_url_with_credentials("http://[::1]", "alice", "secret") == (
        "http://alice:secret@[::1]"
    )


def test_decode_proxy_credentials_rejects_malformed_payloads() -> None:
    assert decode_proxy_credentials("{not-json") is None
    assert decode_proxy_credentials("[]") is None
    assert decode_proxy_credentials(json.dumps({"username": 1, "password": "x"})) is None
    assert decode_proxy_credentials(json.dumps({"username": "x", "password": 1})) is None
    assert decode_proxy_credentials(json.dumps({"username": "", "password": ""})) is None
    too_long = "x" * (MAX_PROXY_CREDENTIAL_CHARS + 1)
    assert decode_proxy_credentials(json.dumps({"username": too_long, "password": ""})) is None
    assert decode_proxy_credentials(json.dumps({"username": "", "password": too_long})) is None
    assert decode_proxy_credentials(json.dumps({"username": "alice", "password": "pw"})) == (
        "alice",
        "pw",
    )


def test_effective_proxy_url_falls_back_safely() -> None:
    def broken_resolver() -> str:
        raise RuntimeError("runtime resolution failed")

    fallback = SimpleNamespace(runtime_proxy_url=broken_resolver, proxy_url="http://proxy:8080")
    assert effective_proxy_url(fallback) == ""

    invalid_resolver = SimpleNamespace(runtime_proxy_url=lambda: 123, proxy_url="http://proxy:8080")
    assert effective_proxy_url(invalid_resolver) == "http://proxy:8080"

    non_string_proxy = SimpleNamespace(runtime_proxy_url=lambda: None, proxy_url=456)
    assert effective_proxy_url(non_string_proxy) == ""

    direct = SimpleNamespace(runtime_proxy_url=lambda: "http://runtime:8080", proxy_url="ignored")
    assert effective_proxy_url(direct) == "http://runtime:8080"


def test_normalize_online_sources_and_api_key_reject_invalid_types() -> None:
    for value in ("nfo", b"nfo", 123):
        with pytest.raises(ValueError, match="collection of source IDs"):
            normalize_online_metadata_sources(value)
    assert normalize_online_metadata_sources(["tmdb", "steam"]) == ("steam", "tmdb")
    with pytest.raises(ValueError, match="API key must be a string"):
        normalize_api_key(123)


def test_runtime_proxy_url_passthrough_and_invalid_value_fallback() -> None:
    inline = AppSettings(proxy_url="http://user:pass@proxy.local:8080")
    assert inline.runtime_proxy_url() == "http://user:pass@proxy.local:8080"

    invalid = AppSettings(
        proxy_url="http://host:99999",
        proxy_username="alice",
        proxy_password="secret",
    )
    assert invalid.runtime_proxy_url() == ""


def test_load_rejects_invalid_reader_choice_and_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path,
        {
            "schema_version": "bad",
            "language": "en",
            "reader_line_height": 999,
            "reader_measure": 999,
        },
    )
    loaded = SettingsStore(path, credential_store=MemoryCredentialStore()).load()
    assert loaded.language == "en"
    assert loaded.reader_line_height == 185
    assert loaded.reader_measure == 640

    for schema in (True, -1, "7"):
        _write_config(path, {"schema_version": schema, "language": "en"})
        assert SettingsStore(path, credential_store=MemoryCredentialStore()).load().language == "en"


@pytest.mark.parametrize(
    "error",
    [
        CredentialError(5, "CredReadW failed"),
        OSError("credential store unavailable"),
    ],
)
def test_load_ignores_credential_store_read_failure(tmp_path: Path, error: BaseException) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path, {"language": "en", "proxy_mode": "custom", "proxy_url": "http://proxy:8080"}
    )
    store = SettingsStore(path, credential_store=_FakeCredentialStore(get_error=error))
    loaded = store.load()
    assert loaded.proxy_mode == "custom"
    assert loaded.proxy_url == "http://proxy:8080"
    assert loaded.proxy_username == ""
    assert loaded.proxy_password == ""


def test_legacy_proxy_migration_tolerates_rewrite_failure(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path,
        {
            "schema_version": 5,
            "language": "en",
            "proxy_mode": "custom",
            "proxy_url": "http://alice:secret@proxy.local:8080",
        },
    )

    def fail_write(target: Path, payload: dict) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("media_library.settings.write_json_atomic", fail_write)
    memory = MemoryCredentialStore()
    loaded = SettingsStore(path, credential_store=memory).load()
    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.proxy_username == "alice"
    assert loaded.proxy_password == "secret"


def test_load_ignores_non_string_legacy_tmdb_key(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path,
        {
            "schema_version": 13,
            "language": "en",
            "tmdb_api_key": 123,
            "online_metadata_sources": ["steam"],
        },
    )
    memory = MemoryCredentialStore()
    loaded = SettingsStore(path, credential_store=memory).load()
    assert loaded.tmdb_api_key == ""
    assert loaded.online_metadata_sources == ("steam",)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert "tmdb_api_key" not in raw


@pytest.mark.parametrize(
    "error",
    [
        CredentialError(5, "CredWriteW failed"),
        OSError("credential store unavailable"),
    ],
)
def test_legacy_tmdb_migration_strips_disk_keeps_session_value_on_store_failure(
    tmp_path: Path, error: BaseException
) -> None:
    path = tmp_path / "config.json"
    _write_config(path, {"schema_version": 13, "language": "en", "tmdb_api_key": "legacy-key"})
    store = SettingsStore(path, credential_store=_FakeCredentialStore(set_error=error))
    loaded = store.load()
    assert loaded.tmdb_api_key == "legacy-key"
    disk_text = path.read_text(encoding="utf-8")
    assert "legacy-key" not in disk_text
    assert "tmdb_api_key" not in json.loads(disk_text)


@pytest.mark.parametrize(
    "error",
    [CredentialError(5, "CredWriteW failed"), OSError("credential store unavailable")],
)
def test_combined_proxy_and_tmdb_store_failure_strips_both_without_cross_overwrite(
    tmp_path: Path, error: BaseException
) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path,
        {
            "schema_version": 5,
            "language": "en",
            "proxy_mode": "custom",
            "proxy_url": "http://alice:hunter2@proxy.local:8080",
            "online_metadata_sources": ["tmdb"],
            "tmdb_api_key": "tmdb-secret-key",
        },
    )
    store = SettingsStore(path, credential_store=_FakeCredentialStore(set_error=error))
    loaded = store.load()

    assert loaded.proxy_username == "alice" and loaded.proxy_password == "hunter2"
    assert loaded.tmdb_api_key == "tmdb-secret-key"
    disk_text = path.read_text(encoding="utf-8")
    for secret in ("hunter2", "alice", "tmdb-secret-key"):
        assert secret not in disk_text
    raw = json.loads(disk_text)
    assert raw["proxy_url"] == "http://proxy.local:8080"
    assert "tmdb_api_key" not in raw
    assert raw["schema_version"] == 13
    assert raw["online_metadata_sources"] == ["tmdb", "dlsite"]


def test_store_and_disk_rewrite_both_fail_keep_session_secrets_and_warn_only(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    path = tmp_path / "config.json"
    _write_config(
        path,
        {
            "schema_version": 13,
            "language": "en",
            "proxy_mode": "custom",
            "proxy_url": "http://alice:hunter2@proxy.local:8080",
            "tmdb_api_key": "tmdb-secret-key",
        },
    )

    def fail_write(target: Path, payload: dict) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("media_library.settings.write_json_atomic", fail_write)
    store = SettingsStore(
        path, credential_store=_FakeCredentialStore(set_error=OSError("no store"))
    )
    loaded = store.load()

    assert loaded.proxy_password == "hunter2"
    assert loaded.tmdb_api_key == "tmdb-secret-key"
    assert "hunter2" not in caplog.text and "tmdb-secret-key" not in caplog.text


def test_legacy_tmdb_migration_tolerates_rewrite_failure(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "config.json"
    _write_config(path, {"schema_version": 13, "language": "en", "tmdb_api_key": "legacy-key"})

    def fail_write(target: Path, payload: dict) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("media_library.settings.write_json_atomic", fail_write)
    memory = MemoryCredentialStore()
    loaded = SettingsStore(path, credential_store=memory).load()
    assert loaded.tmdb_api_key == "legacy-key"
    assert memory.get("tmdb-api-key") == "legacy-key"


def test_save_rejects_invalid_proxy_credentials_and_boolean_fields(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json", credential_store=MemoryCredentialStore())
    too_long = "x" * (MAX_PROXY_CREDENTIAL_CHARS + 1)

    with pytest.raises(ValueError, match="Proxy credentials must be strings"):
        store.save(
            AppSettings(
                proxy_mode="custom",
                proxy_url="http://proxy:8080",
                proxy_username=123,
            )
        )
    with pytest.raises(ValueError, match="Proxy credentials must be strings"):
        store.save(
            AppSettings(
                proxy_mode="custom",
                proxy_url="http://proxy:8080",
                proxy_password=123,
            )
        )
    with pytest.raises(ValueError, match="at most"):
        store.save(
            AppSettings(
                proxy_mode="custom",
                proxy_url="http://proxy:8080",
                proxy_username=too_long,
            )
        )
    with pytest.raises(ValueError, match="at most"):
        store.save(
            AppSettings(
                proxy_mode="custom",
                proxy_url="http://proxy:8080",
                proxy_password=too_long,
            )
        )
    with pytest.raises(ValueError, match="watch_folders must be a boolean"):
        store.save(AppSettings(watch_folders="yes"))
    with pytest.raises(ValueError, match="local_metadata_enabled must be a boolean"):
        store.save(AppSettings(local_metadata_enabled="yes"))
    with pytest.raises(ValueError, match="fulltext_search_enabled must be a boolean"):
        store.save(AppSettings(fulltext_search_enabled="yes"))


def test_save_rejects_invalid_reader_settings_and_view_state(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config.json", credential_store=MemoryCredentialStore())
    with pytest.raises(ValueError, match="Reader font size"):
        store.save(AppSettings(reader_font_size=5))
    with pytest.raises(ValueError, match="Reader line height"):
        store.save(AppSettings(reader_line_height=999))
    with pytest.raises(ValueError, match="Reader measure"):
        store.save(AppSettings(reader_measure=999))
    with pytest.raises(ValueError, match="view_state must be a LibraryFilterState"):
        store.save(AppSettings(view_state={}))


def test_save_clears_credentials_when_split_proxy_url_is_empty(tmp_path: Path, monkeypatch) -> None:
    store = SettingsStore(tmp_path / "config.json", credential_store=MemoryCredentialStore())
    monkeypatch.setattr(
        "media_library.settings.split_proxy_url_credentials",
        lambda value: ("", "", ""),
    )
    store.save(
        AppSettings(
            proxy_mode="custom",
            proxy_url="http://proxy:8080",
            proxy_username="alice",
            proxy_password="secret",
        )
    )
    raw = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert raw["proxy_url"] == ""
    assert raw["proxy_mode"] == "custom"
    assert store.load().proxy_username == ""
    assert store.load().proxy_password == ""
