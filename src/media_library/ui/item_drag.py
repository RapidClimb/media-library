"""Item drag source shared by the library grid and compact table views.

The payload carries library item ids only. Drop targets decide what an id list
means; no paths, titles, or database handles cross the drag boundary.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QDrag

ITEM_IDS_MIME = "application/x-media-library-item-ids"


def encode_item_ids(item_ids: Sequence[int]) -> bytes:
    values = list(dict.fromkeys(int(item_id) for item_id in item_ids if int(item_id) >= 0))
    return json.dumps(values, separators=(",", ":")).encode("utf-8")


def decode_item_ids(data: bytes | bytearray) -> tuple[int, ...]:
    try:
        payload = json.loads(bytes(data).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return ()
    if not isinstance(payload, list):
        return ()
    values: list[int] = []
    for raw in payload:
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            continue
        if raw not in values:
            values.append(raw)
    return tuple(values)


class ItemDragMixin:
    """Build a copy-action drag carrying the view's selected item ids."""

    def set_drag_item_ids_provider(self, provider: Callable[[], Sequence[int]] | None) -> None:
        self._drag_item_ids_provider = provider

    def drag_mime_data(self) -> QMimeData | None:
        provider = getattr(self, "_drag_item_ids_provider", None)
        if provider is None:
            return None
        try:
            raw_ids = provider()
        except Exception:  # pragma: no cover - defensive: never break mouse drags
            return None
        values: list[int] = []
        for raw in raw_ids:
            try:
                item_id = int(raw)
            except (TypeError, ValueError):
                continue
            if item_id >= 0 and item_id not in values:
                values.append(item_id)
        if not values:
            return None
        mime = QMimeData()
        mime.setData(ITEM_IDS_MIME, encode_item_ids(values))
        return mime

    def startDrag(self, supportedActions: Qt.DropAction) -> None:  # noqa: N802 - Qt override
        mime = self.drag_mime_data()
        if mime is None:
            return
        drag = QDrag(self)  # type: ignore[arg-type]
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)
