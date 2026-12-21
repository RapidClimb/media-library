from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace

from media_library import __version__
from media_library.credentials import MemoryCredentialStore
from media_library.database import Database
from media_library.diagnostics import (
    build_diagnostic_bundle,
    redact_text,
    write_diagnostic_bundle,
)
from media_library.paths import AppPaths
from media_library.settings import (
    SETTINGS_SCHEMA_VERSION,
    AppSettings,
    SettingsStore,
)

SECRET_KEY = "tmdb-super-secret-key-1234567890"
ENV_SECRET = "env-secret-token-abcdefghijklmnop"
JWT_SECRET = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlLXNlY3JldA"


def _context(tmp_path: Path, monkeypatch=None):
    home = tmp_path / "home"
    paths = AppPaths.for_home(home)
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    database = Database(paths.database_path)
    schema_version = database.initialize()
    memory = MemoryCredentialStore()
    store = SettingsStore(paths.settings_path, credential_store=memory)
    settings = AppSettings(
        language="en",
        theme="dark",
        proxy_mode="custom",
        proxy_url="http://alice:hunter2@proxy.local:8080",
        tmdb_api_key=SECRET_KEY,
        watch_folders=True,
    )
    if monkeypatch is not None:
        monkeypatch.setenv("MEDIA_LIBRARY_TMDB_API_KEY", ENV_SECRET)
    return SimpleNamespace(
        paths=paths,
        database=database,
        schema_version=schema_version,
        settings=settings,
        settings_store=store,
    )


def test_redact_text_masks_paths_url_credentials_and_secrets() -> None:
    text = (
        "home=C:\\Users\\alice\\media\\Secret Show\\ep1.mkv "
        "other=/home/alice/private/file.mkv "
        "share=\\\\nas\\share\\Secret Movie.mkv "
        f"key={SECRET_KEY} Bearer {JWT_SECRET} "
        "http://alice:hunter2@proxy.local:8080 api_key=ABC123&x=1"
    )
    redacted = redact_text(
        text,
        home="C:\\Users\\alice",
        secrets=(SECRET_KEY, JWT_SECRET),
    )
    for leaked in (
        "alice",
        "Secret Show",
        "ep1.mkv",
        "private/file.mkv",
        "Secret Movie",
        SECRET_KEY,
        JWT_SECRET,
        "hunter2",
        "ABC123",
        "/home/alice",
        "\\\\nas\\share",
    ):
        assert leaked not in redacted, leaked
    assert "<path>" in redacted

    no_paths = redact_text(
        f"Bearer {JWT_SECRET} http://alice:hunter2@proxy.local:8080 "
        f"api_key=ABC123&x=1 key={SECRET_KEY}",
        secrets=(SECRET_KEY, JWT_SECRET),
    )
    for leaked in (JWT_SECRET, "alice", "hunter2", "ABC123", SECRET_KEY):
        assert leaked not in no_paths, leaked
    assert "Bearer <redacted>" in no_paths
    assert "<redacted>@proxy.local" in no_paths


