"""Stage 9C-4 (RV-36): layout audit matrix & shot/smoke script gate wiring.

Covers surfaces previously outside ``AUDIT_DIALOG_NAMES`` (ReaderDialog modes,
ImageViewerDialog, CommandPaletteDialog, PlayerDialog) with their own size
matrices, injects historical defects to prove the new gates fail on them, and
verifies ``ui_audit_shots.py`` and ``ui_layout_smoke.py`` wire ``audit_layout``.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel
from ui_layout_audit import (
    AUDIT_DIALOG_NAMES,
    AUDIT_DIALOG_SIZES,
    create_audit_env,
    create_audit_window,
    format_findings,
    seed_audit_home,
)
from ui_reader_audit_scenes import (
    DEFAULT_SMOKE_SCENES,
    PALETTE_AUDIT_SIZES,
    PLAYER_AUDIT_SIZES,
    READER_AUDIT_SIZES,
    SCENE_REGISTRY,
    VIEWER_AUDIT_SIZES,
    apply_scene_theme,
    audit_scene_gate,
    audit_scene_sizes,
    create_scene_dialog,
    scene_allows_theme,
    wait_webtoon_pages_loaded,
    webtoon_quadrant_pixel_findings,
)

from media_library.ui.image_canvas import ImageViewCanvas
from media_library.ui.reader_comic_webtoon import ComicWebtoonCanvas
from media_library.ui.theme import apply_app_style

ROOT = Path(__file__).resolve().parents[1]


def _load_script(module_name: str, relative_path: str):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / relative_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def scene_env(qapp, tmp_path_factory):
    home = tmp_path_factory.mktemp("rv36_scene_env") / "home"
    seed_audit_home(home)
    env = create_audit_env(home)
    window = create_audit_window(qapp, env)
    yield env, window
    try:
        window.close()
        qapp.processEvents()
    finally:
        try:
            env.context.close()
        except Exception:
            pass
        apply_app_style(qapp, "default", "zh_CN")


@pytest.fixture(autouse=True)
def _restore_default_style(qapp):
    yield
    apply_app_style(qapp, "default", "zh_CN")


def test_scene_registry_covers_surfaces_without_inflating_tool_matrix() -> None:
    # The 23-tool-dialog matrix and 3 tool sizes must stay pinned.
    assert len(AUDIT_DIALOG_NAMES) == 23
    assert len(set(AUDIT_DIALOG_NAMES)) == 23
    assert AUDIT_DIALOG_SIZES == ((1000, 820), (860, 640), (1240, 960))
    assert set(SCENE_REGISTRY).isdisjoint(AUDIT_DIALOG_NAMES)

    expected_reader_sizes = ((880, 620), (959, 640), (960, 640), (1024, 640), (1100, 800))
    assert READER_AUDIT_SIZES == expected_reader_sizes
    reader_names = [name for name, s in SCENE_REGISTRY.items() if s.kind == "reader"]
    for name in reader_names:
        scene = SCENE_REGISTRY[name]
        assert scene.sizes == expected_reader_sizes and scene.min_size == (880, 620)
        assert scene_allows_theme(name, "default") and scene_allows_theme(name, "dark")
    p_imm, s_imm = SCENE_REGISTRY["reader_paged_immersive"], SCENE_REGISTRY["reader_paged_standard"]
    assert (p_imm.immersive, p_imm.webtoon) == (True, False)
    assert (s_imm.immersive, s_imm.webtoon) == (False, False)

    viewer = SCENE_REGISTRY["viewer_standard"]
    assert viewer.kind == "viewer" and viewer.sizes == VIEWER_AUDIT_SIZES
    assert VIEWER_AUDIT_SIZES == ((640, 420), (800, 480), (1120, 680))
    palette = SCENE_REGISTRY["palette_popup"]
    assert palette.kind == "palette" and palette.sizes == PALETTE_AUDIT_SIZES
    player = SCENE_REGISTRY["player_forced_dark"]
    assert player.kind == "player" and player.themes == ("dark",)
    assert player.sizes == PLAYER_AUDIT_SIZES
    assert scene_allows_theme("player_forced_dark", "dark")
    assert not scene_allows_theme("player_forced_dark", "default")
    assert all(w >= 960 and h >= 600 for w, h in player.sizes)

    # Default smoke run includes all new scenes so native Windows smoke exercises them.
    assert set(DEFAULT_SMOKE_SCENES) == set(SCENE_REGISTRY)


def test_tool_command_locale_keys_all_resolve_in_three_languages(qapp, tmp_path) -> None:
    from media_library.app import bootstrap
    from media_library.ui.main_window import MainWindow
    from media_library.ui.main_window_commands import TOOL_COMMANDS

    loc_dir = ROOT / "src" / "media_library" / "locales"
    locales = {}
    for lang in ("zh_CN", "en", "ja"):
        locales[lang] = json.loads((loc_dir / f"{lang}.json").read_text(encoding="utf-8"))
    for meta in TOOL_COMMANDS:
        for key in (meta.title_key, meta.tooltip_key, *meta.keyword_keys):
            for lang, mapping in locales.items():
                assert key in mapping, f"{lang} missing locale key {key!r} for command {meta.key!r}"

    context = bootstrap(tmp_path / "home", console_log=False)
    window = MainWindow(context)
    try:
        for lang in ("zh_CN", "en", "ja"):
            window.set_language(lang)
            qapp.processEvents()
            tooltips = [action.toolTip() for action in window._tools_menu.actions()]
            for tip in tooltips:
                if tip:
                    assert not tip.startswith("library."), (
                        f"{lang} tools menu tooltip is a raw key {tip!r}"
                    )
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()


def test_reader_scene_matrix_120_layouts(scene_env, qapp, monkeypatch) -> None:
    # Offscreen virtual screen is smaller than large windows; keep exact requested sizes.
    monkeypatch.setattr("media_library.ui.image_viewer.fit_dialog_to_screen", lambda _w: False)
    env, window = scene_env
    scene_names = tuple(name for name, s in SCENE_REGISTRY.items() if s.kind == "reader")
    checked = 0
    for theme in ("default", "dark"):
        for language in ("zh_CN", "en", "ja"):
            apply_scene_theme(qapp, env, theme, language)
            for scene_name in scene_names:
                scene = SCENE_REGISTRY[scene_name]
                dialog, cleanup = create_scene_dialog(env, window, qapp, scene_name)
                try:
                    actuals = audit_scene_sizes(qapp, dialog, scene.sizes)
                    for requested, (actual, findings) in zip(scene.sizes, actuals, strict=True):
                        label = f"{scene_name} [{theme}/{language}] {actual[0]}x{actual[1]}"
                        assert actual == requested, f"expected {requested}, got {actual}"
                        assert findings == [], format_findings(label, findings)
                        checked += 1
                finally:
                    cleanup()
    assert checked == 4 * 2 * 3 * len(READER_AUDIT_SIZES) == 120


def test_webtoon_width_fit_wide_quadrant_and_no_hscroll(scene_env, qapp, monkeypatch) -> None:
    monkeypatch.setattr("media_library.ui.image_viewer.fit_dialog_to_screen", lambda _w: False)
    env, window = scene_env
    for language in ("zh_CN", "en", "ja"):
        apply_scene_theme(qapp, env, "dark", language)
        for scene_name in ("reader_webtoon_immersive", "reader_webtoon_standard"):
            dialog, cleanup = create_scene_dialog(env, window, qapp, scene_name)
            try:
                view = dialog._comic_webtoon_view
                for w, h in (READER_AUDIT_SIZES[0], READER_AUDIT_SIZES[-1]):
                    dialog.resize(w, h)
                    assert dialog._comic_fit == "width", (
                        f"{scene_name} [{language}] expected width-fit, got {dialog._comic_fit}"
                    )
                    assert view.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                    # Anchor wide quad page (index 2, 1800x900) and require full load + 4 colors.
                    view.scroll_to_page(2)
                    assert wait_webtoon_pages_loaded(dialog, qapp, (2,)) is True
                    audit_scene_sizes(qapp, dialog, ((w, h),), settle_ms=80.0)
                    assert view.horizontalScrollBar().maximum() == 0
                    assert webtoon_quadrant_pixel_findings(dialog, 2) == [], (
                        f"{scene_name} [{language}] {w}x{h} wide quad page target rect broken"
                    )
            finally:
                cleanup()


def test_viewer_scene_matrix_18_exact_sizes(scene_env, qapp, monkeypatch) -> None:
    monkeypatch.setattr("media_library.ui.image_viewer.fit_dialog_to_screen", lambda _w: False)
    env, window = scene_env
    checked = 0
    for theme in ("default", "dark"):
        for language in ("zh_CN", "en", "ja"):
            apply_scene_theme(qapp, env, theme, language)
            dialog, cleanup = create_scene_dialog(env, window, qapp, "viewer_standard")
            try:
                results = audit_scene_sizes(qapp, dialog, VIEWER_AUDIT_SIZES)
                for requested, (actual, findings) in zip(VIEWER_AUDIT_SIZES, results, strict=True):
                    assert actual == requested, (
                        f"viewer must honor exact size offscreen, asked {requested}, got {actual}"
                    )
                    label = f"RV-36 viewer_standard [{theme}/{language}] {actual[0]}x{actual[1]}"
                    assert findings == [], format_findings(label, findings)
                    checked += 1
            finally:
                cleanup()
    assert checked == 18


def test_palette_popup_and_player_forced_dark_dedicated_audit(scene_env, qapp) -> None:
    env, window = scene_env

    for theme in ("default", "dark"):
        for language in ("zh_CN", "en", "ja"):
            apply_scene_theme(qapp, env, theme, language)
            dialog, cleanup = create_scene_dialog(env, window, qapp, "palette_popup")
            try:
                for actual, findings in audit_scene_sizes(qapp, dialog, PALETTE_AUDIT_SIZES):
                    label = f"RV-36 palette_popup [{theme}/{language}] {actual[0]}x{actual[1]}"
                    assert findings == [], format_findings(label, findings)
            finally:
                cleanup()

    # Player forces endfieldTheme=dark and runs only in dark app theme; uses _AuditMpvEngine.
    apply_scene_theme(qapp, env, "dark", "zh_CN")
    for language in ("zh_CN", "en", "ja"):
        apply_scene_theme(qapp, env, "dark", language)
        dialog, cleanup = create_scene_dialog(
            env, window, qapp, "player_forced_dark", initial_size=(960, 600)
        )
        try:
            assert dialog.property("endfieldTheme") == "dark"
            for actual, findings in audit_scene_sizes(qapp, dialog, PLAYER_AUDIT_SIZES):
                label = f"RV-36 player_forced_dark [{language}] {actual[0]}x{actual[1]}"
                assert findings == [], format_findings(label, findings)
            # Loop and delay-reset buttons must all lie inside the side scroll viewport,
            # and the text reset button must not elide its label in any language.
            dialog.resize(*PLAYER_AUDIT_SIZES[0])
            qapp.processEvents()
            viewport = dialog._side_scroll.viewport()
            loop_buttons = (dialog._loop_a_button, dialog._loop_b_button, dialog._loop_clear_button)
            for button in (*loop_buttons, dialog._subtitle_delay_reset):
                top_left = button.mapTo(viewport, button.rect().topLeft())
                right = top_left.x() + button.width()
                assert 0 <= top_left.x() and right <= viewport.width(), (
                    f"{language} button {button.text()!r} outside side viewport: "
                    f"left={top_left.x()} right={right} vw={viewport.width()}"
                )
            reset = dialog._subtitle_delay_reset
            assert reset.width() >= reset.sizeHint().width() - 1, (
                f"{language} delay reset button elides {reset.text()!r}: "
                f"width={reset.width()} sizeHint={reset.sizeHint().width()}"
            )
        finally:
            cleanup()


def _natural_quad_qimage(width: int = 1200, height: int = 1600):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter
    from ui_reader_audit_scenes import QUAD_RGB

    hw, hh = width // 2, height // 2
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.fillRect(QRect(0, 0, hw, hh), QColor(*QUAD_RGB[0]))
    painter.fillRect(QRect(hw, 0, width - hw, hh), QColor(*QUAD_RGB[1]))
    painter.fillRect(QRect(0, hh, hw, height - hh), QColor(*QUAD_RGB[2]))
    painter.fillRect(QRect(hw, hh, width - hw, height - hh), QColor(*QUAD_RGB[3]))
    painter.end()
    return image


class _LegacyRawDrawCanvas(ComicWebtoonCanvas):
    """Pre-RV-27 painter: draw natural source image with drawImage(QPointF...).

    Defined as a subclass (not monkeypatched onto ComicWebtoonCanvas) because
    PySide6 caches C++ virtual overrides per type on first dispatch.
    """

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            for index, image in self._images.items():
                if 0 <= index < len(self._heights):
                    target = self.target_rect(index)
                    painter.drawImage(QPointF(target.left(), target.top()), image)
        finally:
            painter.end()


def test_gate_catches_historical_webtoon_raw_drawimage_defect(scene_env, qapp) -> None:
    from ui_reader_audit_scenes import canvas_quadrant_pixel_findings

    env, window = scene_env
    apply_scene_theme(qapp, env, "default", "zh_CN")
    scene_name = "reader_webtoon_standard"
    dialog, cleanup = create_scene_dialog(
        env, window, qapp, scene_name, initial_size=READER_AUDIT_SIZES[0]
    )
    healthy_canvas = ComicWebtoonCanvas()
    legacy_canvas = _LegacyRawDrawCanvas()
    try:
        # Healthy live-reader gate passes on layout + quadrant pixels.
        assert audit_scene_gate(qapp, dialog, scene_name) == []

        # Same natural 1200x1600 source image and same target slot on both canvases.
        natural = _natural_quad_qimage(1200, 1600)
        for canvas in (healthy_canvas, legacy_canvas):
            canvas.configure([400], [534])
            canvas.set_image(0, natural)

        assert canvas_quadrant_pixel_findings(healthy_canvas, 0) == []
        broken_findings = canvas_quadrant_pixel_findings(legacy_canvas, 0)
        assert broken_findings, (
            "canvas quadrant gate must fail historical drawImage(QPointF...) raw drawing: "
            f"target={legacy_canvas.target_rect(0)}, source=1200x1600"
        )
        # Unscaled 1200px-wide source keeps red in the top-right of the 400px target.
        assert any("top-right" in item or "bottom-" in item for item in broken_findings)
    finally:
        for canvas in (healthy_canvas, legacy_canvas):
            canvas.close()
            canvas.deleteLater()
        qapp.processEvents()
        cleanup()


def test_gate_catches_historical_960_hard_threshold_defect(scene_env, qapp, monkeypatch) -> None:
    env, window = scene_env
    apply_scene_theme(qapp, env, "default", "en")
    scene_name = "reader_webtoon_standard"
    dialog, cleanup = create_scene_dialog(
        env, window, qapp, scene_name, initial_size=READER_AUDIT_SIZES[0]
    )
    try:
        # Healthy RV-32 ElidedLabel hint is clean across all reader scene sizes.
        assert audit_scene_gate(qapp, dialog, scene_name) == []

        # Inject historical configuration: plain non-eliding QLabel + `0 < width < 960` rule.
        old_hint = dialog._comic_hint_label
        text = old_hint.text()
        font = old_hint.font()
        controls = dialog._comic_controls
        bar = controls.layout()
        index = bar.indexOf(old_hint)
        assert index >= 0
        bar.takeAt(index)
        legacy_hint = QLabel(text, controls)
        legacy_hint.setObjectName(old_hint.objectName())
        legacy_hint.setFont(font)
        legacy_hint.setWordWrap(False)
        bar.insertWidget(index, legacy_hint, 0)
        old_hint.hide()
        old_hint.setParent(None)
        old_hint.deleteLater()
        dialog._comic_hint_label = legacy_hint

        def legacy_visibility(immersive=None, _d=dialog, _h=legacy_hint) -> None:
            immersive_now = _d._comic_immersive if immersive is None else immersive
            narrow = 0 < _d.width() < 960
            _h.setVisible(not immersive_now and not narrow and _d._message_kind is None)
            bar.activate()

        monkeypatch.setattr(dialog, "_update_comic_hint_visibility", legacy_visibility)
        dialog.resize(960, 640)
        dialog._update_comic_hint_visibility()
        qapp.processEvents()

        results = audit_scene_sizes(qapp, dialog, ((880, 620), (960, 640)))
        assert results[0][1] == [], format_findings("legacy 880 hidden", results[0][1])
        assert results[1][1] != [], (
            "gate must reproduce RV-32 label-clipped at 960x640 en Webtoon under legacy <960 rule: "
            + format_findings("legacy 960", results[1][1])
        )
        assert any(f.kind == "label-clipped" for f in results[1][1]), [
            (f.kind, f.detail) for f in results[1][1]
        ]
    finally:
        cleanup()


def test_gate_catches_historical_viewer_canvas_min_height_380_defect(
    scene_env, qapp, monkeypatch
) -> None:
    monkeypatch.setattr("media_library.ui.image_viewer.fit_dialog_to_screen", lambda _w: False)
    env, window = scene_env
    apply_scene_theme(qapp, env, "default", "zh_CN")
    dialog, cleanup = create_scene_dialog(
        env, window, qapp, "viewer_standard", initial_size=(640, 420)
    )
    try:
        canvas: ImageViewCanvas = dialog._canvas
        healthy = audit_scene_sizes(qapp, dialog, ((640, 420),))
        assert healthy[0][0] == (640, 420)
        assert healthy[0][1] == [], format_findings("healthy 640x420", healthy[0][1])

        # Historical RV-33 defect: ImageViewCanvas minimum 560x380 inside 640x420 window.
        original_min = canvas.minimumSize()
        try:
            canvas.setMinimumSize(560, 380)
            dialog.resize(640, 420)
            qapp.processEvents()
            bad = audit_scene_sizes(qapp, dialog, ((640, 420),))
            assert bad[0][1] != [], "gate must catch canvas min-height 380 overflow at 640x420"
        finally:
            canvas.setMinimumSize(original_min)
            dialog.resize(640, 420)
            qapp.processEvents()
        restored = audit_scene_sizes(qapp, dialog, ((640, 420),))
        assert restored[0][1] == [], format_findings("restored 640x420", restored[0][1])
    finally:
        cleanup()


def test_rv27_rv28_rv29_guards_have_no_manual_opt_in() -> None:
    source_path = ROOT / "tests" / "test_reader_comic_stage9.py"
    assert source_path.parent == ROOT / "tests"  # collected by default testpaths=["tests"]
    import test_reader_comic_stage9 as stage9_reader_tests

    expected_guards = (
        "test_webtoon_canvas_draws_into_target_rect",
        "test_webtoon_reader_renders_quadrant_pages_by_fit",
        "test_webtoon_tiny_pages_idle_has_zero_decode_churn",
        "test_webtoon_cache_byte_budget_holds_for_2k_and_4k",
    )
    for name in expected_guards:
        func = getattr(stage9_reader_tests, name, None)
        assert callable(func), f"missing default-suite guard {name}"
        source = inspect.getsource(func)
        assert "pytest.mark.skip" not in source
        assert "skipif" not in source
        assert "os.environ" not in source and "getenv" not in source
        assert name in source_path.read_text(encoding="utf-8")


def test_ui_audit_shots_strict_audit_and_new_scenes(tmp_path, qapp, monkeypatch, capsys) -> None:
    shots = _load_script("ui_audit_shots_rv36", "scripts/ui_audit_shots.py")

    # CLI advertises --strict-audit and --only.
    assert shots.main(["--help"]) == 0
    help_text = capsys.readouterr().out
    assert "--strict-audit" in help_text and "--only" in help_text

    out_dir = tmp_path / "shots_happy"
    selected = (
        "reader_comic_standard,reader_comic_webtoon,reader_comic_webtoon_wide_narrow,"
        "image_viewer,image_viewer_min"
    )
    code = shots.main(
        [
            "--output",
            str(out_dir),
            "--lang",
            "zh_CN",
            "--theme",
            "default",
            "--only",
            selected,
            "--strict-audit",
        ]
    )
    captured = capsys.readouterr()
    apply_app_style(qapp, "default", "zh_CN")
    assert code == 0, captured.out + captured.err
    assert "audit_findings=0" in captured.out

    summary_files = list(out_dir.glob("audit_summary*.json"))
    assert len(summary_files) == 1, summary_files
    summary = json.loads(summary_files[0].read_text(encoding="utf-8"))
    assert summary["finding_count"] == 0
    shot_names = {record["shot"] for record in summary["records"]}
    assert {
        "reader_comic_standard",
        "reader_comic_webtoon",
        "reader_comic_webtoon_wide_narrow",
        "image_viewer",
        "image_viewer_min",
    } <= shot_names

    # Seeded CBZ mixes quadrant, pure-white, wide and narrow pages for visual diagnosis.
    cbz_path = next(Path(out_dir).glob("home/阅读/*.cbz"))
    from io import BytesIO

    from PIL import Image

    with zipfile.ZipFile(cbz_path) as archive:
        images = [Image.open(BytesIO(archive.read(n))) for n in sorted(archive.namelist())]
    sizes = [(im.width, im.height) for im in images]
    assert any(w >= 1.8 * h for w, h in sizes), f"missing wide page in {sizes}"
    assert any(h >= 1.8 * w for w, h in sizes), f"missing narrow page in {sizes}"
    assert any(
        all(
            im.getpixel((x, y)) == (255, 255, 255)
            for x, y in ((5, 5), (im.width - 6, im.height - 6))
        )
        for im in images
    ), "missing pure-white page"

    # Inject an audit finding: non-strict logs/records it and exits 0; strict exits 1.
    from ui_layout_audit import LayoutFinding

    forced = [LayoutFinding("injected", "Probe", "forced strict-audit finding")]
    monkeypatch.setattr(shots, "audit_layout", lambda _w: forced)
    fail_out = tmp_path / "shots_injected"
    base_args = ["--output", str(fail_out), "--lang", "zh_CN", "--only", "image_viewer"]
    non_strict = shots.main(base_args)
    non_strict_out = capsys.readouterr().out
    apply_app_style(qapp, "default", "zh_CN")
    assert non_strict == 0
    assert "audit_findings=1" in non_strict_out
    non_strict_summary = json.loads(
        next(fail_out.glob("audit_summary*.json")).read_text(encoding="utf-8")
    )
    assert non_strict_summary["finding_count"] == 1

    strict = shots.main([*base_args, "--strict-audit"])
    capsys.readouterr()
    apply_app_style(qapp, "default", "zh_CN")
    assert strict != 0


def test_ui_layout_smoke_scenes_and_summary_json(tmp_path) -> None:
    smoke = _load_script("ui_layout_smoke_rv36", "scripts/ui_layout_smoke.py")
    tool_names, scene_names = smoke.resolve_dialog_targets([])
    assert tool_names == list(AUDIT_DIALOG_NAMES)
    assert set(scene_names) == set(DEFAULT_SMOKE_SCENES)
    with pytest.raises(ValueError):
        smoke.resolve_dialog_targets(["definitely_not_a_dialog_or_scene"])

    out_dir = tmp_path / "smoke"
    env = dict(os.environ)
    env.update(
        {
            "PYTHONUTF8": "1",
            "QT_QPA_PLATFORM": "offscreen",
            "QT_QPA_FONTDIR": os.environ.get("QT_QPA_FONTDIR", r"C:\Windows\Fonts"),
            "PYTHONPATH": f"{ROOT / 'src'};{ROOT / 'tests'}",
            "MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE": "1",
        }
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "ui_layout_smoke.py"),
            "--platform",
            "offscreen",
            "--scales",
            "1",
            "--lang",
            "zh_CN",
            "--themes",
            "default,dark",
            "--dialogs",
            "reader_paged_standard,viewer_standard,palette_popup,player_forced_dark",
            "--output",
            str(out_dir),
            "--no-show",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    # MainWindow contributes 6 audits per (theme, language): 3 normal + 3 compact.
    # default theme: main(6) + reader(5) + viewer(3) + palette(3) = 17;
    # dark theme adds player_forced_dark(3) -> 6+5+3+3+3 = 20; total = 37.
    assert "checked 37 dialog/window layouts" in proc.stdout, proc.stdout
    summary_path = out_dir / "layout_smoke_summary.json"
    assert summary_path.exists(), "parent smoke must write layout_smoke_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["per_scale"] == {"1": 37}
    assert summary["total_layouts"] == 37
    assert summary["platform"] == "offscreen"
    assert summary["no_show"] is True
    scale_summary = json.loads(
        (out_dir / "shots_windows_1" / "layout_smoke_scale1.json").read_text(encoding="utf-8")
    )
    assert scale_summary["no_show"] is True
