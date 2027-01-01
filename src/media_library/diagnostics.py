"""Redacted, user-exportable diagnostic bundles.

Only whitelisted metadata and a sanitised tail of the application log leave
the machine. Bundles never include the library database, media files, titles,
file names, absolute paths, or credentials.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import sqlite3
import sys
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from . import __version__
from .credentials import CredentialError
from .settings import (
    PROXY_CREDENTIAL_NAME,
    SETTINGS_SCHEMA_VERSION,
    TMDB_CREDENTIAL_NAME,
    decode_proxy_credentials,
)
from .user_data import (
    Sensitivity,
    UserDataKind,
    UserDataSpec,
    resolve_user_data_specs,
)

if TYPE_CHECKING:
    from .app import AppContext

logger = logging.getLogger(__name__)

BUNDLE_FORMAT = "media-library-diagnostics"
BUNDLE_FORMAT_VERSION = 1
DEFAULT_LOG_TAIL_LINES = 400
DEFAULT_LOG_TAIL_BYTES = 128 * 1024

_COUNTED_TABLES = (
    "library_roots",
    "library_items",
    "library_item_fingerprints",
    "item_metadata_links",
    "item_metadata_fields",
    "item_manual_covers",
    "item_local_covers",
    "metadata_derivation_rules",
    "tags",
    "tag_aliases",
    "item_tags",
    "bookmarks",
    "bookmark_tags",
    "saved_filters",
    "game_targets",
    "game_actions",
    "game_sessions",
    "playback_positions",
    "playback_completion",
    "playback_sessions",
    "collections",
    "collection_items",
    "reading_positions",
    "mixed_collections",
    "mixed_nodes",
    "mixed_ignored_paths",
    "move_history",
    "maintenance_history",
    "root_scan_rules",
)

_WINDOWS_PATH = re.compile(r"(?i)(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\r\n]*")
_UNC_PATH = re.compile(r"(?<![\\])\\\\[^\r\n]+")
_POSIX_PATH = re.compile(
    r"(?<![A-Za-z0-9_.-])/(?:home|Users|tmp|var|etc|opt|mnt|media|private|root|srv|run)/[^\r\n]+"
)
_URL_USERINFO = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]+=*")
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_KEY_VALUE = re.compile(
    r"(?i)\b(api_key|access_token|token|password|passwd|secret|authorization)"
    r"(\s*[=:]\s*)(?!<redacted>)[^\s&\"',;]+"
)
_JSON_SECRET = re.compile(
    r'"(?:tmdb_api_key|api_key|access_token|token|password|secret)"\s*:\s*"[^"]*"'
)


def redact_text(text: str, *, home: str | None = None, secrets: tuple[str, ...] = ()) -> str:
    """Mask secrets and absolute filesystem paths in free-form log text."""
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, "<redacted>")
    text = _URL_USERINFO.sub(r"\1<redacted>@", text)
    text = _BEARER.sub("Bearer <redacted>", text)
    text = _JWT.sub("<redacted>", text)
    text = _JSON_SECRET.sub('"<redacted>"', text)
    text = _KEY_VALUE.sub(r"\1\2<redacted>", text)
    text = _WINDOWS_PATH.sub("<path>", text)
    text = _UNC_PATH.sub("<path>", text)
    text = _POSIX_PATH.sub("<path>", text)
    if home:
        # Only reached when the home path did not look like an absolute path;
        # replacing afterwards keeps ``<home>\<relative file>`` from leaking.
        text = text.replace(home, "<home>")
        text = text.replace(home.replace("\\", "/"), "<home>")
    return text


def _credential_secrets(context: AppContext) -> tuple[str, ...]:
    values = [getattr(context.settings, "tmdb_api_key", "") or ""]
    values.extend(
        os.environ.get(name, "")
        for name in (
            "MEDIA_LIBRARY_TMDB_API_KEY",
            "MEDIA_LIBRARY_TMDB_ACCESS_TOKEN",
        )
    )
    try:
        stored = context.settings_store.credential_store.get(TMDB_CREDENTIAL_NAME)
    except CredentialError, OSError, AttributeError, ValueError:
        stored = None
    if isinstance(stored, str):
        values.append(stored)
    values.append(getattr(context.settings, "proxy_username", "") or "")
    values.append(getattr(context.settings, "proxy_password", "") or "")
    try:
        stored_proxy = context.settings_store.credential_store.get(PROXY_CREDENTIAL_NAME)
    except CredentialError, OSError, AttributeError, ValueError:
        stored_proxy = None
    if isinstance(stored_proxy, str):
        decoded = decode_proxy_credentials(stored_proxy)
        if decoded is not None:
            values.extend(decoded)
    try:
        parsed_proxy = urlsplit(getattr(context.settings, "proxy_url", "") or "")
        proxy_username = parsed_proxy.username or ""
        proxy_password = parsed_proxy.password or ""
    except ValueError:
        proxy_username = proxy_password = ""
    if proxy_username:
        values.append(proxy_username)
    if proxy_password:
        values.append(proxy_password)
    # Longest first so a shorter secret cannot partially mask a longer one.
    return tuple(sorted({value for value in values if value}, key=len, reverse=True))


def _log_tail(path: Path, max_lines: int, max_bytes: int) -> str | None:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read()
    except OSError:
        return None
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if size > max_bytes and lines:
        # The first line may start in the middle of a record.
        lines = lines[1:]
    return "\n".join(lines[-max_lines:])


def _database_section(context: AppContext) -> dict[str, object]:
    section: dict[str, object] = {"sqlite_version": sqlite3.sqlite_version}
    connection = None
    try:
        connection = context.database.connect()
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        section["integrity_ok"] = bool(integrity and str(integrity[0]) == "ok")
        for table in _COUNTED_TABLES:
            try:
                row = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
                section[table] = int(row[0]) if row is not None else None
            except sqlite3.Error:
                section[table] = None
    except sqlite3.Error, OSError:
        section["available"] = False
        section["integrity_ok"] = False
    else:
        section["available"] = True
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass
    return section


def _environment_section() -> dict[str, object]:
    return {
        "app_version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "python_version": platform.python_version(),
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "architecture": platform.machine(),
    }


def _settings_section(context: AppContext) -> dict[str, object]:
    settings = context.settings
    return {
        "language": settings.language,
        "theme": settings.theme,
        "proxy_mode": settings.proxy_mode,
        "custom_proxy_configured": bool(settings.proxy_url),
        "proxy_credential_configured": bool(
            getattr(settings, "proxy_username", "") or getattr(settings, "proxy_password", "")
        ),
        "metadata_cache_ttl_days": settings.metadata_cache_ttl_days,
        "watch_folders": settings.watch_folders,
        "online_metadata_sources": list(settings.online_metadata_sources),
        "tmdb_credential_configured": bool(settings.tmdb_api_key),
        "tmdb_credential_storage": "windows-credential-manager",
    }


def _user_data_section(
    context: AppContext, specs: tuple[UserDataSpec, ...]
) -> list[dict[str, object]]:
    """Summarise manifest-declared assets without paths, names or contents.

    Only ``normal`` directory assets expose a file count; ``redacted`` and
    ``secret`` assets only report presence and policy metadata.
    """
    entries: list[dict[str, object]] = []
    for spec in specs:
        path = spec.path_for(context.paths)
        entry: dict[str, object] = {
            "id": spec.id,
            "kind": spec.kind.value,
            "user_asset": spec.is_user_asset,
            "backup": spec.backup_inclusion.value,
            "min_backup_version": spec.min_backup_version,
            "restore_policy": spec.restore_policy.value,
            "sensitivity": spec.sensitivity.value,
            "cleanup_owner": spec.cleanup_owner,
            "present": path.exists(),
        }
        if (
            spec.kind is UserDataKind.DIRECTORY
            and spec.sensitivity is Sensitivity.NORMAL
            and path.is_dir()
        ):
            try:
                entry["files"] = sum(
                    1 for item in path.iterdir() if item.is_file() and not item.name.startswith(".")
                )
            except OSError:
                entry["files"] = None
        entries.append(entry)
    return entries


def _summary_text(payload: dict[str, object]) -> str:
    lines = [f"Media Library {payload['app_version']} diagnostics"]
    lines.append(f"Generated: {payload['generated_at']}")
    environment = payload["environment"]
    if isinstance(environment, dict):
        for key, value in environment.items():
            lines.append(f"{key}: {value}")
    schemas = payload["schemas"]
    if isinstance(schemas, dict):
        for key, value in schemas.items():
            lines.append(f"schema.{key}: {value}")
    database = payload["database"]
    if isinstance(database, dict):
        for key, value in database.items():
            lines.append(f"database.{key}: {value}")
    settings = payload["settings"]
    if isinstance(settings, dict):
        for key, value in settings.items():
            lines.append(f"settings.{key}: {value}")
    user_data = payload.get("user_data")
    if isinstance(user_data, list):
        for entry in user_data:
            if isinstance(entry, dict):
                lines.append(
                    f"user_data.{entry['id']}: present={entry['present']} "
                    f"sensitivity={entry['sensitivity']}"
                )
    return "\n".join(lines) + "\n"


@dataclass(frozen=True, slots=True)
class DiagnosticFile:
    """One file inside the zip bundle.

    ``description_key`` is an i18n key used by the preview dialog.
    """

    name: str
    description_key: str
    data: bytes


@dataclass(frozen=True, slots=True)
class DiagnosticBundle:
    version: str
    generated_at: str
    files: tuple[DiagnosticFile, ...]

    @property
    def total_bytes(self) -> int:
        return sum(len(entry.data) for entry in self.files)


def build_diagnostic_bundle(
    context: AppContext,
    *,
    now: datetime | None = None,
    max_log_lines: int = DEFAULT_LOG_TAIL_LINES,
    max_log_bytes: int = DEFAULT_LOG_TAIL_BYTES,
    specs: Iterable[UserDataSpec] | None = None,
) -> DiagnosticBundle:
    """Collect whitelisted diagnostics and a sanitised log tail."""
    resolved_specs = resolve_user_data_specs(specs)
    generated = now or datetime.now(UTC)
    generated_at = generated.astimezone(UTC).isoformat(timespec="seconds")
    payload: dict[str, object] = {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_FORMAT_VERSION,
        "generated_at": generated_at,
        "app_version": __version__,
        "environment": _environment_section(),
        "schemas": {
            "database": context.schema_version,
            "settings": SETTINGS_SCHEMA_VERSION,
        },
        "database": _database_section(context),
        "settings": _settings_section(context),
        "user_data": _user_data_section(context, resolved_specs),
    }
    log_path = context.paths.logs_dir / "application.log"
    tail = _log_tail(log_path, max_log_lines, max_log_bytes)
    if tail is None:
        log_text = "(application.log is not available)\n"
        log_lines = 0
    else:
        try:
            home = str(context.paths.home)
        except Exception:  # pragma: no cover - defensive against custom paths
            home = None
        log_text = redact_text(tail, home=home, secrets=_credential_secrets(context))
        if not log_text.endswith("\n"):
            log_text += "\n"
        log_lines = len(log_text.splitlines())
    payload["log"] = {
        "file": "logs/application.log",
        "lines": log_lines,
        "tail_limit_lines": max_log_lines,
        "redacted": True,
    }
    diagnostics_json = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    files = (
        DiagnosticFile(
            "diagnostics.json",
            "settings.storage.diagnostics.file.diagnostics",
            diagnostics_json.encode("utf-8"),
        ),
        DiagnosticFile(
            "summary.txt",
            "settings.storage.diagnostics.file.summary",
            _summary_text(payload).encode("utf-8"),
        ),
        DiagnosticFile(
            "logs/application.log",
            "settings.storage.diagnostics.file.log",
            log_text.encode("utf-8"),
        ),
    )
    return DiagnosticBundle(version=__version__, generated_at=generated_at, files=files)


def write_diagnostic_bundle(bundle: DiagnosticBundle, directory: Path) -> Path:
    """Write ``bundle`` to a timestamped zip inside ``directory``."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = f"MediaLibrary-diagnostics-{bundle.version}-{stamp}"
    destination = directory / f"{stem}.zip"
    counter = 1
    while destination.exists():
        destination = directory / f"{stem}-{counter}.zip"
        counter += 1
    temporary = directory / f".{destination.name}.{os.getpid()}.tmp"
    temporary.unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for entry in bundle.files:
                archive.writestr(entry.name, entry.data)
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    logger.info("Diagnostic bundle written (%s files)", len(bundle.files))
    return destination
