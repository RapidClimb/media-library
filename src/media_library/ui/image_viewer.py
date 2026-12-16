"""In-app image viewer for top-level image items and image folders."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageOps
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCloseEvent, QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..media_files import MediaFile
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .paint_kit import elide_middle

if TYPE_CHECKING:
    from ..app import AppContext
    from ..library import LibraryItem

logger = logging.getLogger(__name__)


def load_qimage(path: Path) -> QImage:
    """Decode an image with Pillow (EXIF orientation handled) into a QImage."""
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image)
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


class _ImageCanvas(QLabel):
    """Scales the current image to fit while preserving aspect ratio."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source: QPixmap | None = None
        self.setObjectName("imageCanvas")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(560, 380)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_image(self, image: QImage) -> None:
        self._source = QPixmap.fromImage(image)
        self._rescale()

    def set_message(self, text: str) -> None:
        self._source = None
        self.clear()
        self.setText(text)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._source is None or self._source.isNull():
            return
        target = self.size() - QSize(24, 24)
        if target.width() <= 0 or target.height() <= 0:
            return
        self.setPixmap(
            self._source.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class ImageViewerDialog(QDialog):
    """View images in-app; this dialog never records playback time."""

    def __init__(
        self,
        context: AppContext,
        item: LibraryItem,
        files: Sequence[MediaFile],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._item = item
        self._files = list(files)
        self._t = context.translator.tr
        self._index = 0
        self._last_error: str | None = None
        self._shut_down = False
        self.setObjectName("imageDialog")
        self.setWindowTitle(self._t("image.window_title", title=item.effective_title))
        self.setModal(True)
        self.setMinimumSize(900, 620)
        self.resize(1240, 860)
        self._build_ui()
        polish_endfield(self)
        if self._files:
            self._load_current()
        else:
            self._canvas.set_message(self._t("player.no_media_message"))
            self._update_navigation()
        self._center_on_parent(parent)

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def image_count(self) -> int:
        return len(self._files)

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 20)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 20, 26, 0)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("image.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(self._item.effective_title, root)
        title.setObjectName("playerHeaderTitle")
        title.setWordWrap(True)
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        self._close_button = QPushButton(t("image.close"), root)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.clicked.connect(self.close)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(12)

        self._canvas = _ImageCanvas(root)
        layout.addWidget(self._canvas, 1)
        layout.addSpacing(10)
        hint = QLabel(t("image.hint"), root)
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(10)

        footer = QHBoxLayout()
        footer.setSpacing(9)
        self._prev_button = QPushButton(t("image.prev"), root)
        self._prev_button.setObjectName("secondaryButton")
        self._prev_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prev_button.clicked.connect(lambda: self._go(-1))
        self._next_button = QPushButton(t("image.next"), root)
        self._next_button.setObjectName("secondaryButton")
        self._next_button.setCursor(Qt.CursorShape.PointingHandCursor)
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

    def _load_current(self) -> None:
        media = self._files[self._index]
        try:
            image = load_qimage(media.path)
            if image.isNull():
                raise ValueError("decoded image is empty")
            self._canvas.set_image(image)
            self._last_error = None
        except Exception as exc:
            logger.exception("Could not display image %s", media.path)
            self._last_error = str(exc)
            self._canvas.set_message(
                self._t("image.load_error", name=Path(media.relative_path).name)
            )
        # CJK-aware middle elision: Qt's elidedText under-reports CJK widths
        # with the Saira-first font stack and would overflow the footer.
        elided = elide_middle(media.relative_path, self._name_label.font(), 440)
        self._name_label.setText(elided)
        self._name_label.setToolTip(str(media.path))
        self._counter_label.setText(
            self._t("image.counter", index=self._index + 1, count=len(self._files))
        )
        self._update_navigation()

    def _go(self, delta: int) -> None:
        target = self._index + delta
        if 0 <= target < len(self._files):
            self._index = target
            self._load_current()

    def _update_navigation(self) -> None:
        self._prev_button.setEnabled(self._index > 0)
        self._next_button.setEnabled(self._index < len(self._files) - 1)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt override
        if self._files and event.key() == Qt.Key.Key_Left:
            self._go(-1)
            return
        if self._files and event.key() == Qt.Key.Key_Right:
            self._go(1)
            return
        super().keyPressEvent(event)

    def _center_on_parent(self, parent: QWidget | None) -> None:
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())

    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._canvas.set_message("")

    def done(self, result: int) -> None:
        self._shutdown()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._shutdown()
        super().closeEvent(event)
