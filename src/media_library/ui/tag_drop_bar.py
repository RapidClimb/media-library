"""Compact tag drop bar for drag-to-tag and keyboard-equivalent bulk actions."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QFocusEvent, QWheelEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QWidget,
)

from ..tagging import Tag
from .endfield_widgets import ChamferButton, ToneFrame
from .item_drag import ITEM_IDS_MIME, decode_item_ids
from .paint_kit import SPACE_SCALE as S

_BAR_HEIGHT = 54
_SCROLL_HEIGHT = 46
_MODES = ("add", "remove")


class TagDropChip(ChamferButton):
    """One tag row that accepts item drops and activates on click / Enter."""

    activated = Signal(int)
    dropped = Signal(int, object)

    def __init__(
        self,
        tag: Tag,
        t: Callable[..., str],
        mode: str = "add",
        parent: QWidget | None = None,
        *,
        on_focus: Callable[[TagDropChip], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.tag = tag
        self._t = t
        self._mode = mode if mode in _MODES else "add"
        self._on_focus = on_focus
        self.setObjectName("miniButton")
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setText(tag.name)
        self.clicked.connect(lambda _checked=False: self.activated.emit(self.tag.id))
        self.apply_language(t, self._mode)

    def apply_language(self, t: Callable[..., str], mode: str) -> None:
        self._t = t
        self._mode = mode if mode in _MODES else "add"
        self.setAccessibleName(
            t("tag.drop.chip_accessible", tag=self.tag.name, mode=t(f"tag.drop.mode_{self._mode}"))
        )
        tooltip_key = (
            "tag.drop.chip_tooltip_add" if self._mode == "add" else "tag.drop.chip_tooltip_remove"
        )
        self.setToolTip(t(tooltip_key, tag=self.tag.name))

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt override
        super().focusInEvent(event)
        if self._on_focus is not None:
            self._on_focus(self)

    def _payload(self, mime) -> tuple[int, ...]:
        if mime is None or not mime.hasFormat(ITEM_IDS_MIME):
            return ()
        return decode_item_ids(bytes(mime.data(ITEM_IDS_MIME)))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if not self._payload(event.mimeData()):
            self.setDown(False)
            event.ignore()
            return
        self.setDown(True)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self._payload(event.mimeData()):
            event.ignore()
            return
        self.setDown(True)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt override
        self.setDown(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        self.setDown(False)
        item_ids = self._payload(event.mimeData())
        if not item_ids:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.acceptProposedAction()
        self.dropped.emit(self.tag.id, item_ids)


class TagDropBar(ToneFrame):
    """Visible, horizontally scrollable tag targets above the selection bar."""

    action_requested = Signal(int, str, object)

    def __init__(self, t: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = t
        self._chips: dict[int, TagDropChip] = {}
        self._tags: tuple[Tag, ...] = ()
        self.setObjectName("tagDropBar")
        self.setFixedHeight(_BAR_HEIGHT)
        self.setAcceptDrops(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._build_ui()
        self.retranslate(t)

    def _build_ui(self) -> None:
        row = QHBoxLayout(self)
        row.setContentsMargins(S["sm"], S["xs"], S["sm"], S["xs"])
        row.setSpacing(S["sm"])

        self._label = QLabel(self)
        self._label.setObjectName("tagDropLabel")
        row.addWidget(self._label)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._add_button = ChamferButton(self)
        self._remove_button = ChamferButton(self)
        self._add_button.setObjectName("miniButton")
        self._remove_button.setObjectName("miniButton")
        for button in (self._add_button, self._remove_button):
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mode_group.addButton(button)
            row.addWidget(button)
        self._add_button.setChecked(True)
        self._add_button.toggled.connect(self._on_mode_changed)
        self._remove_button.toggled.connect(self._on_mode_changed)

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("tagDropScroll")
        self._scroll.setWidgetResizable(False)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._scroll.setFixedHeight(_SCROLL_HEIGHT)
        self._scroll.viewport().setAutoFillBackground(False)
        self._content = QWidget()
        self._content.setObjectName("tagDropContent")
        self._content.setAutoFillBackground(False)
        self._content_layout = QHBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(S["sm"])
        self._content_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self._scroll.setWidget(self._content)
        row.addWidget(self._scroll, 1)

    @property
    def mode(self) -> str:
        return "remove" if self._remove_button.isChecked() else "add"

    @property
    def tags(self) -> tuple[Tag, ...]:
        return self._tags

    def height_for_width(self, _width: int) -> int:
        return _BAR_HEIGHT

    def set_tags(self, tags: Iterable[Tag]) -> None:
        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._chips = {}
        self._tags = tuple(tags)
        for tag in self._tags:
            chip = TagDropChip(
                tag,
                self._t,
                self.mode,
                self._content,
                on_focus=self._ensure_chip_visible,
            )
            chip.activated.connect(self._on_chip_activated)
            chip.dropped.connect(self._on_chip_dropped)
            self._content_layout.addWidget(chip)
            self._chips[tag.id] = chip
        self._content.adjustSize()
        self._scroll.horizontalScrollBar().setValue(0)

    def set_mode(self, mode: str) -> None:
        if mode not in _MODES:
            return
        button = self._remove_button if mode == "remove" else self._add_button
        button.setChecked(True)
        self._on_mode_changed()

    def retranslate(self, t: Callable[..., str] | None = None) -> None:
        if t is not None:
            self._t = t
        t = self._t
        self._label.setText(t("tag.drop.label"))
        self._label.setToolTip(t("tag.drop.hint"))
        self._label.setAccessibleName(t("tag.drop.label"))
        self.setAccessibleName(t("tag.drop.bar_accessible"))
        self._add_button.setText(t("tag.drop.mode_add"))
        self._remove_button.setText(t("tag.drop.mode_remove"))
        self._add_button.setAccessibleName(t("tag.drop.mode_add"))
        self._remove_button.setAccessibleName(t("tag.drop.mode_remove"))
        self._add_button.setToolTip(t("tag.drop.mode_add_tooltip"))
        self._remove_button.setToolTip(t("tag.drop.mode_remove_tooltip"))
        for chip in self._chips.values():
            chip.apply_language(t, self.mode)
        self._content.adjustSize()

    def _on_mode_changed(self, *_args) -> None:
        mode = self.mode
        t = self._t
        for chip in self._chips.values():
            chip.apply_language(t, mode)

    def _ensure_chip_visible(self, chip: TagDropChip) -> None:
        self._scroll.ensureWidgetVisible(chip, 0, 0)

    def _on_chip_activated(self, tag_id: int) -> None:
        self.action_requested.emit(int(tag_id), self.mode, None)

    def _on_chip_dropped(self, tag_id: int, item_ids: object) -> None:
        if not isinstance(item_ids, (list, tuple)):
            return
        values: list[int] = []
        for raw in item_ids:
            try:
                item_id = int(raw)
            except (TypeError, ValueError):
                continue
            if item_id >= 0 and item_id not in values:
                values.append(item_id)
        if not values:
            return
        self.action_requested.emit(int(tag_id), self.mode, tuple(values))

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        bar = self._scroll.horizontalScrollBar()
        delta = event.angleDelta().y()
        if delta and bar.maximum() > 0:
            bar.setValue(bar.value() - delta)
            event.accept()
            return
        super().wheelEvent(event)
