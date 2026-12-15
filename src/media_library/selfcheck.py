"""Headless runtime self-check for packaged builds and future diagnostics."""

from __future__ import annotations

import json
import platform
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

from . import __version__


def run_self_check() -> int:
    """Validate paths, translations, schema, and the bundled libmpv runtime.

    Writes ``data/self-check.json`` under the detected home. Usage:
    ``MediaLibrary.exe --self-check`` (optionally with MEDIA_LIBRARY_HOME set).
    """
    report: dict[str, object] = {
        "report_version": 2,
        "app_version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "python_version": platform.python_version(),
        "platform": sys.platform,
        "ok": False,
        "checks": {},
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    paths = None
    checks: dict[str, object] = {}
    try:
        from .app import bootstrap
        from .i18n import Translator, load_catalogs
        from .paths import AppPaths
        from .playback import runtime
        from .settings import SETTINGS_SCHEMA_VERSION
        from .tasks import PendingTaskStore

        paths = AppPaths.discover()
        paths.ensure_writable()
        context = bootstrap(paths.home, console_log=False)
        checks["schema"] = context.schema_version
        checks["schema_at_least_9"] = context.schema_version >= 9
        checks["schema_at_least_10"] = context.schema_version >= 10
        checks["schema_at_least_11"] = context.schema_version >= 11
        checks["settings_schema"] = SETTINGS_SCHEMA_VERSION
        settings = context.settings
        checks["settings_language"] = settings.language
        checks["settings_theme"] = settings.theme
        checks["watch_folders"] = settings.watch_folders
        checks["data_writable"] = True
        checks["thumbs_dir_ready"] = paths.thumbs_dir.is_dir()
        catalogs = load_catalogs()
        key_sets = [set(catalog) for catalog in catalogs.values()]
        checks["translations_complete"] = (
            bool(key_sets) and all(keys == key_sets[0] for keys in key_sets)
        ) and all(all(value.strip() for value in catalog.values()) for catalog in catalogs.values())
        checks["translation_key_count"] = len(key_sets[0]) if key_sets else 0
        checks["translation_keys"] = {
            language: bool(Translator(language).tr("app.name")) for language in ("zh_CN", "en")
        }
        checks["default_roots"] = len(context.library.list_roots())
        connection = context.database.connect()
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            checks["database_integrity"] = str(integrity[0]) if integrity else "unknown"
            checks["database_integrity_ok"] = checks["database_integrity"] == "ok"
            checks["library_items"] = int(
                connection.execute("SELECT COUNT(*) FROM library_items").fetchone()[0]
            )
            checks["metadata_cache_entries"] = int(
                connection.execute("SELECT COUNT(*) FROM metadata_cache").fetchone()[0]
            )
        finally:
            connection.close()
        try:
            checks["pending_metadata_failures"] = len(
                PendingTaskStore(paths.data_dir / "pending_tasks.json").load()
            )
            checks["pending_tasks_readable"] = True
        except Exception:
            checks["pending_metadata_failures"] = None
            checks["pending_tasks_readable"] = False
        libmpv_dir = runtime.find_libmpv_dir()
        checks["libmpv_found"] = libmpv_dir is not None
        checks["libmpv_dir"] = str(libmpv_dir) if libmpv_dir is not None else None
        if libmpv_dir is not None:
            mpv_module = runtime.load_mpv_module()
            checks["mpv_version"] = str(getattr(mpv_module, "__version__", ""))
            checks["libmpv_loaded"] = True
        else:
            checks["libmpv_loaded"] = False
        checks["tags"] = len(context.tags.list_tags())
        checks["bookmarks"] = len(context.bookmarks.list_bookmarks())
        report["checks"] = checks
        report["home"] = str(paths.home)
        required = (
            "schema_at_least_11",
            "database_integrity_ok",
            "translations_complete",
            "libmpv_found",
            "libmpv_loaded",
            "data_writable",
            "thumbs_dir_ready",
        )
        report["ok"] = all(checks.get(key) is True for key in required) and all(
            checks["translation_keys"].values()  # type: ignore[union-attr]
        )
    except Exception as exc:  # A self-check must always leave a readable report.
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        checks["exception"] = report["error"]
        report["checks"] = checks
    report_path: Path | None = None
    if paths is not None:
        report_path = paths.data_dir / "self-check.json"
        try:
            report_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            report["report_write_error"] = str(exc)
            report["ok"] = False
    report["report_path"] = str(report_path) if report_path is not None else None
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1
