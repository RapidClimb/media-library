"""Ctrl+K command palette backed by the shared CommandRegistry."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QLine, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from .command_registry import (
    SURFACE_PALETTE,
    CommandContext,
    CommandRegistry,
    CommandResolution,
)
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .endfield import token_color
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import SearchLineEdit
from .paint_kit import SPACE_SCALE as S
from .paint_kit import cut_path, draw_corner_brackets, elide, text_width, ui_font, widget_theme

ROLE_KIND = int(Qt.ItemDataRole.UserRole) + 1
ROLE_RESOLUTION = int(Qt.ItemDataRole.UserRole) + 2
ROLE_TEXT = int(Qt.ItemDataRole.UserRole) + 3

KIND_HEADER = "header"
KIND_COMMAND = "command"
KIND_EMPTY = "empty"


class CommandPaletteDelegate(QStyledItemDelegate):
    """Paint grouped headers and command rows with token colours."""

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        del option
        kind = index.data(ROLE_KIND)
        if kind == KIND_HEADER:
            return QSize(320, 28)
        if kind == KIND_EMPTY:
            return QSize(320, 64)
        resolution: CommandResolution | None = index.data(ROLE_RESOLUTION)
        height = 46 if resolution is None or resolution.enabled else 58
        return QSize(360, height)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        theme = widget_theme(option.widget)
        kind = index.data(ROLE_KIND)
        rect = QRectF(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if kind == KIND_HEADER:
            font = ui_font(11, 700, width=125)
            painter.setFont(font)
            painter.setPen(QColor(token_color("ink2", theme)))
            text = str(index.data(ROLE_TEXT) or "")
            text_rect = rect.adjusted(12, 0, -12, 0)
            painter.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom),
                text,
            )
            if text:
                used = min(text_width(text, font) + 12, text_rect.width())
                y = rect.center().y() + 4.0
                painter.setPen(QPen(QColor(token_color("rule", theme)), 1.0))
                painter.drawLine(
                    QLine(int(rect.left() + 12 + used), int(y), int(rect.right() - 12), int(y))
                )
            painter.restore()
            return

        if kind == KIND_EMPTY:
            painter.setFont(ui_font(13, 500))
            painter.setPen(QColor(token_color("ink2", theme)))
            painter.drawText(
                rect,
                int(Qt.AlignmentFlag.AlignCenter),
                str(index.data(ROLE_TEXT) or ""),
            )
            painter.restore()
            return

        resolution = index.data(ROLE_RESOLUTION)
        if not isinstance(resolution, CommandResolution):
            painter.restore()
            return
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        enabled = resolution.enabled
        row = rect.adjusted(4.0, 1.0, -4.0, -1.0)
        if selected:
            fill = token_color("signal" if enabled else "chip", theme)
            painter.fillRect(row, QColor(fill))

        foreground = token_color(
            "on_signal" if (selected and enabled) else ("ink" if enabled else "ink2"),
            theme,
        )
        muted = token_color("on_signal" if (selected and enabled) else "ink2", theme)
        title_font = ui_font(13, 600)
        meta_font = ui_font(11, 500, width=125)
        shortcut = resolution.shortcut
        shortcut_width = text_width(shortcut, meta_font) if shortcut else 0
        x = rect.left() + 34.0
        right_space = 14.0 + (shortcut_width + 16.0 if shortcut_width else 0.0)
        available = max(0.0, rect.right() - right_space - x)

        if resolution.checked:
            box = QRectF(rect.left() + 13.0, rect.center().y() - 7.0, 14.0, 14.0)
            box_path = cut_path(box, 3.0)
            painter.fillPath(box_path, QColor(token_color("signal", theme)))
            painter.setPen(QPen(QColor(token_color("on_signal", theme)), 1.0))
            painter.drawPath(box_path)
            painter.setPen(QPen(QColor(token_color("on_signal", theme)), 1.8))
            painter.drawLine(
                QLine(
                    int(box.left() + 3.0),
                    int(box.center().y()),
                    int(box.center().x() - 0.5),
                    int(box.bottom() - 4.0),
                )
            )
            painter.drawLine(
                QLine(
                    int(box.center().x() - 0.5),
                    int(box.bottom() - 4.0),
                    int(box.right() - 3.0),
                    int(box.top() + 4.0),
                )
            )

        title_rect = QRectF(x, rect.top() + 6.0, available, 22.0)
        painter.setFont(title_font)
        painter.setPen(QColor(foreground))
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elide(resolution.title, title_font, available),
        )
        if shortcut:
            sx = rect.right() - 14.0 - shortcut_width
            painter.setFont(meta_font)
            painter.setPen(QColor(muted))
            painter.drawText(
                QRectF(sx, rect.top() + 6.0, shortcut_width, 22.0),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                shortcut,
            )
        if not enabled:
            reason_font = ui_font(11, 500)
            reason = index.data(ROLE_TEXT) or ""
            painter.setFont(reason_font)
            painter.setPen(QColor(muted))
            painter.drawText(
                QRectF(x, rect.top() + 29.0, max(0.0, rect.width() - 32.0), 20.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elide(reason, reason_font, max(0.0, rect.width() - 32.0)),
            )
        if selected:
            draw_corner_brackets(
                painter,
                row.adjusted(1.0, 1.0, -1.0, -1.0),
                color=QColor(token_color("on_signal" if enabled else "ink", theme)),
            )
        painter.restore()


class CommandPaletteDialog(CenteredDialog):
    """Searchable command surface; destructive commands never appear here."""

    def __init__(
        self,
        registry: CommandRegistry,
        t: Callable[..., str],
        *,
        context: CommandContext | None = None,
        on_execute: Callable[[CommandResolution, CommandContext], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._t = t
        self._context = context or CommandContext(source=SURFACE_PALETTE)
        self._on_execute = on_execute
        self._rows: list[CommandResolution | None] = []
        self._kinds: list[str] = []
        self.setObjectName("commandPalette")
        self.setWindowTitle(t("command.palette.title"))
        self.setModal(True)
        self.setMinimumSize(560, 400)
        self.resize(680, 520)
        self._build_ui()
        polish_endfield(self)
        self._refresh()
        self._search.setFocus(Qt.FocusReason.PopupFocusReason)

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(S["xl"], S["xl"], S["xl"], S["xl"])
        layout.setSpacing(S["md"])

        header = DialogHeader(
            self,
            eyebrow=t("command.palette.badge"),
            title=t("command.palette.title"),
            description=t("command.palette.description"),
        )
        header.add_to(layout)

        self._search = SearchLineEdit(self)
        self._search.setObjectName("commandPaletteSearch")
        self._search.setPlaceholderText(t("command.palette.placeholder"))
        self._search.setAccessibleName(t("command.palette.accessible"))
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._on_query_changed)
        self._search.installEventFilter(self)
        layout.addWidget(self._search)

        self._list = QListWidget(self)
        self._list.setObjectName("commandPaletteList")
        self._list.setAccessibleName(t("command.palette.accessible"))
        self._list.setItemDelegate(CommandPaletteDelegate(self._list))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setUniformItemSizes(False)
        self._list.setMouseTracking(True)
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._list.installEventFilter(self)
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        self._list.itemEntered.connect(self._on_item_entered)
        self._list.itemDoubleClicked.connect(lambda _item: self._activate_current())
        layout.addWidget(self._list, 1)

        self._status_label = QLabel(self)
        self._status_label.setObjectName("commandPaletteStatus")
        self._status_label.setWordWrap(True)
        set_text_tone(self._status_label, "muted")
        layout.addWidget(self._status_label)

    # ------------------------------------------------------------------ lifecycle
    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._search.setFocus(Qt.FocusReason.PopupFocusReason)
        self._search.selectAll()

    # ------------------------------------------------------------------ data
    @property
    def search_field(self) -> SearchLineEdit:
        return self._search

    @property
    def list_widget(self) -> QListWidget:
        return self._list

    @property
    def status_label(self) -> QLabel:
        return self._status_label

    def visible_resolutions(self) -> list[CommandResolution]:
        return [resolution for resolution in self._rows if resolution is not None]

    def current_resolution(self) -> CommandResolution | None:
        row = self._list.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def set_query(self, text: str) -> None:
        self._search.setText(text)

    def _on_query_changed(self, _text: str) -> None:
        self._refresh()

    def _refresh(self) -> None:
        t = self._t
        query = self._search.text()
        results = self._registry.search(query, self._context, surface=SURFACE_PALETTE)
        self._list.blockSignals(True)
        self._list.clear()
        self._rows = []
        self._kinds = []
        current_group: str | None = None
        for resolution in results:
            group = resolution.spec.group
            if group != current_group:
                current_group = group
                header_item = QListWidgetItem(self._list)
                header_item.setFlags(Qt.ItemFlag.NoItemFlags)
                header_item.setData(ROLE_KIND, KIND_HEADER)
                group_text = self._registry.group_label(group)
                header_item.setData(ROLE_TEXT, group_text)
                header_item.setData(Qt.ItemDataRole.AccessibleTextRole, group_text)
                self._list.addItem(header_item)
                self._rows.append(None)
                self._kinds.append(KIND_HEADER)
            item = QListWidgetItem(self._list)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setData(ROLE_KIND, KIND_COMMAND)
            item.setData(ROLE_RESOLUTION, resolution)
            accessible = resolution.title
            if resolution.shortcut:
                accessible = f"{accessible} {resolution.shortcut}"
            if not resolution.enabled:
                reason_text = t("command.palette.unavailable", reason=resolution.reason)
                item.setData(ROLE_TEXT, reason_text)
                item.setToolTip(reason_text)
                accessible = f"{accessible} {reason_text}"
            else:
                item.setData(ROLE_TEXT, "")
                item.setToolTip(resolution.shortcut)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, accessible)
            item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, resolution.reason or "")
            self._list.addItem(item)
            self._rows.append(resolution)
            self._kinds.append(KIND_COMMAND)
        if not results:
            empty_item = QListWidgetItem(self._list)
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            empty_text = t("command.palette.empty")
            empty_item.setData(ROLE_KIND, KIND_EMPTY)
            empty_item.setData(ROLE_TEXT, empty_text)
            empty_item.setData(Qt.ItemDataRole.AccessibleTextRole, empty_text)
            self._list.addItem(empty_item)
            self._rows.append(None)
            self._kinds.append(KIND_EMPTY)
        first = next(
            (index for index, kind in enumerate(self._kinds) if kind == KIND_COMMAND),
            -1,
        )
        if first >= 0:
            self._list.setCurrentRow(first)
        else:
            self._list.setCurrentRow(-1)
        self._list.blockSignals(False)
        self._update_status()

    def _on_current_row_changed(self, _row: int) -> None:
        self._update_status()

    def _update_status(self) -> None:
        resolution = self.current_resolution()
        if resolution is None:
            text = self._t("command.palette.hint")
            set_text_tone(self._status_label, "muted")
        elif not resolution.enabled:
            text = self._t("command.palette.unavailable", reason=resolution.reason)
            set_text_tone(self._status_label, "attention")
        else:
            text = self._t("command.palette.hint")
            set_text_tone(self._status_label, "muted")
        self._status_label.setText(text)

    # ------------------------------------------------------------------ keyboard / activation
    def _move_current(self, step: int) -> None:
        count = self._list.count()
        if count <= 0:
            return
        row = self._list.currentRow()
        if row < 0:
            row = 0 if step > 0 else count - 1
        else:
            row += step
        while 0 <= row < count:
            if self._kinds[row] == KIND_COMMAND:
                self._list.setCurrentRow(row)
                self._list.scrollToItem(self._list.item(row))
                return
            row += step

    def _row_for_item(self, item: QListWidgetItem) -> int:
        return self._list.row(item)

    def _on_item_entered(self, item: QListWidgetItem) -> None:
        row = self._row_for_item(item)
        if 0 <= row < len(self._kinds) and self._kinds[row] == KIND_COMMAND:
            if self._list.currentRow() != row:
                self._list.setCurrentRow(row)

    def _activate_current(self) -> bool:
        resolution = self.current_resolution()
        if resolution is None:
            return False
        if not resolution.enabled:
            self._update_status()
            return False
        self.accept()
        if self._on_execute is not None:
            self._on_execute(resolution, self._context)
        return True

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._move_current(1 if key == Qt.Key.Key_Down else -1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(watched, event)


__all__ = [
    "CommandPaletteDelegate",
    "CommandPaletteDialog",
    "KIND_COMMAND",
    "KIND_EMPTY",
    "KIND_HEADER",
    "ROLE_KIND",
    "ROLE_RESOLUTION",
    "ROLE_TEXT",
]
