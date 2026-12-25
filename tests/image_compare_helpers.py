"""Shared helpers for the N-10 compare dialog tests."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from media_library.media_files import MediaFile
from media_library.ui.image_compare import MODE_SIDE, ImageCompareDialog
from media_library.ui.theme import apply_app_style

GRAY = (80, 80, 80)
RED = (210, 24, 24)
GREEN = (24, 180, 60)
BLUE = (30, 70, 210)
YELLOW = (240, 200, 30)


def _save(image: QImage, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.save(str(path), "PNG")
    return path


def _solid(path: Path, rgb: tuple[int, int, int], size: tuple[int, int] = (240, 160)) -> Path:
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(*rgb))
    return _save(image, path)


def _quadrants(path: Path, size: tuple[int, int] = (240, 160)) -> Path:
    width, height = size
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(230, 230, 230))
    painter = QPainter(image)
    painter.fillRect(0, 0, width // 2, height // 2, QColor(*RED))
    painter.fillRect(width // 2, 0, width - width // 2, height // 2, QColor(*GREEN))
    painter.fillRect(0, height // 2, width // 2, height - height // 2, QColor(*BLUE))
    painter.fillRect(
        width // 2, height // 2, width - width // 2, height - height // 2, QColor(*YELLOW)
    )
    painter.end()
    return _save(image, path)


def _diff_source(
    path: Path,
    corner_rgb: tuple[int, int, int] | None,
    opposite_rgb: tuple[int, int, int] | None = None,
) -> Path:
    image = QImage(240, 160, QImage.Format.Format_RGB32)
    image.fill(QColor(*GRAY))
    painter = QPainter(image)
    if corner_rgb is not None:
        painter.fillRect(0, 0, 120, 80, QColor(*corner_rgb))
    if opposite_rgb is not None:
        painter.fillRect(120, 80, 120, 80, QColor(*opposite_rgb))
    painter.end()
    return _save(image, path)


def _files(*paths: Path) -> list[MediaFile]:
    return [MediaFile(path=path, relative_path=path.name) for path in paths]


def _wait_loaded(qapp: QApplication, dialog: ImageCompareDialog, expected: int) -> None:
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        if dialog._decode_inflight == 0 and len(dialog._images) >= expected:
            qapp.processEvents()
            return
        time.sleep(0.005)
    raise AssertionError(
        f"compare dialog did not load {expected} images: "
        f"inflight={dialog._decode_inflight}, loaded={len(dialog._images)}"
    )


def _show_dialog(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    context,
    files: list[MediaFile],
    *,
    mode: str = MODE_SIDE,
    size: tuple[int, int] = (1120, 760),
    language: str = "zh_CN",
    theme: str = "default",
) -> ImageCompareDialog:
    monkeypatch.setattr(
        "media_library.ui.image_compare.fit_dialog_to_screen", lambda *args, **kwargs: False
    )
    apply_app_style(qapp, theme, language)
    context.translator.set_language(language)
    dialog = ImageCompareDialog(context, files, mode=mode)
    dialog.resize(*size)
    dialog.show()
    qapp.processEvents()
    _wait_loaded(qapp, dialog, len({Path(media.path) for media in files}))
    return dialog


def _close(qapp: QApplication, dialog) -> None:
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def _canvas_point(canvas, fx: float, fy: float) -> tuple[int, int]:
    size = canvas._image_size
    scaled_w = size.width() * canvas._zoom
    scaled_h = size.height() * canvas._zoom
    left = (canvas.width() - scaled_w) / 2.0 + canvas._offset.x()
    top = (canvas.height() - scaled_h) / 2.0 + canvas._offset.y()
    return int(round(left + fx * scaled_w)), int(round(top + fy * scaled_h))


def _canvas_pixel(canvas, fx: float, fy: float) -> tuple[int, int, int]:
    x, y = _canvas_point(canvas, fx, fy)
    color = canvas.grab().toImage().pixelColor(x, y)
    return color.red(), color.green(), color.blue()


def _is_red(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return r > 150 and g < 90 and b < 90


def _is_green(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return g > 130 and r < 100 and b < 120


def _is_blue(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return b > 150 and r < 100 and g < 120


def _is_dark(rgb: tuple[int, int, int]) -> bool:
    return max(rgb) < 24


def _is_bright(rgb: tuple[int, int, int]) -> bool:
    return max(rgb) > 120


def _drag_canvas(canvas, dx: float, dy: float) -> None:
    start = QPointF(canvas.width() / 2.0, canvas.height() / 2.0)
    end = QPointF(start.x() + dx, start.y() + dy)
    send = QApplication.sendEvent
    send(
        canvas,
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            start,
            start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    send(
        canvas,
        QMouseEvent(
            QEvent.Type.MouseMove,
            end,
            end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    send(
        canvas,
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            end,
            end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def _stage_pixel(stage, x: int, y: int) -> tuple[int, int, int]:
    color = stage.grab().toImage().pixelColor(int(x), int(y))
    return color.red(), color.green(), color.blue()