def test_bundle_contains_only_whitelisted_files_without_paths_or_secrets(
    tmp_path: Path, monkeypatch
) -> None:
    context = _context(tmp_path, monkeypatch)
    home = context.paths.home
    log = context.paths.logs_dir / "application.log"
    log.write_text(
        "\n".join(
            [
                f"2026-12-17 10:00:00,000 | INFO | media_library | started | home={home}",
                "2026-12-17 10:00:01,000 | WARNING | media | Could not stat "
                f"{home}\\私人媒体\\秘密标题 2024.mp4",
                "2026-12-17 10:00:02,000 | ERROR | tmdb | failed url https://api.themoviedb.org/3/search?api_key=QUERY-SECRET-9876",
                f"2026-12-17 10:00:03,000 | ERROR | tmdb | Authorization: Bearer {JWT_SECRET}",
                "2026-12-17 10:00:04,000 | ERROR | db | proxy http://alice:hunter2@proxy.local:8080",
                f"2026-12-17 10:00:05,000 | ERROR | custom | leaked {SECRET_KEY} and {ENV_SECRET}",
                "2026-12-17 10:00:06,000 | ERROR | stack | /home/alice/private/library.db",
                f'{{"tmdb_api_key": "{SECRET_KEY}"}}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    bundle = build_diagnostic_bundle(context)

    assert bundle.version == __version__
    assert [entry.name for entry in bundle.files] == [
        "diagnostics.json",
        "summary.txt",
        "logs/application.log",
    ]
    combined = b"\n".join(entry.data for entry in bundle.files).decode("utf-8")
    for leaked in (
        str(home),
        "私人媒体",
        "秘密标题",
        "2024.mp4",
        "QUERY-SECRET-9876",
        JWT_SECRET,
        "alice",
        "hunter2",
        SECRET_KEY,
        ENV_SECRET,
        "/home/alice",
        "library.db",
    ):
        assert leaked not in combined, leaked
    assert "<path>" in combined
    assert "<redacted>" in combined
    assert "<path>" in combined

    payload = json.loads(bundle.files[0].data.decode("utf-8"))
    assert payload["format"] == "media-library-diagnostics"
    assert payload["app_version"] == __version__
    assert payload["schemas"] == {
        "database": context.schema_version,
        "settings": SETTINGS_SCHEMA_VERSION,
    }
    assert "home" not in payload
    settings = payload["settings"]
    assert settings["tmdb_credential_configured"] is True
    assert settings["custom_proxy_configured"] is True
    assert "proxy_url" not in settings
    assert "tmdb_api_key" not in settings
    assert "language" in payload["environment"] or "app_version" in payload["environment"]
    database = payload["database"]
    assert database["available"] is True
    assert database["integrity_ok"] is True
    assert database["library_items"] == 0
    assert database["library_item_fingerprints"] == 0
    assert database["game_sessions"] == 0
    assert database["move_history"] == 0
    assert database["mixed_collections"] == 0
    assert database["root_scan_rules"] == 0
    assert database["maintenance_history"] == 0
    assert payload["log"]["redacted"] is True
    assert payload["log"]["lines"] == 8


def test_bundle_handles_missing_log_and_broken_database(tmp_path: Path) -> None:
    context = _context(tmp_path)

    def broken_connect():
        raise sqlite3.DatabaseError("database disk image is malformed")

    context.database.connect = broken_connect  # type: ignore[method-assign]
    bundle = build_diagnostic_bundle(context)

    payload = json.loads(bundle.files[0].data.decode("utf-8"))
    assert payload["database"]["available"] is False
    assert payload["database"]["integrity_ok"] is False
    log_entry = bundle.files[2]
    assert "not available" in log_entry.data.decode("utf-8")
    assert payload["log"]["lines"] == 0


def test_bundle_respects_log_tail_line_limit(tmp_path: Path) -> None:
    context = _context(tmp_path)
    log = context.paths.logs_dir / "application.log"
    log.write_text("\n".join(f"line-{index}" for index in range(20)) + "\n", encoding="utf-8")

    bundle = build_diagnostic_bundle(context, max_log_lines=3)

    log_text = bundle.files[2].data.decode("utf-8")
    assert log_text.splitlines() == ["line-17", "line-18", "line-19"]
    payload = json.loads(bundle.files[0].data.decode("utf-8"))
    assert payload["log"]["lines"] == 3


def test_write_bundle_creates_unique_zip_files(tmp_path: Path) -> None:
    context = _context(tmp_path)
    bundle = build_diagnostic_bundle(context)
    exports = tmp_path / "exports"

    first = write_diagnostic_bundle(bundle, exports)
    second = write_diagnostic_bundle(bundle, exports)

    assert first != second
    assert first.name.startswith(f"MediaLibrary-diagnostics-{__version__}-")
    assert first.suffix == ".zip"
    with zipfile.ZipFile(first) as archive:
        assert archive.namelist() == [entry.name for entry in bundle.files]
        for entry in bundle.files:
            assert archive.read(entry.name) == entry.data
    assert not list(exports.glob("*.tmp"))
