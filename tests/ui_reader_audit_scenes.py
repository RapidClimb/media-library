"""Dedicated layout-audit scenes for reader, viewer, popup palette and player.

Stage 9C-4 (RV-36): ``AUDIT_DIALOG_NAMES`` / ``AUDIT_DIALOG_SIZES`` stay pinned to
the 23 resizable tool dialogs so their 3-size sweep is not inflated.  Surfaces
whose sizing or state model differs get named scenes with their own size lists:

* ``reader_*`` scenes (paged / Webtoon x immersive / standard) use the five
  breakpoint sizes 880x620, 959x640, 960x640, 1024x640 and 1100x800.
* ``viewer_standard`` uses 640x420, 800x480 and 1120x680 (its minimum is 640x420,
  far below the 860x640 tool-dialog row).
* ``palette_popup`` uses popup-oriented sizes because CommandPaletteDialog is a
  compact command surface rather than a free-resize settings dialog.
* ``player_forced_dark`` runs under ``dark`` app theme (it forces ``endfieldTheme``
  dark on itself, and ``audit_contrast()`` checks the active theme tokens) and
  uses sizes anchored at its 960x600 minimum.  It stubs ``MpvEngine`` during
  construction so no external libmpv window or decoder thread is spawned.

Fixtures live outside scanned category folders and never rescan the library, so
using them leaves MainWindow's model and ``seed_audit_home`` untouched.
"""

from __future__ import annotations

import time
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from PIL import Image, ImageDraw

from media_library.media_files import MediaFile
from media_library.ui.theme import apply_app_style

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication, QWidget

QUAD_RGB = (
    (220, 30, 30),  # top-left red
    (30, 190, 50),  # top-right green
    (30, 60, 220),  # bottom-left blue
    (230, 200, 20),  # bottom-right yellow
)

READER_AUDIT_SIZES = ((880, 620), (959, 640), (960, 640), (1024, 640), (1100, 800))
VIEWER_AUDIT_SIZES = ((640, 420), (800, 480), (1120, 680))
PALETTE_AUDIT_SIZES = ((560, 400), (680, 520), (760, 580))
PLAYER_AUDIT_SIZES = ((960, 600), (1100, 700), (1280, 760))


@dataclass(frozen=True)
class ReaderAuditScene:
    name: str
    kind: str
    sizes: tuple[tuple[int, int], ...]
    immersive: bool | None = None
    webtoon: bool | None = None
    themes: tuple[str, ...] | None = None
    min_size: tuple[int, int] = (0, 0)


SCENE_REGISTRY: dict[str, ReaderAuditScene] = {
    "reader_paged_immersive": ReaderAuditScene(
        "reader_paged_immersive",
        "reader",
        READER_AUDIT_SIZES,
        immersive=True,
        webtoon=False,
        min_size=(880, 620),
    ),
    "reader_paged_standard": ReaderAuditScene(
        "reader_paged_standard",
        "reader",
        READER_AUDIT_SIZES,
        immersive=False,
        webtoon=False,
        min_size=(880, 620),
    ),
    "reader_webtoon_immersive": ReaderAuditScene(
        "reader_webtoon_immersive",
        "reader",
        READER_AUDIT_SIZES,
        immersive=True,
        webtoon=True,
        min_size=(880, 620),
    ),
    "reader_webtoon_standard": ReaderAuditScene(
        "reader_webtoon_standard",
        "reader",
        READER_AUDIT_SIZES,
        immersive=False,
        webtoon=True,
        min_size=(880, 620),
    ),
    "viewer_standard": ReaderAuditScene(
        "viewer_standard",
        "viewer",
        VIEWER_AUDIT_SIZES,
        min_size=(640, 420),
    ),
    "palette_popup": ReaderAuditScene(
        "palette_popup",
        "palette",
        PALETTE_AUDIT_SIZES,
        min_size=(560, 400),
    ),
    "player_forced_dark": ReaderAuditScene(
        "player_forced_dark",
        "player",
        PLAYER_AUDIT_SIZES,
        themes=("dark",),
        min_size=(960, 600),
    ),
}

# Scenes included by default when scripts/ui_layout_smoke.py --dialogs is omitted.
DEFAULT_SMOKE_SCENES: tuple[str, ...] = tuple(SCENE_REGISTRY)


