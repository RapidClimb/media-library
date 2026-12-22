"""Drag a local folder onto the main window to preview it for import.

Dropping only validates the path and opens the existing read-only
``ImportPreviewDialog`` with its source prefilled.  It never calls
``apply_import`` or touches the catalog, and rejected drops leave the current
view untouched while explaining the reason in a non-blocking overlay hint.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent

from .main_window_base import MainWindowMixinBase

logger = logging.getLogger(__name__)

__all__ = ["DropImportMixin", "validate_folder_drop"]


def validate_folder_drop(mime: QMimeData) -> tuple[Path | None, str | None]:
    """Validate a drag payload as exactly one readable local directory.

    Returns ``(path, None)`` on success, otherwise ``(None, reason_key)`` where
    ``reason_key`` is one of the ``drop.import.reject.*`` locale keys.
    """
    if not mime.hasUrls():
        return None, "drop.import.reject.unsupported"
    urls = mime.urls()
    if len(urls) != 1:
        return None, "drop.import.reject.multiple"
    url = urls[0]
    if not url.isLocalFile():
        scheme = url.scheme().lower()
        if scheme and scheme != "file":
            return None, "drop.import.reject.remote"
        return None, "drop.import.reject.unsupported"
    raw_path = url.toLocalFile()
    if not raw_path:
        return None, "drop.import.reject.unreadable"
    path = Path(raw_path)
    try:
        if path.exists() and not path.is_dir():
            return None, "drop.import.reject.file"
        if not path.exists() or not path.is_dir():
            return None, "drop.import.reject.unreadable"
        if not os.access(path, os.R_OK | os.X_OK):
            return None, "drop.import.reject.unreadable"
        with os.scandir(path) as entries:
            next(entries, None)
    except OSError:
        return None, "drop.import.reject.unreadable"
    return path.resolve(), None


class DropImportMixin(MainWindowMixinBase):
    """Main-window drag/drop handling for folder-to-import-preview."""

    def _init_drop_import(self) -> None:
        self.setAcceptDrops(True)
        self._pending_drop_source: Path | None = None

    def _position_drop_hint(self) -> None:
        frame = getattr(self, "_drop_hint_frame", None)
        content = getattr(self, "_content_widget", None)
        if frame is None or content is None:
            return
        frame.adjustSize()
        area = content.geometry()
        x = area.x() + max(0, (area.width() - frame.width()) // 2)
        y = area.y() + 16
        frame.move(max(area.x() + 8, x), max(area.y() + 8, y))
        frame.raise_()

    def _show_drop_hint(self, text: str, *, error: bool = False) -> None:
        frame = getattr(self, "_drop_hint_frame", None)
        label = getattr(self, "_drop_hint_label", None)
        if frame is None or label is None:
            return
        label.setText(text)
        frame.setProperty("endfieldDropRejected", bool(error))
        self._position_drop_hint()
        frame.show()
        frame.raise_()

    def _hide_drop_hint(self) -> None:
        frame = getattr(self, "_drop_hint_frame", None)
        if frame is not None:
            frame.hide()
        self._pending_drop_source = None

    def _drop_rejection_text(self, reason_key: str | None) -> str:
        return self._t(reason_key or "drop.import.reject.unsupported")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        path, reason = validate_folder_drop(event.mimeData())
        if path is None:
            self._pending_drop_source = None
            event.ignore()
            self._show_drop_hint(self._drop_rejection_text(reason), error=True)
            return
        if getattr(self, "_scanning", False):
            self._pending_drop_source = None
            event.ignore()
            self._show_drop_hint(self._t("drop.import.reject.busy"), error=True)
            return
        self._pending_drop_source = path
        event.acceptProposedAction()
        self._show_drop_hint(self._t("drop.import.accept"), error=False)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 - Qt override
        pending = getattr(self, "_pending_drop_source", None)
        if pending is not None and not getattr(self, "_scanning", False):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt override
        self._hide_drop_hint()
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        path, reason = validate_folder_drop(event.mimeData())
        self._pending_drop_source = None
        self._hide_drop_hint()
        if path is None:
            event.ignore()
            self._show_drop_hint(self._drop_rejection_text(reason), error=True)
            return
        if getattr(self, "_scanning", False):
            event.ignore()
            self._show_drop_hint(self._t("drop.import.reject.busy"), error=True)
            return
        event.acceptProposedAction()
        self._open_import_preview_dialog(initial_source=path)
