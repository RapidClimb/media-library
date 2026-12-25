"""Building blocks for the read-only multi-image compare dialog (N-10).

The module keeps pure pixel-difference math and the small widgets that reuse
``ImageViewCanvas`` separate from the dialog orchestration in
``image_compare.py`` so both files stay reviewable.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageChops
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QRegion,
    QResizeEvent,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..media_files import MediaFile
from .endfield_widgets import ElidedLabel
from .image_canvas import ImageViewCanvas
from .paint_kit import cut_path, widget_token

MODE_SIDE = "side"
MODE_OVERLAY = "overlay"
MODE_DIFF = "diff"
COMPARE_MODES = (MODE_SIDE, MODE_OVERLAY, MODE_DIFF)
MIN_COMPARE_IMAGES = 2
MAX_COMPARE_IMAGES = 4


def _qimage_to_pil(image: QImage) -> Image.Image:
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = rgba.width(), rgba.height()
    raw = bytes(rgba.constBits())
    return Image.frombuffer("RGBA", (width, height), raw, "raw", "RGBA", rgba.bytesPerLine(), 1)


def _pil_to_qimage_rgb(image: Image.Image) -> QImage:
    rgb = image.convert("RGB")
    width, height = rgb.size
    data = rgb.tobytes("raw", "RGB")
    return QImage(data, width, height, width * 3, QImage.Format.Format_RGB888).copy()


def scaled_to_reference(image: QImage, width: int, height: int) -> QImage:
    """Return *image* at the reference size, resampling only when needed."""
    if image.width() == width and image.height() == height:
        return image
    return image.scaled(
        width,
        height,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def difference_image(reference: QImage, target: QImage) -> QImage:
    """Return a per-pixel peak channel difference image at the reference size.

    Identical pixels are black; a changed channel is shown at its absolute
    delta (0–255). Alpha is ignored and a differently sized target is
    bilinearly resampled onto the reference canvas before comparing.
    """
    if reference.isNull() or target.isNull():
        return QImage()
    reference_rgb = _qimage_to_pil(reference).convert("RGB")
    target_rgb = _qimage_to_pil(target).convert("RGB")
    if target_rgb.size != reference_rgb.size:
        target_rgb = target_rgb.resize(reference_rgb.size, Image.Resampling.BILINEAR)
    red, green, blue = ImageChops.difference(reference_rgb, target_rgb).split()
    peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return _pil_to_qimage_rgb(peak)


class CompareCell(QWidget):
    """One captioned image cell used by the side-by-side grid."""

    def __init__(
        self,
        media: MediaFile,
        index: int,
        translate: Callable[..., str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("compareCell")
        self.media = media
        self.index = index
        self._t = translate
        self._size_text = ""
        self._name = Path(media.relative_path).name or Path(media.path).name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        caption = QHBoxLayout()
        caption.setContentsMargins(0, 0, 0, 0)
        caption.setSpacing(8)
        self.name_label = ElidedLabel(self)
        self.name_label.setObjectName("compareCellName")
        self.name_label.setText(self._name)
        self.name_label.setToolTip(str(media.path))
        caption.addWidget(self.name_label, 1)
        self.meta_label = QLabel(translate("compare.size_unknown"), self)
        self.meta_label.setObjectName("compareCellMeta")
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        caption.addWidget(self.meta_label)
        layout.addLayout(caption)
        self.canvas = ImageViewCanvas(self)
        self.canvas.setObjectName(f"compareCanvas{index + 1}")
        layout.addWidget(self.canvas, 1)
        self._update_accessible_name()

    def set_image(self, image: QImage) -> None:
        self._size_text = f"{image.width()}×{image.height()}"
        self.meta_label.setText(self._size_text)
        self.canvas.set_image(image)
        self._update_accessible_name()

    def set_message(self, text: str) -> None:
        self._size_text = ""
        self.meta_label.setText(self._t("compare.size_unknown"))
        self.canvas.set_message(text)
        self._update_accessible_name()

    def _update_accessible_name(self) -> None:
        size = self._size_text or self._t("compare.size_unknown")
        name = self._t(
            "compare.cell_accessible",
            index=self.index + 1,
            name=self._name,
            size=size,
        )
        self.canvas.setAccessibleName(name)


class OverlayDivider(QWidget):
    """Draggable vertical handle that moves the overlay split position."""

    WIDTH = 16
    ratio_requested = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(self.WIDTH)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._dragging = False

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        signal = widget_token(self, "signal")
        ink = widget_token(self, "ink")
        on_signal = widget_token(self, "on_signal")
        centre_x = self.width() / 2.0
        painter.setPen(QPen(signal, 2.0))
        painter.drawLine(QPointF(centre_x, 0.0), QPointF(centre_x, float(self.height())))
        handle_height = min(44.0, max(24.0, float(self.height()) - 16.0))
        top = (self.height() - handle_height) / 2.0
        handle = QRectF(0.5, top, self.width() - 1.0, handle_height)
        path = cut_path(handle, 5.0)
        painter.fillPath(path, signal)
        painter.setPen(QPen(ink, 1.0))
        painter.drawPath(path)
        painter.setPen(QPen(on_signal, 1.5))
        mid_y = float(self.height()) / 2.0
        for offset in (-3.5, 3.5):
            painter.drawLine(
                QPointF(centre_x + offset, mid_y - 5.0),
                QPointF(centre_x + offset, mid_y + 5.0),
            )
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._request_ratio(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self._request_ratio(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _request_ratio(self, event: QMouseEvent) -> None:
        parent = self.parentWidget()
        if parent is None or parent.width() <= 0:
            return
        position = self.mapToParent(event.position().toPoint())
        self.ratio_requested.emit(position.x() / parent.width())


class OverlayStage(QWidget):
    """Two aligned canvases with the front one clipped right of the divider.

    Children are positioned manually (not by a layout) because both canvases
    deliberately share the same rectangle; ``audit_sibling_overlap`` only
    inspects layout-managed siblings for that reason.
    """

    MIN_RATIO = 0.05
    MAX_RATIO = 0.95

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("compareOverlayStage")
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._ratio = 0.5
        self.back_canvas = ImageViewCanvas(self)
        self.back_canvas.setObjectName("compareOverlayBack")
        self.front_canvas = ImageViewCanvas(self)
        self.front_canvas.setObjectName("compareOverlayFront")
        for canvas in (self.back_canvas, self.front_canvas):
            canvas.set_bordered(False)
        self.divider = OverlayDivider(self)
        self.divider.ratio_requested.connect(self.set_ratio)
        self.divider.raise_()

    @property
    def ratio(self) -> float:
        return self._ratio

    def set_ratio(self, ratio: float) -> None:
        clamped = max(self.MIN_RATIO, min(self.MAX_RATIO, float(ratio)))
        if abs(clamped - self._ratio) < 1e-9:
            return
        self._ratio = clamped
        self._relayout()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        rect = self.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        self.back_canvas.setGeometry(rect)
        self.front_canvas.setGeometry(rect)
        split_x = int(round(self._ratio * rect.width()))
        self.front_canvas.setMask(
            QRegion(split_x, 0, max(0, rect.width() - split_x), rect.height())
        )
        width = self.divider.width()
        self.divider.setGeometry(split_x - width // 2, 0, width, rect.height())
        self.divider.raise_()
