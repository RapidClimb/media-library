from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from media_library import credentials
from media_library.credentials import CredentialError, MemoryCredentialStore
from media_library.diagnostics import build_diagnostic_bundle
from media_library.metadata import online_sources
from media_library.metadata.online_sources import SteamProvider
from media_library.paths import AppPaths
from media_library.settings import (
    PROXY_CREDENTIAL_NAME,
    AppSettings,
    SettingsStore,
    normalize_proxy_url,
)
from media_library.update_check import UpdateChecker

USERNAME = "alice"
PASSWORD = "hunter2-secret"


class _FailingProxyStore:
    def get(self, name: str) -> str | None:
        del name
        return None

    def set(self, name: str, value: str) -> None:
        del name, value
        raise CredentialError(5, "CredWriteW failed")

    def delete(self, name: str) -> None:
        del name
        raise CredentialError(5, "CredDeleteW failed")


def test_proxy_credentials_are_saved_outside_config_and_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    store = SettingsStore(path, credential_store=memory)

    store.save(
        AppSettings(
            proxy_mode="custom",
            proxy_url=f"http://{USERNAME}:{PASSWORD}@proxy.local:8080",
        )
    )

    raw_text = path.read_text(encoding="utf-8")
    assert PASSWORD not in raw_text
    assert USERNAME not in raw_text
    raw = json.loads(raw_text)
    assert raw["proxy_url"] == "http://proxy.local:8080"
    stored = memory.get(PROXY_CREDENTIAL_NAME)
    assert stored is not None
    assert PASSWORD in stored
    assert USERNAME in stored

    loaded = store.load()
    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.proxy_username == USERNAME
    assert loaded.proxy_password == PASSWORD
    assert loaded.runtime_proxy_url() == f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"


def test_explicit_proxy_credentials_are_percent_encoded_for_requests(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    store = SettingsStore(path, credential_store=memory)
    username = "alice@corp"
    password = "p@ss:w/rd"

    store.save(
        AppSettings(
            proxy_mode="custom",
            proxy_url="http://proxy.local:8080",
            proxy_username=username,
            proxy_password=password,
        )
    )

    raw_text = path.read_text(encoding="utf-8")
    for secret in (username, password, "proxy.local:8080@"):
        assert secret not in raw_text
    loaded = store.load()
    assert loaded.proxy_username == username
    assert loaded.proxy_password == password
    assert loaded.runtime_proxy_url() == "http://alice%40corp:p%40ss%3Aw%2Frd@proxy.local:8080"


def test_legacy_inline_proxy_url_is_migrated_on_load(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 5,
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": f"http://{USERNAME}:{PASSWORD}@proxy.local:8080",
            }
        ),
        encoding="utf-8",
    )
    memory = MemoryCredentialStore()
    store = SettingsStore(path, credential_store=memory)

    loaded = store.load()

    assert loaded.language == "en"
    assert loaded.proxy_mode == "custom"
    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.proxy_username == USERNAME
    assert loaded.proxy_password == PASSWORD
    assert loaded.runtime_proxy_url() == f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"
    raw_text = path.read_text(encoding="utf-8")
    assert PASSWORD not in raw_text
    assert USERNAME not in raw_text
    raw = json.loads(raw_text)
    assert raw["proxy_url"] == "http://proxy.local:8080"
    assert memory.get(PROXY_CREDENTIAL_NAME) is not None
    assert store.load().runtime_proxy_url() == loaded.runtime_proxy_url()


def test_legacy_migration_failure_strips_disk_userinfo_keeps_session_proxy(
    tmp_path: Path, caplog
) -> None:
    path = tmp_path / "config.json"
    original = json.dumps(
        {
            "language": "en",
            "proxy_mode": "custom",
            "proxy_url": f"http://{USERNAME}:{PASSWORD}@proxy.local:8080",
        }
    )
    path.write_text(original, encoding="utf-8")
    store = SettingsStore(path, credential_store=_FailingProxyStore())

    loaded = store.load()

    disk_text = path.read_text(encoding="utf-8")
    assert disk_text != original
    assert PASSWORD not in disk_text and USERNAME not in disk_text
    assert json.loads(disk_text)["proxy_url"] == "http://proxy.local:8080"
    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.proxy_username == USERNAME
    assert loaded.proxy_password == PASSWORD
    assert loaded.runtime_proxy_url() == f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"
    assert PASSWORD not in caplog.text
    assert USERNAME not in caplog.text

    reloaded = SettingsStore(path, credential_store=_FailingProxyStore()).load()
    assert reloaded.proxy_password == "" and reloaded.proxy_username == ""
    assert reloaded.proxy_url == "http://proxy.local:8080"


def test_invalid_or_unreadable_stored_proxy_credentials_are_ignored(tmp_path: Path, caplog) -> None:
    path = tmp_path / "config.json"
    memory = MemoryCredentialStore()
    memory.set(PROXY_CREDENTIAL_NAME, "{not-json")
    store = SettingsStore(path, credential_store=memory)
    store.save(AppSettings(proxy_mode="custom", proxy_url="http://proxy.local:8080"))
    memory.set(PROXY_CREDENTIAL_NAME, "{not-json")

    loaded = store.load()

    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.proxy_username == ""
    assert loaded.proxy_password == ""
    assert loaded.runtime_proxy_url() == "http://proxy.local:8080"
    assert "hunter2" not in caplog.text

    failing = SettingsStore(path, credential_store=_FailingProxyStore())
    loaded = failing.load()
    assert loaded.proxy_url == "http://proxy.local:8080"
    assert loaded.runtime_proxy_url() == "http://proxy.local:8080"


