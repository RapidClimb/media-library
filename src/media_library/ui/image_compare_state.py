"""Decode lifecycle and image-state helpers for the N-10 compare dialog.

Kept separate from ``image_compare.py`` so the dialog UI file stays under the
600-line new-module budget and the decode/cancellation logic is testable on
its own.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel

from ..media_files import MediaFile
from .endfield_widgets import ElidedLabel
from .image_canvas import ImageViewCanvas
from .image_compare_parts import (
    MODE_DIFF,
    MODE_OVERLAY,
    MODE_SIDE,
    CompareCell,
    OverlayStage,
    difference_image,
    scaled_to_reference,
)
from .image_viewer import load_qimage
from .viewer_icons import ViewerIconButton

logger = logging.getLogger(__name__)


class _DecodeToken:
    def __init__(self) -> None:
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()


class _DecodeBridge(QObject):
    finished = Signal(object, object, str)


class _DecodeTask(QRunnable):
    def __init__(self, path: Path, bridge: _DecodeBridge, token: _DecodeToken) -> None:
        super().__init__()
        self._path = path
        self._bridge = bridge
        self._token = token

    def run(self) -> None:
        if self._token.cancelled:
            return
        try:
            image = load_qimage(self._path)
            if image is None or image.isNull():
                raise ValueError("decoded image is empty")
        except Exception as exc:  # surface any decoder error in-cell
            if self._token.cancelled:
                return
            logger.debug("Compare decode failed for %s: %s", self._path, exc)
            try:
                self._bridge.finished.emit(self._path, None, str(exc) or "decode failed")
            except RuntimeError:
                pass
            return
        if self._token.cancelled:
            return
        try:
            self._bridge.finished.emit(self._path, image, "")
        except RuntimeError:
            pass


class CompareImageStateMixin:
    """Shared view/cache/decode state for ``ImageCompareDialog``.

    Widgets and plain attributes are created by the dialog; the annotations
    below keep the mixin mypy-clean.
    """

    _t: Callable[..., str]
    _files: list[MediaFile]
    _mode: str
    _target_index: int
    _syncing: bool
    _shut_down: bool
    _images: dict[Path, QImage]
    _errors: dict[Path, str]
    _diff_cache: dict[int, QImage]
    _cell_markers: list[tuple | None]
    _overlay_back_marker: tuple | None
    _overlay_front_marker: tuple | None
    _diff_marker: tuple | None
    _active_canvas: ImageViewCanvas | None
    _decode_token: _DecodeToken | None
    _decode_inflight: int
    _decode_pool: QThreadPool
    _decode_bridge: _DecodeBridge
    _side_cells: list[CompareCell]
    _overlay_stage: OverlayStage
    _diff_canvas: ImageViewCanvas
    _reference_label: ElidedLabel
    _target_label: ElidedLabel
    _target_prev_button: ViewerIconButton
    _target_next_button: ViewerIconButton
    _zoom_out_button: ViewerIconButton
    _zoom_in_button: ViewerIconButton
    _fit_button: ViewerIconButton
    _actual_size_button: ViewerIconButton
    _zoom_label: QLabel

    # ------------------------------------------------------------------ view helpers
    def _mode_canvases(self) -> list[ImageViewCanvas]:
        if self._mode == MODE_SIDE:
            return [cell.canvas for cell in self._side_cells]
        if self._mode == MODE_OVERLAY:
            return [self._overlay_stage.back_canvas, self._overlay_stage.front_canvas]
        return [self._diff_canvas]

    def _primary_canvas(self) -> ImageViewCanvas | None:
        canvases = self._mode_canvases()
        if self._active_canvas in canvases and self._active_canvas.has_image:
            return self._active_canvas
        for canvas in canvases:
            if canvas.has_image:
                return canvas
        return canvases[0] if canvases else None

    def _capture_view(self) -> tuple[float, QPointF, bool] | None:
        canvas = self._primary_canvas()
        if canvas is None or not canvas.has_image:
            return None
        return canvas.zoom, QPointF(canvas.offset), canvas.fit_mode

    def _restore_view(
        self,
        canvases: Sequence[ImageViewCanvas],
        view: tuple[float, QPointF, bool] | None,
        *,
        refit: bool,
    ) -> None:
        if view is None:
            return
        zoom, offset, fit_mode = view
        self._syncing = True
        try:
            for canvas in canvases:
                if not canvas.has_image:
                    continue
                if refit and fit_mode:
                    canvas.set_fit()
                else:
                    canvas.apply_view(zoom, offset, fit_mode=fit_mode)
        finally:
            self._syncing = False
        self._update_zoom_controls()

    def _update_zoom_controls(self) -> None:
        canvas = self._primary_canvas()
        has_image = canvas is not None and canvas.has_image
        for button in (
            self._zoom_out_button,
            self._zoom_in_button,
            self._fit_button,
            self._actual_size_button,
        ):
            button.setEnabled(has_image)
        if not has_image or canvas is None:
            self._zoom_label.setText("—")
            return
        percent = canvas.zoom_percent
        key = "image.zoom_fit_value" if canvas.fit_mode else "image.zoom_value"
        self._zoom_label.setText(self._t(key, percent=percent))

    def _update_info_labels(self) -> None:
        reference = self._path(0)
        target = self._path(self._target_index)
        reference_text = self._t(
            "compare.reference",
            name=self._display_name(reference),
            size=self._size_text(reference),
        )
        target_text = self._t(
            "compare.target",
            index=self._target_index + 1,
            count=len(self._files),
            name=self._display_name(target),
            size=self._size_text(target),
        )
        self._reference_label.setText(reference_text)
        self._reference_label.setToolTip(f"{reference_text}\n{reference}")
        self._target_label.setText(target_text)
        self._target_label.setToolTip(f"{target_text}\n{target}")
        multi = len(self._files) > 2
        self._target_prev_button.setEnabled(multi)
        self._target_next_button.setEnabled(multi)

    # ------------------------------------------------------------------ naming
    def _path(self, index: int) -> Path:
        return Path(self._files[index].path)

    def _display_name(self, path: Path) -> str:
        for media in self._files:
            if Path(media.path) == path:
                return Path(media.relative_path).name or path.name
        return path.name

    def _size_text(self, path: Path) -> str:
        image = self._images.get(path)
        if image is None:
            return self._t("compare.size_unknown")
        return f"{image.width()}×{image.height()}"

    def _load_error(self, path: Path) -> str:
        return self._t("image.load_error", name=self._display_name(path))

    # ------------------------------------------------------------------ image state
    def _refresh_side_cells(self) -> None:
        self._syncing = True
        try:
            for index, cell in enumerate(self._side_cells):
                path = Path(cell.media.path)
                image = self._images.get(path)
                error = self._errors.get(path)
                if image is not None:
                    marker: tuple | None = ("image", path, image.width(), image.height())
                elif error is not None:
                    marker = ("error", path)
                else:
                    marker = ("loading", path)
                if self._cell_markers[index] == marker:
                    continue
                if image is not None:
                    cell.set_image(image)
                elif error is not None:
                    cell.set_message(self._load_error(path))
                else:
                    cell.set_message(self._t("image.loading"))
                self._cell_markers[index] = marker
        finally:
            self._syncing = False

    def _refresh_overlay_images(
        self, preserve_view: tuple[float, QPointF, bool] | None = None
    ) -> None:
        back = self._overlay_stage.back_canvas
        front = self._overlay_stage.front_canvas
        reference = self._path(0)
        target = self._path(self._target_index)
        reference_image = self._images.get(reference)
        target_image = self._images.get(target)
        reference_error = self._errors.get(reference)
        target_error = self._errors.get(target)
        if reference_image is not None:
            back_marker: tuple | None = ("image", reference)
        elif reference_error is not None:
            back_marker = ("error", reference)
        else:
            back_marker = ("loading", reference)
        reference_size = (
            (reference_image.width(), reference_image.height())
            if reference_image is not None
            else None
        )
        if target_image is not None:
            front_marker: tuple | None = ("image", target, reference_size)
        elif target_error is not None:
            front_marker = ("error", target)
        else:
            front_marker = ("loading", target)
        changed = False
        self._syncing = True
        try:
            if self._overlay_back_marker != back_marker:
                if reference_image is not None:
                    back.set_image(reference_image)
                elif reference_error is not None:
                    back.set_message(self._load_error(reference))
                else:
                    back.set_message(self._t("image.loading"))
                self._overlay_back_marker = back_marker
                changed = True
            if self._overlay_front_marker != front_marker:
                if target_image is not None:
                    if reference_size is not None:
                        front.set_image(scaled_to_reference(target_image, *reference_size))
                    else:
                        front.set_image(target_image)
                elif target_error is not None:
                    front.set_message(self._load_error(target))
                else:
                    front.set_message(self._t("image.loading"))
                self._overlay_front_marker = front_marker
                changed = True
        finally:
            self._syncing = False
        if preserve_view is not None and self._mode == MODE_OVERLAY and changed:
            self._restore_view([back, front], preserve_view, refit=False)

    def _refresh_diff_image(self, preserve_view: tuple[float, QPointF, bool] | None = None) -> None:
        canvas = self._diff_canvas
        reference = self._path(0)
        target = self._path(self._target_index)
        reference_image = self._images.get(reference)
        target_image = self._images.get(target)
        changed = False
        self._syncing = True
        try:
            if reference_image is not None and target_image is not None:
                marker: tuple | None = ("image", reference, target)
                if self._diff_marker != marker or not canvas.has_image:
                    diff = self._diff_cache.get(self._target_index)
                    if diff is None:
                        diff = difference_image(reference_image, target_image)
                        self._diff_cache[self._target_index] = diff
                    canvas.set_image(diff)
                    self._diff_marker = marker
                    changed = True
            else:
                missing = reference if reference_image is None else target
                if missing in self._errors:
                    marker = ("error", missing)
                    message = self._load_error(missing)
                else:
                    marker = ("loading", missing)
                    message = self._t("image.loading")
                if self._diff_marker != marker:
                    canvas.set_message(message)
                    self._diff_marker = marker
                    changed = True
        finally:
            self._syncing = False
        if preserve_view is not None and self._mode == MODE_DIFF and changed:
            self._restore_view([canvas], preserve_view, refit=False)

    # ------------------------------------------------------------------ decoding
    def _start_load(self) -> None:
        token = _DecodeToken()
        self._decode_token = token
        seen: set[Path] = set()
        for media in self._files:
            path = Path(media.path)
            if path in seen:
                continue
            seen.add(path)
            self._decode_inflight += 1
            self._decode_pool.start(_DecodeTask(path, self._decode_bridge, token))

    def _on_decode_finished(self, path: Path, image: QImage | None, error: str) -> None:
        if self._shut_down:
            return
        self._decode_inflight = max(0, self._decode_inflight - 1)
        token = self._decode_token
        if token is None or token.cancelled:
            return
        if error or image is None:
            self._errors[path] = error or "decode failed"
        else:
            self._images[path] = image
        view = self._capture_view() if self._mode in (MODE_OVERLAY, MODE_DIFF) else None
        self._refresh_side_cells()
        self._refresh_overlay_images(preserve_view=view if self._mode == MODE_OVERLAY else None)
        self._refresh_diff_image(preserve_view=view if self._mode == MODE_DIFF else None)
        self._update_info_labels()
        self._update_zoom_controls()

    def _shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        if self._decode_token is not None:
            self._decode_token.cancel()
            self._decode_token = None
        self._decode_inflight = 0
        try:
            self._decode_bridge.finished.disconnect(self._on_decode_finished)
        except RuntimeError, TypeError:
            pass
        self._images.clear()
        self._errors.clear()
        self._diff_cache.clear()
        self._syncing = True
        try:
            for cell in self._side_cells:
                cell.canvas.set_message("")
            self._overlay_stage.back_canvas.set_message("")
            self._overlay_stage.front_canvas.set_message("")
            self._diff_canvas.set_message("")
        finally:
            self._syncing = False
