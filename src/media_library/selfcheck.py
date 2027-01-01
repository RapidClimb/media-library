"""Headless runtime self-check for packaged builds and future diagnostics."""

from __future__ import annotations

import json
import platform
import sys
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from . import __version__
from .image_decode import open_image_bounded
from .image_plugins import register_image_plugins


def _image_format_round_trip(image_format: str) -> bool:
    """Encode and decode a tiny image to prove the bundled codec really works."""
    try:
        from PIL import Image

        buffer = BytesIO()
        Image.new("RGB", (16, 16), (40, 120, 200)).save(buffer, format=image_format)
        buffer.seek(0)
        with open_image_bounded(buffer) as decoded:
            decoded.load()
            return decoded.size == (16, 16)
    except Exception:
        return False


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
    lock_acquired = False
    release_lock: Callable[[], None] | None = None
    checks: dict[str, object] = {}
    try:
        from .paths import AppPaths

        paths = AppPaths.discover()
        paths.ensure_writable()
        from .app import AppInstanceError, bootstrap, release_instance_lock

        release_lock = release_instance_lock
        from .i18n import SUPPORTED_LANGUAGES, Translator, load_catalogs
        from .playback import runtime
        from .settings import SETTINGS_SCHEMA_VERSION
        from .tasks import PendingTaskStore
        from .user_data import USER_DATA_SPECS, user_data_spec, validate_user_data_specs

        try:
            context = bootstrap(paths.home, console_log=False, single_instance=True)
        except AppInstanceError:
            # The GUI or another instance owns the lock; do not release it.
            raise
        except Exception:
            # bootstrap may have acquired the lock before failing later.
            release_instance_lock()
            raise
        lock_acquired = True
        plugin_status = register_image_plugins()
        checks["image_avif"] = bool(plugin_status.get("avif")) and _image_format_round_trip("AVIF")
        checks["image_heif"] = bool(plugin_status.get("heif")) and _image_format_round_trip("HEIF")
        checks["schema"] = context.schema_version
        checks["schema_at_least_9"] = context.schema_version >= 9
        checks["schema_at_least_10"] = context.schema_version >= 10
        checks["schema_at_least_11"] = context.schema_version >= 11
        checks["schema_at_least_12"] = context.schema_version >= 12
        checks["schema_at_least_13"] = context.schema_version >= 13
        checks["schema_at_least_14"] = context.schema_version >= 14
        checks["schema_at_least_15"] = context.schema_version >= 15
        checks["schema_at_least_16"] = context.schema_version >= 16
        checks["schema_at_least_17"] = context.schema_version >= 17
        checks["schema_at_least_18"] = context.schema_version >= 18
        checks["schema_at_least_19"] = context.schema_version >= 19
        checks["schema_at_least_26"] = context.schema_version >= 26
        checks["settings_schema"] = SETTINGS_SCHEMA_VERSION
        checks["settings_schema_at_least_13"] = SETTINGS_SCHEMA_VERSION >= 13
        settings = context.settings
        checks["settings_language"] = settings.language
        checks["settings_theme"] = settings.theme
        checks["watch_folders"] = settings.watch_folders
        checks["auto_build_fingerprints"] = settings.auto_build_fingerprints
        checks["data_writable"] = True
        checks["thumbs_dir_ready"] = user_data_spec("thumbs").path_for(paths).is_dir()
        try:
            validate_user_data_specs(USER_DATA_SPECS)
            checks["user_data_manifest_valid"] = True
        except ValueError:
            checks["user_data_manifest_valid"] = False
        catalogs = load_catalogs()
        key_sets = [set(catalog) for catalog in catalogs.values()]
        checks["translations_complete"] = (
            bool(key_sets) and all(keys == key_sets[0] for keys in key_sets)
        ) and all(all(value.strip() for value in catalog.values()) for catalog in catalogs.values())
        checks["translation_key_count"] = len(key_sets[0]) if key_sets else 0
        translation_keys = {
            language: bool(Translator(language).tr("app.name")) for language in SUPPORTED_LANGUAGES
        }
        checks["translation_keys"] = translation_keys
        checks["default_roots"] = len(context.library.list_roots())
        connection = context.database.connect()
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            checks["database_integrity"] = str(integrity[0]) if integrity else "unknown"
            checks["database_integrity_ok"] = checks["database_integrity"] == "ok"
            checks["library_items"] = int(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM library_items
                    JOIN library_roots AS active_root
                        ON active_root.id = library_items.root_id
                        AND active_root.removed_at IS NULL
                        AND library_items.is_ignored = 0
                    """
                ).fetchone()[0]
            )
            checks["metadata_cache_entries"] = int(
                connection.execute("SELECT COUNT(*) FROM metadata_cache").fetchone()[0]
            )
        finally:
            connection.close()
        pending_store = PendingTaskStore(paths.data_dir / "pending_tasks.json")
        checks["pending_metadata_failures"] = len(pending_store.load())
        checks["pending_tasks_readable"] = pending_store.last_error is None
        libmpv_dir = runtime.find_libmpv_dir()
        checks["libmpv_found"] = libmpv_dir is not None
        checks["libmpv_dir"] = str(libmpv_dir) if libmpv_dir is not None else None
        try:
            from PySide6 import __version__ as pyside_version
            from PySide6.QtPdf import QPdfDocument
            from PySide6.QtPdfWidgets import QPdfView
        except Exception:
            checks["pdf_available"] = False
            checks["qtpdf_version"] = ""
        else:
            checks["pdf_available"] = bool(QPdfDocument is not None and QPdfView is not None)
            checks["qtpdf_version"] = str(pyside_version)
        if libmpv_dir is not None:
            mpv_module = runtime.load_mpv_module()
            checks["mpv_version"] = str(getattr(mpv_module, "__version__", ""))
            checks["libmpv_loaded"] = True
        else:
            checks["libmpv_loaded"] = False
        checks["tags"] = len(context.tags.list_tags())
        checks["bookmarks"] = context.bookmarks.count_bookmarks()
        report["checks"] = checks
        report["home"] = str(paths.home)
        required = (
            "schema_at_least_18",
            "schema_at_least_26",
            "settings_schema_at_least_13",
            "database_integrity_ok",
            "translations_complete",
            "image_avif",
            "image_heif",
            "libmpv_found",
            "libmpv_loaded",
            "pdf_available",
            "data_writable",
            "thumbs_dir_ready",
            "user_data_manifest_valid",
            "pending_tasks_readable",
        )
        report["ok"] = all(checks.get(key) is True for key in required) and all(
            translation_keys.values()
        )
    except Exception as exc:  # A self-check must always leave a readable report.
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        checks["exception"] = report["error"]
        report["checks"] = checks
    try:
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
    finally:
        if lock_acquired and release_lock is not None:
            release_lock()