def test_provider_and_update_check_use_runtime_proxy_credentials(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_METADATA_PROXY", raising=False)
    store = SettingsStore(tmp_path / "config.json", credential_store=MemoryCredentialStore())
    store.save(
        AppSettings(
            proxy_mode="custom",
            proxy_url="http://proxy.local:8080",
            proxy_username=USERNAME,
            proxy_password=PASSWORD,
        )
    )
    expected = f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"
    captured: dict[str, object] = {}

    def fake_open(**kwargs):
        captured.update(kwargs)
        return 200, b"{}"

    monkeypatch.setattr(online_sources, "open_public_https_url", fake_open)
    provider = SteamProvider(settings_supplier=store.load, min_interval=0)
    assert provider._default_http_request("GET", "https://api.steampowered.com/", {}, None) == (
        200,
        b"{}",
    )
    assert captured["proxy_map"] == {"http": expected, "https": expected}

    checker = UpdateChecker(settings_supplier=store.load)
    assert checker._proxy_map() == {"http": expected, "https": expected}


def test_backup_diagnostics_and_logs_do_not_contain_proxy_secret(
    tmp_path: Path, monkeypatch
) -> None:
    memory = MemoryCredentialStore()
    monkeypatch.setattr(credentials, "default_credential_store", lambda: memory)
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    paths.settings_path.write_text(
        json.dumps(
            {
                "language": "en",
                "proxy_mode": "custom",
                "proxy_url": f"http://{USERNAME}:{PASSWORD}@proxy.local:8080",
            }
        ),
        encoding="utf-8",
    )
    from media_library.app import bootstrap

    context = bootstrap(home, console_log=False)
    assert context.settings.proxy_url == "http://proxy.local:8080"
    assert context.settings.runtime_proxy_url() == (
        f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"
    )
    log_path = context.paths.logs_dir / "application.log"
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\nproxy auth failed for {PASSWORD} at http://{USERNAME}:{PASSWORD}@x\n")

    bundle = build_diagnostic_bundle(context)
    combined = b"\n".join(entry.data for entry in bundle.files).decode("utf-8")
    assert PASSWORD not in combined
    assert USERNAME not in combined

    package = context.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            assert PASSWORD.encode() not in data, name
            assert USERNAME.encode() not in data, name
        config_name = next(name for name in archive.namelist() if name.endswith("config.json"))
        config = json.loads(archive.read(config_name).decode("utf-8"))
        assert config["proxy_url"] == "http://proxy.local:8080"


def test_no_proxy_and_custom_without_credentials_are_unchanged(tmp_path: Path) -> None:
    memory = MemoryCredentialStore()
    store = SettingsStore(tmp_path / "config.json", credential_store=memory)

    store.save(AppSettings(proxy_mode="none"))
    loaded = store.load()
    assert loaded.proxy_mode == "none"
    assert loaded.proxy_url == ""
    assert loaded.proxy_username == ""
    assert loaded.proxy_password == ""
    assert loaded.runtime_proxy_url() == ""
    assert memory.get(PROXY_CREDENTIAL_NAME) is None

    store.save(AppSettings(proxy_mode="custom", proxy_url="127.0.0.1:7890"))
    loaded = store.load()
    assert loaded.proxy_mode == "custom"
    assert loaded.proxy_url == "http://127.0.0.1:7890"
    assert loaded.runtime_proxy_url() == "http://127.0.0.1:7890"
    assert memory.get(PROXY_CREDENTIAL_NAME) is None

    store.save(AppSettings(proxy_mode="system"))
    assert store.load().proxy_mode == "system"
    assert store.load().runtime_proxy_url() == ""


def test_full_backup_strips_legacy_inline_proxy_credentials_from_config(
    tmp_path: Path, monkeypatch
) -> None:
    memory = MemoryCredentialStore()
    monkeypatch.setattr(credentials, "default_credential_store", lambda: memory)
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    legacy = {
        "language": "en",
        "proxy_mode": "custom",
        "proxy_url": f"http://{USERNAME}:{PASSWORD}@proxy.local:8080",
    }
    paths.settings_path.write_text(json.dumps(legacy), encoding="utf-8")
    from media_library.app import bootstrap

    context = bootstrap(home, console_log=False)
    # Simulate a failed migration / manually restored legacy file before backup.
    paths.settings_path.write_text(json.dumps(legacy), encoding="utf-8")

    package = context.backup_service.backup_full()
    with zipfile.ZipFile(package) as archive:
        config_name = next(name for name in archive.namelist() if name.endswith("config.json"))
        raw = archive.read(config_name)
        assert PASSWORD.encode() not in raw
        assert USERNAME.encode() not in raw
        config = json.loads(raw.decode("utf-8"))
        assert config["proxy_url"] == "http://proxy.local:8080"
        assert config["proxy_mode"] == "custom"


def test_normalize_proxy_url_accepts_legacy_userinfo_input() -> None:
    assert (
        normalize_proxy_url(f"http://{USERNAME}:{PASSWORD}@proxy.local:8080")
        == f"http://{USERNAME}:{PASSWORD}@proxy.local:8080"
    )
    with pytest.raises(ValueError):
        normalize_proxy_url("ftp://proxy.local:21")
