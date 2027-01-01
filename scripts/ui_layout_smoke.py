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
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT / "src"), str(ROOT / "tests"), str(ROOT / "scripts")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from safe_removal import temporary_managed_dir  # noqa: E402


def resolve_dialog_targets(dialog_names: list[str]) -> tuple[list[str], list[str]]:
    """Split CLI ``--dialogs`` into ``(tool_dialogs, audit_scenes)`` and validate.

    Empty *dialog_names* selects all 23 tool dialogs plus all RV-36 scenes.
    """
    from ui_layout_audit import AUDIT_DIALOG_NAMES
    from ui_reader_audit_scenes import DEFAULT_SMOKE_SCENES, SCENE_REGISTRY

    expanded = [part.strip() for raw in dialog_names for part in raw.split(",") if part.strip()]
    if not expanded:
        return list(AUDIT_DIALOG_NAMES), list(DEFAULT_SMOKE_SCENES)
    tools: list[str] = []
    scenes: list[str] = []
    for name in expanded:
        if name in AUDIT_DIALOG_NAMES:
            tools.append(name)
        elif name in SCENE_REGISTRY:
            scenes.append(name)
        else:
            raise ValueError(f"unknown dialog or audit scene name: {name!r}")
    return tools, scenes


def _settle(app, budget_ms: int = 30) -> None:
    deadline = time.monotonic() + budget_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def _enable_dont_show_on_screen() -> None:
    """Set ``Qt.WA_DontShowOnScreen`` on every top-level window before showing.

    Keeps native ``windows`` QPA (DirectWrite font stack and real layout logic)
    while never popping visible desktop windows or stealing focus.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    original_show = QWidget.show
    original_set_visible = QWidget.setVisible

    def silent_show(widget) -> None:
        if widget.isWindow():
            widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        original_show(widget)

    def silent_set_visible(widget, visible: bool) -> None:
        if visible and widget.isWindow():
            widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        original_set_visible(widget, visible)

    QWidget.show = silent_show
    QWidget.setVisible = silent_set_visible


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
    if getattr(args, "no_show", False):
        _enable_dont_show_on_screen()
    languages = ("zh_CN", "en", "ja") if args.lang == "all" else (args.lang,)
    themes = [theme.strip() for theme in args.themes.split(",") if theme.strip()]
    shots_dir = Path(args.shots_dir) if args.shots_dir else None
    if shots_dir is not None:
        shots_dir.mkdir(parents=True, exist_ok=True)

    with temporary_managed_dir(ROOT / ".local" / "layout-smoke", "layout-") as tmp:
        home = tmp / "home"
        seed_audit_home(home)
        apply_app_style(app, "default", "zh_CN")
        env = create_audit_env(home)
        window = create_audit_window(app, env)
        factories = dialog_factories(env, window)
        tool_names, scene_names = resolve_dialog_targets(args.dialogs)
        from ui_reader_audit_scenes import (
            SCENE_REGISTRY,
            create_scene_dialog,
            scene_allows_theme,
        )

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
                    for dialog_name in [*tool_names, *scene_names]:
                        if dialog_name in SCENE_REGISTRY:
                            if not scene_allows_theme(dialog_name, theme):
                                continue
                            scene = SCENE_REGISTRY[dialog_name]
                            dialog, cleanup = create_scene_dialog(
                                env,
                                window,
                                app,
                                dialog_name,
                                initial_size=scene.sizes[0],
                            )
                            try:
                                for req_width, req_height in scene.sizes:
                                    dialog.resize(req_width, req_height)
                                    _settle(app, 40)
                                    findings = audit_layout(dialog)
                                    audited += 1
                                    if findings:
                                        actual_w, actual_h = dialog.width(), dialog.height()
                                        size_text = f"{actual_w}x{actual_h}"
                                        if (actual_w, actual_h) != (req_width, req_height):
                                            size_text += f" (requested {req_width}x{req_height})"
                                        label = (
                                            f"[scale {args.scale}] [theme {theme}] {dialog_name}"
                                            f" [{language}]"
                                        )
                                        failures.append(
                                            format_findings(f"{label} at {size_text}", findings)
                                        )
                                if language == "zh_CN":
                                    shot_w, shot_h = scene.sizes[-1]
                                    dialog.resize(shot_w, shot_h)
                                    _settle(app, 40)
                                    capture(
                                        dialog,
                                        f"{dialog_name}__zh_CN__scale{args.scale}{theme_suffix}.png",
                                    )
                            finally:
                                cleanup()
                            continue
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
        scale_summary = {
            "scale": args.scale,
            "platform": QApplication.platformName(),
            "no_show": bool(getattr(args, "no_show", False)),
            "audited": audited,
            "finding_groups": len(failures),
            "tool_dialogs": tool_names,
            "scenes": scene_names,
            "failures": failures,
        }
        (shots_dir / f"layout_smoke_scale{args.scale}.json").write_text(
            json.dumps(scale_summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(
        f"[scale {args.scale}] checked {audited} dialog/window layouts, "
        f"{len(failures)} finding group(s)"
    )
    for block in failures:
        print(block)
    return 1 if failures else 0


def _run_parent(args: argparse.Namespace) -> int:
    resolve_dialog_targets(args.dialogs)
    scales = [scale.strip() for scale in args.scales.split(",") if scale.strip()]
    platform_name = args.platform or ("windows" if sys.platform == "win32" else "offscreen")
    failed_scales: list[str] = []
    per_scale: dict[str, int] = {}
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
        if args.no_show:
            command.append("--no-show")
        if args.dialogs:
            command.append("--dialogs")
            command.extend(args.dialogs)
        if args.output:
            output = Path(args.output)
            if not output.is_absolute():
                output = ROOT / output
            shots_dir = output / f"shots_windows_{scale.replace('.', '_')}"
            command.extend(["--shots-dir", str(shots_dir)])
        print(f"== layout smoke at QT_SCALE_FACTOR={scale} ({platform_name}) ==", flush=True)
        result = subprocess.run(
            command,
            env=env,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        sys.stdout.write(result.stdout or "")
        sys.stdout.flush()
        match = re.search(r"checked (\d+) dialog/window layouts", result.stdout or "")
        per_scale[scale] = int(match.group(1)) if match else 0
        if result.returncode != 0:
            failed_scales.append(scale)
    summary = {
        "platform": platform_name,
        "no_show": bool(args.no_show),
        "per_scale": per_scale,
        "total_layouts": sum(per_scale.values()),
        "all_passed": not failed_scales,
        "failed_scales": failed_scales,
    }
    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = ROOT / output
        output.mkdir(parents=True, exist_ok=True)
        (output / "layout_smoke_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(f"layout smoke summary: per-scale {per_scale}, total {summary['total_layouts']} layouts")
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
        "--no-show",
        action="store_true",
        help="set Qt.WA_DontShowOnScreen on windows so native smoke shows no desktop popups",
    )
    parser.add_argument(
        "--dialogs",
        nargs="*",
        default=[],
        help=(
            "optional tool dialog names and/or audit scene names "
            "(default: 23 tool dialogs plus all RV-36 scenes)"
        ),
    )
    args = parser.parse_args(argv)
    try:
        resolve_dialog_targets(args.dialogs)
    except ValueError as exc:
        parser.error(str(exc))
    if args.child:
        return _run_child(args)
    return _run_parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