def scene_allows_theme(scene_name: str, theme: str) -> bool:
    scene = SCENE_REGISTRY[scene_name]
    return scene.themes is None or theme in scene.themes


def pump(app: QApplication, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.004)
    app.processEvents()


def quadrant_pil_image(size: tuple[int, int]) -> Image.Image:
    w, h = size
    image = Image.new("RGB", size, QUAD_RGB[0])
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w // 2 - 1, h // 2 - 1), fill=QUAD_RGB[0])
    draw.rectangle((w // 2, 0, w - 1, h // 2 - 1), fill=QUAD_RGB[1])
    draw.rectangle((0, h // 2, w // 2 - 1, h - 1), fill=QUAD_RGB[2])
    draw.rectangle((w // 2, h // 2, w - 1, h - 1), fill=QUAD_RGB[3])
    return image


def _png_bytes(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG", compress_level=1)
    return buffer.getvalue()


def mixed_comic_page_bytes() -> dict[str, bytes]:
    """Six-page CBZ mixing quadrants, pure white pages and wide/narrow ratios."""
    return {
        "01_quad.png": _png_bytes(quadrant_pil_image((1200, 1600))),
        "02_white.png": _png_bytes(Image.new("RGB", (900, 1300), (255, 255, 255))),
        "03_wide_quad.png": _png_bytes(quadrant_pil_image((2000, 1000))),
        "04_narrow_quad.png": _png_bytes(quadrant_pil_image((500, 1800))),
        "05_white_tall.png": _png_bytes(Image.new("RGB", (800, 1400), (255, 255, 255))),
        "06_quad_small.png": _png_bytes(quadrant_pil_image((640, 960))),
    }


def ensure_scene_assets(env: Any) -> SimpleNamespace:
    """Create (once per env) CBZ / image / dummy-video fixtures without rescanning."""
    cached = getattr(env, "_reader_scene_assets", None)
    if cached is not None:
        return cached
    root = Path(env.home) / "阅读" / "_audit_scenes"
    root.mkdir(parents=True, exist_ok=True)

    cbz_path = root / "mixed_pages.cbz"
    with zipfile.ZipFile(cbz_path, "w") as archive:
        for name, payload in mixed_comic_page_bytes().items():
            archive.writestr(name, payload)

    plates_dir = root / "viewer_plates"
    plates_dir.mkdir(parents=True, exist_ok=True)
    white_png = plates_dir / "white_plate.png"
    Image.new("RGB", (1200, 700), (255, 255, 255)).save(white_png)
    quad_png = plates_dir / "quad_plate.png"
    quadrant_pil_image((1400, 900)).save(quad_png)
    viewer_files = [MediaFile(white_png, white_png.name), MediaFile(quad_png, quad_png.name)]

    clips_dir = root / "player_clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    clip1 = clips_dir / "clip 01.mp4"
    clip2 = clips_dir / "clip 02.mp4"
    clip1.write_bytes(b"synthetic-audio-layout-probe" * 32)
    clip2.write_bytes(b"synthetic-audio-layout-probe" * 32)
    player_files = [MediaFile(clip1, clip1.name), MediaFile(clip2, clip2.name)]
    player_item = SimpleNamespace(
        id=int(env.game_item.id),
        name="Audit Clip",
        effective_title="Audit Clip — 多语言标题与侧栏边界检查样本",
        category="videos",
        full_path=str(clip1),
    )
    cached = SimpleNamespace(
        comic_path=cbz_path,
        viewer_files=viewer_files,
        player_files=player_files,
        player_item=player_item,
    )
    env._reader_scene_assets = cached
    return cached


class _AuditMpvEngine:
    """In-memory stand-in for MpvEngine; never opens libmpv or a native window."""

    def __init__(self, window_id=None, *, extra_options=None) -> None:
        self.window_id = window_id
        self.extra_options = dict(extra_options or {})
        self.volume = int(self.extra_options.get("volume", 80))
        self.muted = False
        self.duration: float | None = 120.0
        self.position = 0.0
        self.paused = True
        self.ended = False
        self.speed = 1.0
        self.sub_delay = 0.0
        self.subtitle_font_size = 44.0
        self.subtitle_outline = 2.0
        self.replaygain = "off"
        self.chapters: list[dict[str, Any]] = []
        self.chapter_index: int | None = None
        self.tracks: list[dict[str, Any]] = []
        self.media_path: Path | None = None

    @property
    def time_pos(self) -> float | None:
        return None if self.ended else self.position

    def load(self, media_path, timeout: float = 10.0) -> None:
        del timeout
        self.media_path = Path(media_path)
        self.duration = 120.0
        self.position = 0.0
        self.paused = False
        self.ended = False
        self.tracks = [
            {"type": "audio", "id": 1, "title": "Japanese", "lang": "jpn", "selected": True},
            {"type": "audio", "id": 2, "title": "English", "lang": "eng", "selected": False},
            {"type": "sub", "id": 1, "title": "中文简体字幕轨道", "lang": "zho", "selected": False},
        ]

    def set_sub_delay(self, value) -> float:
        self.sub_delay = float(value)
        return self.sub_delay

    def set_speed(self, value) -> float:
        self.speed = float(value)
        return self.speed

    def set_volume(self, value) -> int:
        self.volume = int(value)
        return self.volume

    def __getattr__(self, name: str):
        return lambda *args, **kwargs: None


def wait_comic_loaded(dialog: Any, app: QApplication, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    last_size: tuple[int, int] | None = None
    stable = 0
    while time.monotonic() < deadline:
        app.processEvents()
        ready = (
            dialog._comic_page_token is None
            and dialog._comic_scale_token is None
            and dialog._comic_scale_target is None
            and (
                dialog._page_pixmap is not None
                or dialog._page_load_error is not None
                or dialog._message_kind == "error"
            )
        )
        if ready and dialog.is_comic:
            size = (dialog._page_label.width(), dialog._page_label.height())
            if size == last_size:
                stable += 1
                if stable >= 3:
                    return
            else:
                last_size = size
                stable = 0
        elif ready:
            pump(app, 0.01)
            if dialog._comic_page_token is None and dialog._comic_scale_token is None:
                return
        time.sleep(0.004)
    raise AssertionError(
        "scene comic page did not finish decoding: "
        f"ptok={dialog._comic_page_token is not None} "
        f"stok={dialog._comic_scale_token is not None} "
        f"target={dialog._comic_scale_target} "
        f"pix={dialog._page_pixmap is not None} err={dialog._page_load_error} "
        f"msg={dialog._message_kind} is_comic={dialog.is_comic} "
        f"label={dialog._page_label.width()}x{dialog._page_label.height()}"
    )


def wait_webtoon_ready(dialog: Any, app: QApplication, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if dialog._comic_webtoon_layout_ready and dialog._comic_webtoon_page_sizes:
            pump(app, 0.015)
            return
        time.sleep(0.004)
    raise AssertionError("scene webtoon layout did not become ready")


def wait_webtoon_pages_loaded(
    dialog: Any, app: QApplication, indices, *, timeout: float = 20.0
) -> bool:
    """Pump events until every *index* is decoded or errored on the Webtoon canvas."""
    wanted = tuple(indices)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        canvas = dialog._comic_webtoon_view.canvas
        done = canvas.loaded_indices() | canvas.error_indices()
        if all(index in done for index in wanted):
            pump(app, 0.03)
            return True
        time.sleep(0.004)
    return False


def _prepare_reader(dialog: Any, app: QApplication, scene: ReaderAuditScene) -> None:
    # A previous dialog on the same path may have persisted webtoon=True, so the
    # new ReaderDialog can restore directly into Webtoon (where _page_pixmap is
    # never populated).  Normalize to paged first before awaiting paged pixmap.
    dialog.show()
    if dialog._comic_webtoon:
        dialog._set_comic_webtoon(False)
        pump(app, 0.05)
    pump(app, 0.08)
    wait_comic_loaded(dialog, app)
    if dialog._immersive_button.isChecked() != bool(scene.immersive):
        dialog._immersive_button.setChecked(bool(scene.immersive))
    pump(app, 0.04)
    if scene.webtoon:
        # Vertical strip scenes exercise the standard width-fit column so wide
        # and narrow pages stack without horizontal panning.
        if dialog._comic_fit != "width":
            dialog._set_comic_fit("width")
            pump(app, 0.04)
        if not dialog._comic_webtoon:
            dialog._set_comic_webtoon(True)
        pump(app, 0.06)
        wait_webtoon_ready(dialog, app)
        dialog._comic_webtoon_view.scroll_to_page(0)
        if not wait_webtoon_pages_loaded(dialog, app, (0,)):
            raise AssertionError("scene webtoon page 0 did not finish decoding")
        pump(app, 0.03)
    # Pause any immersive auto-hide timer if exposed so audits see deterministic chrome.
    for timer_name in ("_immersive_timer", "_chrome_timer", "_hide_timer"):
        timer = getattr(dialog, timer_name, None)
        if timer is not None and hasattr(timer, "stop"):
            timer.stop()
    pump(app, 0.04)


def create_scene_dialog(
    env: Any,
    window: Any,
    app: QApplication,
    scene_name: str,
    *,
    initial_size: tuple[int, int] | None = None,
) -> tuple[QWidget, Any]:
    """Build, show and configure *scene_name*; return ``(dialog, cleanup)``."""
    scene = SCENE_REGISTRY[scene_name]
    assets = ensure_scene_assets(env)
    dialog: QWidget | None = None

    try:
        if scene.kind == "reader":
            from media_library.ui.reader_dialog import ReaderDialog

            dialog = ReaderDialog(env.context, assets.comic_path, parent=window)
            _prepare_reader(dialog, app, scene)
        elif scene.kind == "viewer":
            import media_library.ui.image_viewer as viewer_module

            dialog = viewer_module.ImageViewerDialog(
                env.context,
                None,
                assets.viewer_files,
                parent=window,
                title="Stage9 RV-36 看图器审计样本",
            )
            # Keep real showEvent screen-fit on Windows; pytest monkeypatches it offscreen.
            dialog.show()
            if initial_size is not None:
                dialog.resize(*initial_size)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                app.processEvents()
                if dialog._decode_inflight == 0 and dialog._canvas.has_image:
                    break
                time.sleep(0.005)
            pump(app, 0.03)
        elif scene.kind == "palette":
            from media_library.ui.command_palette import CommandPaletteDialog
            from media_library.ui.command_registry import CommandContext

            items = env.context.library.list_items()
            palette_context = CommandContext(
                item=items[0] if items else env.game_item,
                source="palette",
            )
            dialog = CommandPaletteDialog(
                window._commands,
                window._t,
                context=palette_context,
                parent=window,
            )
            dialog.show()
            pump(app, 0.03)
        elif scene.kind == "player":
            import media_library.ui.player_dialog as player_module

            with patch.object(player_module, "MpvEngine", _AuditMpvEngine):
                dialog = player_module.PlayerDialog(
                    env.context,
                    assets.player_item,
                    assets.player_files,
                    parent=window,
                    track_activity=False,
                )
            dialog.show()
            pump(app, 0.25)
            dialog._volume_slider.setValue(0)
            pump(app, 0.03)
        else:  # pragma: no cover - guarded by SCENE_REGISTRY
            raise ValueError(f"unknown scene kind {scene.kind}")

        if initial_size is not None:
            dialog.resize(*initial_size)
            pump(app, 0.03)
    except Exception:
        from PySide6.QtCore import QCoreApplication, QEvent

        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        pump(app, 0.02)
        raise

    def cleanup() -> None:
        from PySide6.QtCore import QCoreApplication, QEvent

        try:
            dialog.close()
        finally:
            dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        pump(app, 0.03)

    return dialog, cleanup


def audit_scene_sizes(
    app: QApplication,
    dialog: QWidget,
    sizes: tuple[tuple[int, int], ...],
    *,
    settle_ms: float = 35.0,
    audit_fn=None,
) -> list[tuple[tuple[int, int], list]]:
    """Resize *dialog* through *sizes* and run ``audit_layout`` on each actual size."""
    if audit_fn is None:
        from ui_layout_audit import audit_layout

        audit_fn = audit_layout
    results: list[tuple[tuple[int, int], list]] = []
    for width, height in sizes:
        dialog.resize(width, height)
        deadline = time.monotonic() + settle_ms / 1000.0
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.003)
        app.processEvents()
        actual = (dialog.width(), dialog.height())
        results.append((actual, list(audit_fn(dialog))))
    return results


def canvas_quadrant_pixel_findings(canvas: Any, page_index: int = 0) -> list[str]:
    """Check quadrants of a rendered ``ComicWebtoonCanvas`` inside target_rect."""
    from PySide6.QtGui import QImage

    if page_index not in canvas.loaded_indices():
        return [f"webtoon page {page_index} image not loaded on canvas"]
    target = canvas.target_rect(page_index)
    image = QImage(canvas.width(), canvas.height(), QImage.Format.Format_RGB32)
    canvas.render(image)
    if image.isNull():
        return ["webtoon canvas render() produced null image"]
    tl = target.topLeft()
    w, h = target.width(), target.height()
    if w < 40 or h < 40:
        return [f"target_rect({page_index}) too small for sampling: {target}"]
    samples = (
        (tl.x() + w * 0.25, tl.y() + h * 0.25, QUAD_RGB[0], "top-left"),
        (tl.x() + w * 0.75, tl.y() + h * 0.25, QUAD_RGB[1], "top-right"),
        (tl.x() + w * 0.25, tl.y() + h * 0.75, QUAD_RGB[2], "bottom-left"),
        (tl.x() + w * 0.75, tl.y() + h * 0.75, QUAD_RGB[3], "bottom-right"),
    )
    problems: list[str] = []
    for fx, fy, expected, label in samples:
        x = int(fx)
        y = int(fy)
        if x < 0 or y < 0 or x >= image.width() or y >= image.height():
            problems.append(
                f"{label} sample ({x},{y}) outside canvas {image.width()}x{image.height()}"
            )
            continue
        color = image.pixelColor(x, y)
        err = (
            abs(color.red() - expected[0])
            + abs(color.green() - expected[1])
            + abs(color.blue() - expected[2])
        )
        if err > 90:
            problems.append(
                f"{label} expected RGB{expected}, got ({color.red()}, {color.green()}, "
                f"{color.blue()}) at ({x},{y}) in target {target}"
            )
    return problems


def webtoon_quadrant_pixel_findings(dialog: Any, page_index: int = 0) -> list[str]:
    """Delegate ``canvas_quadrant_pixel_findings`` on the dialog's live Webtoon canvas."""
    return canvas_quadrant_pixel_findings(dialog._comic_webtoon_view.canvas, page_index)


def audit_scene_gate(app: QApplication, dialog: Any, scene_name: str) -> list[str]:
    """Run the shared RV-36 gate for *scene_name* on an already-prepared dialog.

    Combines ``audit_layout`` across every scene size with the Webtoon target
    rectangle pixel guard so both geometry and painted-page defects fail.
    """
    from ui_layout_audit import format_findings

    scene = SCENE_REGISTRY[scene_name]
    problems: list[str] = []
    for actual, findings in audit_scene_sizes(app, dialog, scene.sizes):
        if findings:
            label = f"{scene_name} [{actual[0]}x{actual[1]}]"
            problems.append(format_findings(label, findings))
    if scene.kind == "reader" and scene.webtoon:
        view = dialog._comic_webtoon_view
        # Anchor page 0 at the top of the viewport for deterministic sampling.
        view.scroll_to_page(0)
        audit_scene_sizes(app, dialog, (scene.sizes[0],))
        if wait_webtoon_pages_loaded(dialog, app, (0,)):
            pump(app, 0.04)
            pixel_problems = webtoon_quadrant_pixel_findings(dialog, 0)
            problems.extend(f"{scene_name} pixels: {item}" for item in pixel_problems)
        else:
            problems.append(f"{scene_name} page 0 not loaded")
        # Width-fit Webtoon must fit the wide quad page too, without horizontal overflow.
        if dialog._comic_fit != "width":
            problems.append(f"{scene_name} webtoon fit is {dialog._comic_fit!r}, expected 'width'")
        view.scroll_to_page(2)
        audit_scene_sizes(app, dialog, (scene.sizes[0],), settle_ms=60.0)
        if view.horizontalScrollBar().maximum() != 0:
            problems.append(
                f"{scene_name} webtoon horizontal overflow: "
                f"max={view.horizontalScrollBar().maximum()}"
            )
        if wait_webtoon_pages_loaded(dialog, app, (2,)):
            problems.extend(
                f"{scene_name} wide pixels: {item}"
                for item in webtoon_quadrant_pixel_findings(dialog, 2)
            )
        else:
            problems.append(f"{scene_name} wide quad page 2 not loaded")
        view.scroll_to_page(0)
        pump(app, 0.03)
    return problems


def apply_scene_theme(app: QApplication, env: Any, theme: str, language: str) -> None:
    """Apply app theme and translator language consistently for scene tests."""
    apply_app_style(app, theme, language)
    env.context.translator.set_language(language)
