"""In-app image viewer for top-level image items and image folders."""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageOps
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QImage,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..errors import sanitize_error_detail
from ..image_decode import open_image_bounded
from ..image_plugins import register_image_plugins
from ..media_files import MediaFile
from .dialog_base import CenteredDialog, fit_dialog_to_screen
from .endfield_polish import polish_endfield, set_text_tone
from .features.common.decode_runtime import decode_pool
from .features.common.error_presenter import ErrorPresenter, ErrorScope
from .image_canvas import ImageViewCanvas
from .paint_kit import cut_path, elide_middle, ui_font, widget_token
from .viewer_icons import (
    ICON_CHEVRON_LEFT,
    ICON_CHEVRON_RIGHT,
    ICON_CLOSE,
    ICON_EXIT_FULLSCREEN,
    ICON_FIT,
    ICON_FULLSCREEN,
    ICON_ZOOM_IN,
    ICON_ZOOM_OUT,
    ViewerIconButton,
)

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


def load_qimage(path: Path) -> QImage:
    """Decode an image with Pillow (EXIF orientation handled) into a QImage."""
    register_image_plugins()
    with open_image_bounded(path) as source_image:
        image = ImageOps.exif_transpose(source_image)
        image.load()
        rgba = image.convert("RGBA")
        width, height = rgba.size
        data = rgba.tobytes("raw", "RGBA")
        return QImage(
            data,
            width,
            height,
            width * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()


def load_qimage_preview(path: Path, max_side: int = 1600) -> QImage:
    """Decode a fast bounded preview for very large images (worker thread)."""
    register_image_plugins()
    with open_image_bounded(path) as source_image:
        image = ImageOps.exif_transpose(source_image)
        image.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
        rgba = image.convert("RGBA")
        width, height = rgba.size
        data = rgba.tobytes("raw", "RGBA")
        return QImage(
            data,
            width,
            height,
            width * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()


class _DecodeToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


class _ImageDecodeBridge(QObject):
    finished = Signal(object)


class _ImageDecodeTask(QRunnable):
    """Load / preview-decode one image outside the GUI thread."""

    def __init__(
        self,
        *,
        generation: int,
        purpose: str,
        path: Path,
        bridge: _ImageDecodeBridge,
        token: _DecodeToken,
        preview: bool = False,
    ) -> None:
        super().__init__()
        self._generation = generation
        self._purpose = purpose
        self._path = Path(path)
        self._bridge = bridge
        self._token = token
        self._preview = preview

    def _emit(self, kind: str, image: QImage | None, error: str, final: bool) -> None:
        try:
            self._bridge.finished.emit(
                (
                    kind,
                    self._generation,
                    self._purpose,
                    self._path,
                    image,
                    error,
                    final,
                )
            )
        except RuntimeError:
            pass

    def run(self) -> None:  # QRunnable override
        if self._token.cancelled:
            self._emit(self._purpose, None, "", True)
            return
        if self._preview:
            try:
                preview_image = load_qimage_preview(self._path)
            except Exception:
                preview_image = None
            if self._token.cancelled:
                self._emit(self._purpose, None, "", True)
                return
            if preview_image is not None and not preview_image.isNull():
                self._emit("preview", preview_image, "", False)
        try:
            image = load_qimage(self._path)
            if image is None or image.isNull():
                raise ValueError("decoded image is empty")
        except Exception as exc:  # reported to the viewer UI
            error = sanitize_error_detail(str(exc)) or type(exc).__name__
            self._emit(self._purpose, None, error, True)
            return
        if self._token.cancelled:
            self._emit(self._purpose, None, "", True)
            return
        self._emit(self._purpose, image, "", True)


class _OverlayPanel(QWidget):
    """Cut-corner plaque that keeps overlay labels legible over any image."""

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = cut_path(rect, 7.0, corner="bottom-right")
        painter.fillPath(path, widget_token(self, "panel"))
        painter.setPen(widget_token(self, "rule"))
        painter.drawPath(path)
        painter.end()


class _BottomBar(QWidget):
    """Solid dock below the image stage so zoom controls never cover the image."""

    HEIGHT = 58

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("imageBottomBar")
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), widget_token(self, "panel"))
        painter.setPen(widget_token(self, "rule"))
        painter.drawLine(QPointF(0, 0.5), QPointF(self.width(), 0.5))
        painter.end()


