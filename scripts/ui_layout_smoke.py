"""Real-platform layout smoke test at several Qt scale factors.

Offscreen pytest runs at DPR 1; Windows users hit 125 % and 150 %.  This
script launches one child process per scale factor (``QT_SCALE_FACTOR`` must be
set before ``QApplication`` exists) on the native ``windows`` platform, seeds
the shared layout-audit library, walks every audited dialog in zh_CN / en / ja
plus the main window, and exits non-zero when any wrapped label, button or
child widget is clipped.

Usage::

    .venv\\Scripts\\python.exe scripts/ui_layout_smoke.py
    .venv\\Scripts\\python.exe scripts/ui_layout_smoke.py --scales 1,1.25,1.5 --lang zh_CN
    .venv\\Scripts\\python.exe scripts/ui_layout_smoke.py --output .local/v1.17.0/ui_audit

With ``--output`` the parent stores screenshots under
``<output>/shots_windows_<scale>/`` and per-scale logs next to them.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))


def _settle(app, budget_ms: int = 30) -> None:
    deadline = time.monotonic() + budget_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def _run_child(args: argparse.Namespace) -> int:
    from PySide6.QtWidgets import QApplication
    from ui_layout_audit import (
        AUDIT_DIALOG_SIZES,
        AUDIT_WINDOW_SIZES,
        SETTINGS_SECTIONS,
        audit_layout,
        create_audit_env,
        create_audit_window,
        dialog_factories,
        format_findings,
        seed_audit_home,
    )

    from media_library.ui.theme import apply_app_style

    app = QApplication.instance() or QApplication([sys.argv[0]])
    languages = ("zh_CN", "en", "ja") if args.lang == "all" else (args.lang,)
    themes = [theme.strip() for theme in args.themes.split(",") if theme.strip()]
    shots_dir = Path(args.shots_dir) if args.shots_dir else None
    if shots_dir is not None:
        shots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ml-layout-", ignore_cleanup_errors=True) as tmp:
        home = Path(tmp) / "home"
        seed_audit_home(home)
        apply_app_style(app, "default", "zh_CN")
        env = create_audit_env(home)
        window = create_audit_window(app, env)
        factories = dialog_factories(env, window)
        failures: list[str] = []
        audited = 0
        try:

            def capture(widget, filename: str) -> None:
                if shots_dir is None:
                    return
                _settle(app, 20)
                widget.grab().save(str(shots_dir / filename), "PNG")

            for theme in themes:
                window.set_theme(theme)
                _settle(app, 60)
                theme_suffix = "" if theme == "default" else f"__{theme}"
                for language in languages:
                    window.set_language(language)
                    _settle(app, 40)
                    for dialog_name in args.dialogs:
                        dialog = factories[dialog_name]()
                        try:
                            dialog.show()
                            _settle(app, 40)
                            sections = SETTINGS_SECTIONS if dialog_name == "settings" else (None,)
                            for section in sections:
                                if section is not None:
                                    dialog._show_section(section)
                                    _settle(app)
                                for requested_width, requested_height in AUDIT_DIALOG_SIZES:
                                    width = max(requested_width, dialog.minimumWidth())
                                    height = max(requested_height, dialog.minimumHeight())
                                    dialog.resize(width, height)
                                    _settle(app)
                                    findings = audit_layout(dialog)
                                    audited += 1
                                    if findings:
                                        label = (
                                            f"[scale {args.scale}] [theme {theme}] {dialog_name}"
                                            f"/{section or '-'} [{language}]"
                                        )
                                        failures.append(
                                            format_findings(
                                                f"{label} at {width}x{height}",
                                                findings,
                                            )
                                        )
                            if language == "zh_CN":
                                dialog.resize(
                                    max(1000, dialog.minimumWidth()),
                                    max(820, dialog.minimumHeight()),
                                )
                                _settle(app)
                                capture(
                                    dialog,
                                    f"{dialog_name}__zh_CN__scale{args.scale}{theme_suffix}.png",
                                )
                        finally:
                            dialog.close()
                            _settle(app, 10)

                    window.set_language(language)
                    _settle(app, 40)
                    for width, height in AUDIT_WINDOW_SIZES:
                        window.resize(width, height)
                        _settle(app, 40)
                        if window._model.rowCount() > 0:
                            window._list_view.setCurrentIndex(window._model.index(0, 0))
                            _settle(app)
                        findings = audit_layout(window)
                        audited += 1
                        if findings:
                            failures.append(
                                format_findings(
                                    f"[scale {args.scale}] [theme {theme}] MainWindow [{language}] "
                                    f"at {width}x{height}",
                                    findings,
                                )
                            )
                    compact_button = getattr(window, "_view_compact_button", None)
                    if compact_button is not None and not compact_button.isHidden():
                        compact_button.click()
                        _settle(app, 40)
                        for width, height in AUDIT_WINDOW_SIZES:
                            window.resize(width, height)
                            _settle(app, 40)
                            if window._model.rowCount() > 0:
                                window._table_view.selectRow(0)
                                _settle(app)
                            findings = audit_layout(window)
                            audited += 1
                            if findings:
                                failures.append(
                                    format_findings(
                                        f"[scale {args.scale}] [theme {theme}] MainWindow compact "
                                        f"[{language}] at {width}x{height}",
                                        findings,
                                    )
                                )
                        if language == "zh_CN":
                            window.resize(1280, 800)
                            _settle(app, 40)
                            capture(
                                window,
                                f"main_compact__zh_CN__scale{args.scale}{theme_suffix}.png",
                            )
                        window._view_cards_button.click()
                        _settle(app, 40)
                    if language == "zh_CN":
                        window.resize(1280, 800)
                        _settle(app, 40)
                        capture(
                            window,
                            f"main__zh_CN__scale{args.scale}{theme_suffix}.png",
                        )
                if theme != themes[-1]:
                    window.set_theme("default")
                    _settle(app, 40)
        finally:
            window.close()
            _settle(app, 20)

    if shots_dir is not None:
        (shots_dir / f"layout_smoke_scale{args.scale}.log").write_text(
            "\n".join(failures), encoding="utf-8"
        )
    print(
        f"[scale {args.scale}] checked {audited} dialog/window layouts, "
        f"{len(failures)} finding group(s)"
    )
    for block in failures:
        print(block)
    return 1 if failures else 0


def _run_parent(args: argparse.Namespace) -> int:
    scales = [scale.strip() for scale in args.scales.split(",") if scale.strip()]
    platform_name = args.platform or ("windows" if sys.platform == "win32" else "offscreen")
    failed_scales: list[str] = []
    for scale in scales:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["QT_QPA_PLATFORM"] = platform_name
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
        env["QT_SCALE_FACTOR"] = scale
        env.setdefault("MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE", "1")
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--child",
            "--scale",
            scale,
            "--lang",
            args.lang,
        ]
        if args.themes:
            command.extend(["--themes", args.themes])
        if args.dialogs:
            command.append("--dialogs")
            command.extend(args.dialogs)
        if args.output:
            output = Path(args.output)
            if not output.is_absolute():
                output = ROOT / output
            shots_dir = output / f"shots_windows_{scale.replace('.', '_')}"
            command.extend(["--shots-dir", str(shots_dir)])
        print(f"== layout smoke at QT_SCALE_FACTOR={scale} ({platform_name}) ==")
        result = subprocess.run(command, env=env, cwd=str(ROOT))
        if result.returncode != 0:
            failed_scales.append(scale)
    if failed_scales:
        print(f"layout smoke FAILED at scale factor(s): {', '.join(failed_scales)}")
        return 1
    print(f"layout smoke passed at scale factor(s): {', '.join(scales)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scale", default="1", help=argparse.SUPPRESS)
    parser.add_argument("--shots-dir", default="", help=argparse.SUPPRESS)
    parser.add_argument(
        "--scales",
        default="1,1.25,1.5",
        help="comma separated QT_SCALE_FACTOR values (default: 1,1.25,1.5)",
    )
    parser.add_argument("--lang", default="all", choices=("all", "zh_CN", "en", "ja"))
    parser.add_argument(
        "--themes",
        default="default,dark",
        help="comma separated themes (default: default,dark)",
    )
    parser.add_argument(
        "--output",
        default="",
        help="optional directory for screenshots (shots_windows_<scale>/) and logs",
    )
    parser.add_argument(
        "--platform",
        default="",
        help="Qt platform override (default: windows on Windows, offscreen elsewhere)",
    )
    parser.add_argument(
        "--dialogs",
        nargs="*",
        default=[],
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)
    if args.child:
        if not args.dialogs:
            from ui_layout_audit import AUDIT_DIALOG_NAMES

            args.dialogs = list(AUDIT_DIALOG_NAMES)
        return _run_child(args)
    if not args.dialogs:
        from ui_layout_audit import AUDIT_DIALOG_NAMES

        args.dialogs = list(AUDIT_DIALOG_NAMES)
    return _run_parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
