"""Headless runtime self-check for packaged builds and future diagnostics."""

from __future__ import annotations

import json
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
        "app_version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "ok": False,
        "checks": {},
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    paths = None
    checks: dict[str, object] = {}
    try:
        from .app import bootstrap
        from .i18n import Translator
        from .paths import AppPaths
        from .playback import runtime

        paths = AppPaths.discover()
        paths.ensure_writable()
        context = bootstrap(paths.home, console_log=False)
        checks["schema"] = context.schema_version
        checks["schema_at_least_9"] = context.schema_version >= 9
        checks["schema_at_least_10"] = context.schema_version >= 10
        checks["schema_at_least_11"] = context.schema_version >= 11
        checks["translation_keys"] = {
            language: bool(Translator(language).tr("app.name")) for language in ("zh_CN", "en")
        }
        checks["default_roots"] = len(context.library.list_roots())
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
            "libmpv_found",
            "libmpv_loaded",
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