class ImageViewerDialog(CenteredDialog):
    """View images in-app; this dialog never records playback time."""

    CACHE_LIMIT = 5
    CACHE_BYTE_LIMIT = 192 * 1024 * 1024
    PREVIEW_THRESHOLD_BYTES = 4 * 1024 * 1024
    CHROME_HIDE_MS = 2500
    OVERLAY_MARGIN = 16

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem | None,
        files: Sequence[MediaFile],
        parent: QWidget | None = None,
        *,
        title: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._title = title or (item.effective_title if item is not None else "")
        self._files = list(files)
        self._t = context.translator.tr
        self._index = 0
        self._last_error: str | None = None
        self._shut_down = False
        self._image_cache: dict[Path, QImage] = {}
        self._image_errors: dict[Path, str] = {}
        self._cache_bytes = 0
        self._decode_generation = 0
        self._decode_token: _DecodeToken | None = None
        self._decode_inflight = 0
        self._decode_pool = decode_pool("image_view", max_threads=1)
        self._decode_bridge = _ImageDecodeBridge(self)
        self._decode_bridge.finished.connect(self._on_decode_finished)
        self._prefetch_scheduled_for: Path | None = None
        self._fullscreen = False
        self._state_before_fullscreen = Qt.WindowState.WindowNoState
        self._shortcuts: list[QShortcut] = []
        self.setObjectName("imageDialog")
        self.setWindowTitle(self._t("image.window_title", title=self._title))
        self.setModal(True)
        self.setMinimumSize(640, 420)
        self.resize(1120, 760)
        self._build_ui()
        self.register_cleanup(self._shutdown, name="image_viewer.shutdown")
        polish_endfield(self)
        self._zoom_label.setFont(ui_font(13, 400))
        set_text_tone(self._zoom_label, "muted")
        if self._files:
            self._load_current()
        else:
            self._canvas.set_message(self._t("player.no_media_message"))
            self._update_navigation()
        self._center_on_parent(parent)
        fit_dialog_to_screen(self)

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def image_count(self) -> int:
        return len(self._files)

    @property
    def zoom_factor(self) -> float:
        return self._canvas.zoom

    @property
    def fullscreen(self) -> bool:
        return self._fullscreen

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)
        self._position_overlays()

    def _build_ui(self) -> None:
        t = self._t
        self._chrome_visible = True
        self._display_name = ""
        self._display_path = ""
        self._name_width_limit = 440
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        self._root = root
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._stage = QWidget(root)
        self._stage.setObjectName("imageStage")
        layout.addWidget(self._stage, 1)
        self._stage.installEventFilter(self)
        stage_layout = QVBoxLayout(self._stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)
        self._canvas = ImageViewCanvas(self._stage)
        stage_layout.addWidget(self._canvas)

        self._info_plaque = _OverlayPanel(self._stage)
        info_layout = QHBoxLayout(self._info_plaque)
        info_layout.setContentsMargins(12, 4, 12, 4)
        info_layout.setSpacing(8)
        self._name_label = QLabel("", self._info_plaque)
        self._name_label.setObjectName("imageName")
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        info_layout.addWidget(self._name_label)
        self._counter_label = QLabel("", self._info_plaque)
        self._counter_label.setObjectName("imageCounter")
        self._counter_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info_layout.addWidget(self._counter_label)

        self._prev_button = ViewerIconButton(
            ICON_CHEVRON_LEFT,
            t("image.prev"),
            self._stage,
            width=44,
            height=64,
        )
        self._prev_button.clicked.connect(lambda: self._go(-1))
        self._next_button = ViewerIconButton(
            ICON_CHEVRON_RIGHT,
            t("image.next"),
            self._stage,
            width=44,
            height=64,
        )
        self._next_button.clicked.connect(lambda: self._go(1))

        self._top_actions = QWidget(self._stage)
        top_layout = QHBoxLayout(self._top_actions)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(8)
        self._fullscreen_button = ViewerIconButton(
            ICON_FULLSCREEN, t("image.fullscreen"), self._top_actions
        )
        self._fullscreen_button.clicked.connect(self.toggle_fullscreen)
        self._close_button = ViewerIconButton(ICON_CLOSE, t("image.close"), self._top_actions)
        self._close_button.clicked.connect(self.close)
        top_layout.addWidget(self._fullscreen_button)
        top_layout.addWidget(self._close_button)

        self._bottom_bar = _BottomBar(root)
        bottom_layout = QHBoxLayout(self._bottom_bar)
        bottom_layout.setContentsMargins(16, 8, 16, 8)
        bottom_layout.setSpacing(8)
        bottom_layout.addStretch(1)
        self._zoom_out_button = ViewerIconButton(
            ICON_ZOOM_OUT, t("image.zoom_out"), self._bottom_bar
        )
        self._zoom_out_button.clicked.connect(self.zoom_out)
        bottom_layout.addWidget(self._zoom_out_button)
        self._zoom_label = QLabel("—", self._bottom_bar)
        self._zoom_label.setObjectName("imageZoom")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setMinimumWidth(104)
        bottom_layout.addWidget(self._zoom_label)
        self._zoom_in_button = ViewerIconButton(ICON_ZOOM_IN, t("image.zoom_in"), self._bottom_bar)
        self._zoom_in_button.clicked.connect(self.zoom_in)
        bottom_layout.addWidget(self._zoom_in_button)
        self._fit_button = ViewerIconButton(
            ICON_FIT,
            t("image.fit"),
            self._bottom_bar,
            tooltip=t("image.fit_tooltip"),
        )
        self._fit_button.clicked.connect(self.zoom_to_fit)
        bottom_layout.addWidget(self._fit_button)
        self._actual_size_button = ViewerIconButton(
            None,
            t("image.actual_size"),
            self._bottom_bar,
            tooltip=t("image.actual_size_tooltip"),
            drawn_label=t("image.actual_size"),
        )
        self._actual_size_button.clicked.connect(self.zoom_to_actual_size)
        bottom_layout.addWidget(self._actual_size_button)
        bottom_layout.addStretch(1)
        layout.addWidget(self._bottom_bar, 0)

        self._overlays = (
            self._info_plaque,
            self._prev_button,
            self._next_button,
            self._top_actions,
        )
        for chrome_root in (*self._overlays, self._bottom_bar):
            for chrome_widget in (chrome_root, *chrome_root.findChildren(QWidget)):
                chrome_widget.installEventFilter(self)
        self.setAccessibleDescription(t("image.hint"))
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(self.CHROME_HIDE_MS)
        self._hide_timer.timeout.connect(self._hide_fullscreen_chrome)

        self._canvas.zoom_changed.connect(self._on_zoom_changed)
        self._canvas.fullscreen_requested.connect(self.toggle_fullscreen)
        self._canvas.pointer_moved.connect(self._on_pointer_moved)
        self._install_shortcuts()
        self._position_overlays()

    # ------------------------------------------------------------------ overlay layout
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if watched is getattr(self, "_stage", None) and event.type() == QEvent.Type.Resize:
            self._position_overlays()
        elif self._fullscreen and event.type() in (
            QEvent.Type.Enter,
            QEvent.Type.MouseMove,
            QEvent.Type.HoverMove,
        ):
            self._reveal_controls()
        return super().eventFilter(watched, event)

    def _position_overlays(self) -> None:
        if not hasattr(self, "_stage") or not hasattr(self, "_top_actions"):
            return
        width = self._stage.width()
        height = self._stage.height()
        if width <= 0 or height <= 0:
            return
        self._top_actions.adjustSize()
        top_width = self._top_actions.width()
        self._top_actions.move(
            max(12, width - self.OVERLAY_MARGIN - top_width), self.OVERLAY_MARGIN
        )
        counter_width = max(36, self._counter_label.sizeHint().width())
        max_plaque = max(160, width - self.OVERLAY_MARGIN * 2 - top_width - 12)
        self._name_width_limit = min(440, max(120, max_plaque - 24 - 10 - counter_width))
        self._update_name_label()
        self._info_plaque.adjustSize()
        self._info_plaque.move(self.OVERLAY_MARGIN, self.OVERLAY_MARGIN)
        self._prev_button.move(
            self.OVERLAY_MARGIN,
            max(self.OVERLAY_MARGIN, (height - self._prev_button.height()) // 2),
        )
        self._next_button.move(
            max(self.OVERLAY_MARGIN, width - self.OVERLAY_MARGIN - self._next_button.width()),
            max(self.OVERLAY_MARGIN, (height - self._next_button.height()) // 2),
        )
        for widget in self._overlays:
            widget.raise_()

    def current_name_text(self) -> str:
        """Public visible name of the image currently shown in the viewer."""
        return self._name_label.text()

    def _update_name_label(self) -> None:
        if not hasattr(self, "_name_label"):
            return
        if not self._display_name:
            self._name_label.setText("")
            self._name_label.setToolTip("")
            return
        self._name_label.setText(
            elide_middle(
                self._display_name, self._name_label.font(), max(80, self._name_width_limit)
            )
        )
        self._name_label.setToolTip(self._display_path)

    def _apply_chrome_visibility(self) -> None:
        visible = self._chrome_visible
        for widget in (self._info_plaque, self._top_actions, self._bottom_bar):
            widget.setVisible(visible)
        # Keep the side arrows discoverable even for a single image (disabled),
        # so the viewer always explains how folder navigation works.
        show_arrows = visible and bool(self._files)
        self._prev_button.setVisible(show_arrows)
        self._next_button.setVisible(show_arrows)

    def _set_chrome_visible(self, visible: bool) -> None:
        self._chrome_visible = visible
        self._apply_chrome_visibility()
        if visible:
            for widget in self._overlays:
                widget.raise_()

    def _on_pointer_moved(self) -> None:
        if self._fullscreen:
            self._reveal_controls()

    def _reveal_controls(self) -> None:
        if not self._chrome_visible:
            self._set_chrome_visible(True)
        if self._fullscreen:
            self._hide_timer.start()

    def _hide_fullscreen_chrome(self) -> None:
        if self._fullscreen:
            self._set_chrome_visible(False)

    def _install_shortcuts(self) -> None:
        bindings: list[tuple[str, object]] = [
            ("Ctrl+=", self.zoom_in),
            ("Ctrl++", self.zoom_in),
            ("Ctrl+Shift+=", self.zoom_in),
            ("Ctrl+Shift++", self.zoom_in),
            ("Ctrl+-", self.zoom_out),
            ("Ctrl+0", self.zoom_to_fit),
            ("Ctrl+1", self.zoom_to_actual_size),
            ("F11", self.toggle_fullscreen),
            ("Left", lambda: self._go(-1)),
            ("Right", lambda: self._go(1)),
            ("Home", lambda: self._go_to(0)),
            ("End", lambda: self._go_to(len(self._files) - 1)),
            ("PgUp", lambda: self._go(-1)),
            ("PgDown", lambda: self._go(1)),
        ]
        for sequence, slot in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    # ------------------------------------------------------------------ cache / loading
    def _store_image(self, path: Path, image: QImage) -> None:
        old = self._image_cache.pop(path, None)
        if old is not None:
            self._cache_bytes = max(0, self._cache_bytes - int(old.sizeInBytes()))
        size_bytes = int(image.sizeInBytes())
        if size_bytes > self.CACHE_BYTE_LIMIT:
            return
        self._image_cache[path] = image
        self._cache_bytes += size_bytes
        while self._image_cache and (
            len(self._image_cache) > self.CACHE_LIMIT or self._cache_bytes > self.CACHE_BYTE_LIMIT
        ):
            oldest, oldest_image = next(iter(self._image_cache.items()))
            del self._image_cache[oldest]
            self._cache_bytes = max(0, self._cache_bytes - int(oldest_image.sizeInBytes()))

    def _cancel_decode(self) -> None:
        self._decode_generation += 1
        if self._decode_token is not None:
            self._decode_token.cancel()
            self._decode_token = None
        self._prefetch_scheduled_for = None

    def _start_decode(
        self,
        path: Path,
        *,
        purpose: str,
        generation: int,
        token: _DecodeToken,
        preview: bool = False,
    ) -> None:
        self._decode_inflight += 1
        self._decode_pool.start(
            _ImageDecodeTask(
                generation=generation,
                purpose=purpose,
                path=path,
                bridge=self._decode_bridge,
                token=token,
                preview=preview,
            )
        )

    def _prefetch_one(self) -> None:
        if len(self._files) <= 1:
            return
        forward = self._index + 1
        backward = self._index - 1
        if 0 <= forward < len(self._files):
            neighbour_index = forward
        elif 0 <= backward < len(self._files):
            neighbour_index = backward
        else:
            return
        path = self._files[neighbour_index].path
        if (
            path in self._image_cache
            or path in self._image_errors
            or path in (self._prefetch_scheduled_for, self._files[self._index].path)
        ):
            return
        token = self._decode_token
        if token is None or token.cancelled:
            return
        self._prefetch_scheduled_for = path
        self._start_decode(
            path,
            purpose="prefetch",
            generation=self._decode_generation,
            token=token,
        )

    def _set_load_error(self, media: MediaFile, detail: str) -> None:
        presentation = ErrorPresenter(self._t).present(
            detail,
            scope=ErrorScope.INLINE,
            target=self._canvas.set_message,
            message_key="image.load_error",
            message_params={"name": Path(media.relative_path).name},
        )
        self._last_error = presentation.detail

    def _on_decode_finished(self, payload: object) -> None:
        if self._shut_down or not isinstance(payload, tuple) or len(payload) != 7:
            return
        kind, generation, purpose, path, image, error, final = payload
        if final:
            self._decode_inflight = max(0, self._decode_inflight - 1)
        if purpose == "prefetch":
            if self._prefetch_scheduled_for == path:
                self._prefetch_scheduled_for = None
        if generation != self._decode_generation:
            return
        token = self._decode_token
        if token is None or token.cancelled:
            return
        if not isinstance(path, Path) or not (0 <= self._index < len(self._files)):
            return
        current_media = self._files[self._index]
        if kind == "preview":
            if path == current_media.path and isinstance(image, QImage) and not image.isNull():
                self._canvas.set_image(image)
                self._last_error = None
            return
        if error:
            sanitized = sanitize_error_detail(str(error)) or "decode failed"
            self._image_errors[path] = sanitized
            if purpose == "current":
                logger.warning("Could not display image %s: %s", path, sanitized)
                self._set_load_error(current_media, sanitized)
                self._prefetch_one()
            return
        if not isinstance(image, QImage) or image.isNull():
            return
        if purpose == "prefetch" and path != current_media.path:
            self._store_image(path, image)
            return
        if purpose == "current" and path == current_media.path:
            self._store_image(path, image)
            self._canvas.set_image(image)
            self._last_error = None
            self._prefetch_one()

    def _load_current(self) -> None:
        if self._shut_down:
            return
        media = self._files[self._index]
        path = media.path
        self._cancel_decode()
        self._decode_generation += 1
        generation = self._decode_generation
        token = _DecodeToken()
        self._decode_token = token
        # CJK-aware middle elision: Qt's elidedText under-reports CJK widths
        # with the Saira-first font stack; the overlay plaque also caps its
        # own width so it can never run under the top-right window actions.
        self._display_name = media.relative_path
        self._display_path = str(media.path)
        counter_text = self._t("image.counter", index=self._index + 1, count=len(self._files))
        self._counter_label.setText(counter_text)
        self._position_overlays()
        self._update_navigation()
        if path in self._image_errors:
            self._set_load_error(media, self._image_errors[path])
            self._prefetch_one()
            return
        image = self._image_cache.get(path)
        if image is not None:
            self._store_image(path, image)
            self._canvas.set_image(image)
            self._last_error = None
            self._prefetch_one()
            return
        self._canvas.set_message(self._t("image.loading"))
        try:
            file_size = path.stat().st_size
        except OSError:
            file_size = 0
        self._start_decode(
            path,
            purpose="current",
            generation=generation,
            token=token,
            preview=file_size >= self.PREVIEW_THRESHOLD_BYTES,
        )

    # ------------------------------------------------------------------ navigation
    def _go(self, delta: int) -> None:
        self._reveal_controls()
        count = len(self._files)
        if count <= 1 or delta == 0:
            return
        target = self._index + delta
        if target < 0 or target >= count:
            return
        self._go_to(target)

    def _go_to(self, index: int) -> None:
        self._reveal_controls()
        if 0 <= index < len(self._files) and index != self._index:
            self._index = index
            self._load_current()

    def _update_navigation(self) -> None:
        count = len(self._files)
        self._prev_button.setEnabled(self._index > 0)
        self._next_button.setEnabled(self._index < count - 1)
        self._apply_chrome_visibility()

    # ------------------------------------------------------------------ zoom / fullscreen
    def _on_zoom_changed(self) -> None:
        has_image = self._canvas.has_image
        for button in (
            self._zoom_out_button,
            self._zoom_in_button,
            self._fit_button,
            self._actual_size_button,
        ):
            button.setEnabled(has_image)
        if not has_image:
            self._zoom_label.setText("—")
        elif self._canvas.fit_mode:
            self._zoom_label.setText(
                self._t("image.zoom_fit_value", percent=self._canvas.zoom_percent)
            )
        else:
            self._zoom_label.setText(self._t("image.zoom_value", percent=self._canvas.zoom_percent))

    def zoom_in(self) -> None:
        self._reveal_controls()
        self._canvas.zoom_in()

    def zoom_out(self) -> None:
        self._reveal_controls()
        self._canvas.zoom_out()

    def zoom_to_fit(self) -> None:
        self._reveal_controls()
        self._canvas.set_fit()

    def zoom_to_actual_size(self) -> None:
        self._reveal_controls()
        self._canvas.set_actual_size()

    def toggle_fullscreen(self) -> None:
        self._set_fullscreen(not self._fullscreen)

    def _set_fullscreen(self, enabled: bool) -> None:
        if enabled == self._fullscreen:
            return
        if enabled:
            self._state_before_fullscreen = self.windowState()
            self._fullscreen = True
            self.showFullScreen()
            self._hide_timer.stop()
            self._set_chrome_visible(True)
            self._hide_timer.start()
        else:
            self._fullscreen = False
            self._hide_timer.stop()
            self.showNormal()
            if self._state_before_fullscreen & Qt.WindowState.WindowMaximized:
                self.showMaximized()
            self._set_chrome_visible(True)
        self._update_fullscreen_button()
        self._position_overlays()

    def _update_fullscreen_button(self) -> None:
        text = self._t("image.exit_fullscreen" if self._fullscreen else "image.fullscreen")
        icon = ICON_EXIT_FULLSCREEN if self._fullscreen else ICON_FULLSCREEN
        self._fullscreen_button.set_content(icon, text, text)

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_fullscreen_button"):
            actual = self.isFullScreen()
            if actual != self._fullscreen:
                # The window manager left fullscreen without going through us.
                self._fullscreen = actual
                self._update_fullscreen_button()
                self._hide_timer.stop()
                self._set_chrome_visible(True)

    # ------------------------------------------------------------------ keyboard
    def keyPressEvent(self, event: QKeyEvent) -> None:  # Qt override
        self._reveal_controls()
        if event.key() == Qt.Key.Key_Escape and self._fullscreen:
            self._set_fullscreen(False)
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ window
    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._hide_timer.stop()
        self._cancel_decode()
        self._decode_inflight = 0
        try:
            self._decode_bridge.finished.disconnect(self._on_decode_finished)
        except RuntimeError, TypeError:
            pass
        self._image_cache.clear()
        self._image_errors.clear()
        self._cache_bytes = 0
        self._canvas.set_message("")
