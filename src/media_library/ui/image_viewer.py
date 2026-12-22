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
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..image_plugins import register_image_plugins
from ..media_files import MediaFile
from .dialog_base import CenteredDialog, fit_dialog_to_screen
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .paint_kit import elide_middle, ui_font

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


def load_qimage(path: Path) -> QImage:
    """Decode an image with Pillow (EXIF orientation handled) into a QImage."""
    register_image_plugins()
    with Image.open(path) as source_image:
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
    with Image.open(path) as source_image:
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

    def run(self) -> None:  # noqa: D401 - QRunnable override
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
        except Exception as exc:  # noqa: BLE001 - reported to the viewer UI
            error = str(exc)
            self._emit(self._purpose, None, error, True)
            return
        if self._token.cancelled:
            self._emit(self._purpose, None, "", True)
            return
        self._emit(self._purpose, image, "", True)


class _ImageCanvas(QLabel):
    """Zoomable image surface that fits, shows 100%, or pans a manual zoom.

    The image is painted directly instead of being rescaled into a QLabel
    pixmap, so an enlarged image can be dragged around while its edges always
    stay inside the widget.  The offset is the displacement from the centered
    position: ``(0, 0)`` means centered both horizontally and vertically.
    """

    FIT_PADDING = 12
    MIN_ZOOM = 0.05
    MAX_ZOOM = 8.0
    ZOOM_STEP = 1.25

    zoom_changed = Signal()
    fullscreen_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source: QPixmap | None = None
        self._image_size = QSize()
        self._zoom = 0.0
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._drag_start = QPointF()
        self._drag_offset = QPointF()
        self._wheel_remainder = 0
        self.setObjectName("imageCanvas")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(560, 380)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------------ state
    @property
    def has_image(self) -> bool:
        return self._source is not None and not self._source.isNull()

    @property
    def zoom(self) -> float:
        """Current scale factor (image pixel -> widget pixel)."""
        return self._zoom if self.has_image else 0.0

    @property
    def zoom_percent(self) -> int:
        return max(1, round(self.zoom * 100)) if self.has_image else 0

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    @property
    def offset(self) -> QPointF:
        return QPointF(self._offset)

    @property
    def can_pan(self) -> bool:
        if not self.has_image:
            return False
        return (
            self._image_size.width() * self._zoom > self.width() + 0.5
            or self._image_size.height() * self._zoom > self.height() + 0.5
        )

    def set_image(self, image: QImage) -> None:
        self._source = QPixmap.fromImage(image)
        self._image_size = image.size()
        self._dragging = False
        self._wheel_remainder = 0
        self.setText("")
        self.set_fit()

    def set_message(self, text: str) -> None:
        self._source = None
        self._image_size = QSize()
        self._zoom = 0.0
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._wheel_remainder = 0
        self.unsetCursor()
        self.setText(text)
        self.zoom_changed.emit()
        self.update()

    # ------------------------------------------------------------------ zoom
    def _fit_zoom(self) -> float:
        if self._image_size.isEmpty():
            return 0.0
        available_w = max(1, self.width() - 2 * self.FIT_PADDING)
        available_h = max(1, self.height() - 2 * self.FIT_PADDING)
        return min(
            available_w / self._image_size.width(),
            available_h / self._image_size.height(),
        )

    def _min_zoom(self) -> float:
        return min(self.MIN_ZOOM, self._fit_zoom())

    def _max_zoom(self) -> float:
        return max(self.MAX_ZOOM, self._fit_zoom())

    def _clamp_zoom(self, value: float) -> float:
        return max(self._min_zoom(), min(self._max_zoom(), value))

    def set_fit(self) -> None:
        """Fit the image inside the canvas, centered: the reset action."""
        self._fit_mode = True
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._zoom = self._fit_zoom() if self.has_image else 0.0
        self._update_cursor()
        self.zoom_changed.emit()
        self.update()

    def set_actual_size(self) -> None:
        """Show the image at 100%, centered in the canvas."""
        if not self.has_image:
            return
        self._fit_mode = False
        self._zoom = self._clamp_zoom(1.0)
        self._offset = QPointF(0.0, 0.0)
        self._dragging = False
        self._update_cursor()
        self.zoom_changed.emit()
        self.update()

    def zoom_in(self) -> None:
        self._zoom_by(self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._zoom_by(1.0 / self.ZOOM_STEP)

    def _zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        if not self.has_image:
            return
        self._zoom_to(self._zoom * factor, anchor=anchor)

    def _zoom_to(self, target: float, anchor: QPointF | None = None) -> None:
        if not self.has_image:
            return
        current = self._zoom
        new_zoom = self._clamp_zoom(target)
        if abs(new_zoom - current) < 1e-9:
            return
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        # Keep the image point under the anchor fixed while zooming.
        origin_x = (self.width() - self._image_size.width() * current) / 2 + self._offset.x()
        origin_y = (self.height() - self._image_size.height() * current) / 2 + self._offset.y()
        image_x = (anchor.x() - origin_x) / current
        image_y = (anchor.y() - origin_y) / current
        self._fit_mode = False
        self._zoom = new_zoom
        new_origin_x = anchor.x() - image_x * new_zoom
        new_origin_y = anchor.y() - image_y * new_zoom
        self._offset = QPointF(
            new_origin_x - (self.width() - self._image_size.width() * new_zoom) / 2,
            new_origin_y - (self.height() - self._image_size.height() * new_zoom) / 2,
        )
        self._clamp_offset()
        self._dragging = False
        self._update_cursor()
        self.zoom_changed.emit()
        self.update()

    def _clamp_offset(self) -> None:
        if not self.has_image:
            self._offset = QPointF(0.0, 0.0)
            return
        limit_x = max(0.0, (self._image_size.width() * self._zoom - self.width()) / 2)
        limit_y = max(0.0, (self._image_size.height() * self._zoom - self.height()) / 2)
        self._offset = QPointF(
            min(max(self._offset.x(), -limit_x), limit_x),
            min(max(self._offset.y(), -limit_y), limit_y),
        )

    def _update_cursor(self) -> None:
        if not self.can_pan:
            self.unsetCursor()
        elif self._dragging:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    # ------------------------------------------------------------------ events
    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if not self.has_image:
            return
        if self._fit_mode:
            new_zoom = self._fit_zoom()
            changed = abs(new_zoom - self._zoom) > 1e-9
            self._zoom = new_zoom
            self._offset = QPointF(0.0, 0.0)
            if changed:
                self.zoom_changed.emit()
        else:
            self._clamp_offset()
        self._update_cursor()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        source = self._source
        if source is None or source.isNull():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        width = self._image_size.width() * self._zoom
        height = self._image_size.height() * self._zoom
        left = (self.width() - width) / 2 + self._offset.x()
        top = (self.height() - height) / 2 + self._offset.y()
        painter.drawPixmap(
            QRectF(left, top, width, height),
            source,
            QRectF(source.rect()),
        )
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.can_pan:
            self._dragging = True
            self._drag_start = event.position()
            self._drag_offset = QPointF(self._offset)
            self._update_cursor()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.position() - self._drag_start
            self._offset = QPointF(
                self._drag_offset.x() + delta.x(),
                self._drag_offset.y() + delta.y(),
            )
            self._clamp_offset()
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._update_cursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._update_cursor()
            self.fullscreen_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        if (
            self.has_image
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
            and event.angleDelta().y() != 0
        ):
            self._wheel_remainder += event.angleDelta().y()
            steps = int(self._wheel_remainder / 120)
            if steps:
                self._wheel_remainder -= steps * 120
                self._zoom_by(self.ZOOM_STEP**steps, anchor=event.position())
            event.accept()
            return
        super().wheelEvent(event)


class ImageViewerDialog(CenteredDialog):
    """View images in-app; this dialog never records playback time."""

    CACHE_LIMIT = 5
    CACHE_BYTE_LIMIT = 192 * 1024 * 1024
    PREVIEW_THRESHOLD_BYTES = 4 * 1024 * 1024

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
        self._decode_pool = QThreadPool(self)
        self._decode_pool.setMaxThreadCount(1)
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

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 24)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 0)
        layout.setSpacing(0)

        self._header_counter_label = QLabel("", root)
        self._header_counter_label.setObjectName("imageHeaderCounter")
        self._header_counter_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._close_button = self._button(t("image.close"), root)
        self._close_button.clicked.connect(self.close)
        side = QWidget(root)
        side_layout = QHBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(12)
        side_layout.addWidget(self._header_counter_label)
        side_layout.addWidget(self._close_button)
        self._header = DialogHeader(
            root,
            eyebrow=t("image.badge"),
            title=self._title,
            trailing=side,
        )
        self._header.add_to(layout)
        layout.addSpacing(12)

        self._canvas = _ImageCanvas(root)
        layout.addWidget(self._canvas, 1)
        layout.addSpacing(12)

        self._build_tools(root, layout)
        layout.addSpacing(12)

        self._hint_label = QLabel(t("image.hint"), root)
        self._hint_label.setObjectName("hintLabel")
        self._hint_label.setWordWrap(True)
        layout.addWidget(self._hint_label)
        layout.addSpacing(12)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._prev_button = self._button(t("image.prev"), root)
        self._prev_button.clicked.connect(lambda: self._go(-1))
        self._next_button = self._button(t("image.next"), root)
        self._next_button.clicked.connect(lambda: self._go(1))
        footer.addWidget(self._prev_button)
        footer.addWidget(self._next_button)
        footer.addStretch(1)
        self._name_label = QLabel("", root)
        self._name_label.setObjectName("imageName")
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.addWidget(self._name_label)
        footer.addStretch(1)
        self._counter_label = QLabel("", root)
        self._counter_label.setObjectName("imageCounter")
        self._counter_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        footer.addWidget(self._counter_label)
        layout.addLayout(footer)
        self._wrap_label = QLabel("", root)
        self._wrap_label.setObjectName("imageWrapHint")
        self._wrap_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._wrap_label.setVisible(False)
        layout.addWidget(self._wrap_label)

        self._canvas.zoom_changed.connect(self._on_zoom_changed)
        self._canvas.fullscreen_requested.connect(self.toggle_fullscreen)
        self._install_shortcuts()

    def _button(self, text: str, parent: QWidget) -> QPushButton:
        button = QPushButton(text, parent)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _build_tools(self, root: QWidget, layout: QVBoxLayout) -> None:
        t = self._t
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._zoom_out_button = self._button(t("image.zoom_out"), root)
        self._zoom_out_button.setToolTip(t("image.zoom_out"))
        self._zoom_out_button.clicked.connect(self.zoom_out)
        toolbar.addWidget(self._zoom_out_button)
        self._zoom_label = QLabel("—", root)
        self._zoom_label.setObjectName("imageZoom")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setMinimumWidth(104)
        toolbar.addWidget(self._zoom_label)
        self._zoom_in_button = self._button(t("image.zoom_in"), root)
        self._zoom_in_button.setToolTip(t("image.zoom_in"))
        self._zoom_in_button.clicked.connect(self.zoom_in)
        toolbar.addWidget(self._zoom_in_button)
        self._fit_button = self._button(t("image.fit"), root)
        self._fit_button.setToolTip(t("image.fit_tooltip"))
        self._fit_button.clicked.connect(self.zoom_to_fit)
        toolbar.addWidget(self._fit_button)
        self._actual_size_button = self._button(t("image.actual_size"), root)
        self._actual_size_button.setToolTip(t("image.actual_size_tooltip"))
        self._actual_size_button.clicked.connect(self.zoom_to_actual_size)
        toolbar.addWidget(self._actual_size_button)
        toolbar.addStretch(1)
        self._fullscreen_button = self._button(t("image.fullscreen"), root)
        self._fullscreen_button.setToolTip(t("image.fullscreen"))
        self._fullscreen_button.clicked.connect(self.toggle_fullscreen)
        toolbar.addWidget(self._fullscreen_button)
        layout.addLayout(toolbar)

    def _install_shortcuts(self) -> None:
        bindings: list[tuple[str, object]] = [
            ("Ctrl+=", self.zoom_in),
            ("Ctrl++", self.zoom_in),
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
        self._decode_pool.clear()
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
        self._last_error = detail
        self._canvas.set_message(self._t("image.load_error", name=Path(media.relative_path).name))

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
            self._image_errors[path] = str(error)
            if purpose == "current":
                logger.warning("Could not display image %s: %s", path, error)
                self._set_load_error(current_media, str(error))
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
        # with the Saira-first font stack and would overflow the footer.
        elided = elide_middle(media.relative_path, self._name_label.font(), 440)
        self._name_label.setText(elided)
        self._name_label.setToolTip(str(media.path))
        counter_text = self._t("image.counter", index=self._index + 1, count=len(self._files))
        self._counter_label.setText(counter_text)
        self._header_counter_label.setText(counter_text)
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
        count = len(self._files)
        if count <= 1 or delta == 0:
            return
        target = self._index + delta
        wrapped = False
        if target < 0:
            target = count - 1
            wrapped = True
        elif target >= count:
            target = 0
            wrapped = True
        if wrapped:
            self._show_wrap_hint()
        self._go_to(target)

    def _show_wrap_hint(self) -> None:
        self._wrap_label.setText(self._t("image.wrap_hint"))
        self._wrap_label.setVisible(True)
        QTimer.singleShot(1800, self._clear_wrap_hint)

    def _clear_wrap_hint(self) -> None:
        self._wrap_label.setText("")
        self._wrap_label.setVisible(False)

    def _go_to(self, index: int) -> None:
        if 0 <= index < len(self._files) and index != self._index:
            self._index = index
            self._load_current()

    def _update_navigation(self) -> None:
        has_multiple = len(self._files) > 1
        self._prev_button.setEnabled(has_multiple)
        self._next_button.setEnabled(has_multiple)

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
        self._canvas.zoom_in()

    def zoom_out(self) -> None:
        self._canvas.zoom_out()

    def zoom_to_fit(self) -> None:
        self._canvas.set_fit()

    def zoom_to_actual_size(self) -> None:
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
        else:
            self._fullscreen = False
            self.showNormal()
            if self._state_before_fullscreen & Qt.WindowState.WindowMaximized:
                self.showMaximized()
        self._update_fullscreen_button()

    def _update_fullscreen_button(self) -> None:
        text = self._t("image.exit_fullscreen" if self._fullscreen else "image.fullscreen")
        self._fullscreen_button.setText(text)
        self._fullscreen_button.setToolTip(text)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_fullscreen_button"):
            actual = self.isFullScreen()
            if actual != self._fullscreen:
                # The window manager left fullscreen without going through us.
                self._fullscreen = actual
                self._update_fullscreen_button()

    # ------------------------------------------------------------------ keyboard
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Escape:
            if self._fullscreen:
                self._set_fullscreen(False)
                event.accept()
                return
            super().keyPressEvent(event)
            return
        if ctrl and key in (Qt.Key.Key_Equal, Qt.Key.Key_Plus):
            self.zoom_in()
            event.accept()
            return
        if ctrl and key in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.zoom_out()
            event.accept()
            return
        if ctrl and key == Qt.Key.Key_0:
            self.zoom_to_fit()
            event.accept()
            return
        if ctrl and key == Qt.Key.Key_1:
            self.zoom_to_actual_size()
            event.accept()
            return
        if key == Qt.Key.Key_F11:
            self.toggle_fullscreen()
            event.accept()
            return
        navigation_modifiers = (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        if self._files and not (modifiers & navigation_modifiers):
            if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
                self._go(-1)
                event.accept()
                return
            if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
                self._go(1)
                event.accept()
                return
            if key == Qt.Key.Key_Home:
                self._go_to(0)
                event.accept()
                return
            if key == Qt.Key.Key_End:
                self._go_to(len(self._files) - 1)
                event.accept()
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ window
    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._cancel_decode()
        self._decode_pool.waitForDone(50)
        self._decode_inflight = 0
        self._image_cache.clear()
        self._image_errors.clear()
        self._cache_bytes = 0
        self._canvas.set_message("")

    def done(self, result: int) -> None:
        self._shutdown()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._shutdown()
        super().closeEvent(event)
