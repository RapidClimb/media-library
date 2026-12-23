"""F1 shortcut help built directly from the shared CommandRegistry."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QModelIndex, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .command_registry import SURFACE_HELP, CommandRegistry
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader
from .endfield import token_color
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton
from .paint_kit import SPACE_SCALE as S
from .paint_kit import text_width, ui_font, widget_theme

ROLE_GROUP = int(Qt.ItemDataRole.UserRole) + 1
ROLE_SHORTCUT = int(Qt.ItemDataRole.UserRole) + 2


class ShortcutHelpDialog(CenteredDialog):
    """Grouped shortcut reference; never keeps a hand-written second list."""

    def __init__(
        self,
        registry: CommandRegistry,
        t: Callable[..., str],
        _window=None,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._t = t
        self._groups: list[str] = []
        self._rows: list[tuple[str, str, str]] = []
        self.setObjectName("shortcutHelpDialog")
        self.setWindowTitle(t("command.help.title"))
        self.setModal(True)
        self.setMinimumSize(540, 440)
        self.resize(640, 580)
        self._build_ui()
        polish_endfield(self)

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(S["xl"], S["xl"], S["xl"], S["xl"])
        layout.setSpacing(S["md"])

        close_button = ChamferButton(self)
        close_button.setObjectName("secondaryButton")
        close_button.setText(t("command.help.close"))
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.accept)
        header = DialogHeader(
            self,
            eyebrow=t("command.help.badge"),
            title=t("command.help.title"),
            description=t("command.help.description"),
            trailing=close_button,
        )
        header.add_to(layout)

        self._tree = QTreeWidget(self)
        self._tree.setObjectName("shortcutHelpTree")
        self._tree.setColumnCount(2)
        self._tree.setHeaderHidden(True)
        self._tree.setRootIsDecorated(False)
        self._tree.setIndentation(0)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._tree.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tree.setAccessibleName(t("command.help.title"))
        self._tree.setAccessibleDescription(t("command.help.description"))
        header_view = self._tree.header()
        header_view.setStretchLastSection(False)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        layout.addWidget(self._tree, 1)
        self._populate_tree()

    def _populate_tree(self) -> None:
        t = self._t
        theme = widget_theme(self)
        title_color = QColor(token_color("ink", theme))
        muted_color = QColor(token_color("ink2", theme))
        group_font = ui_font(11, 700, width=125)
        title_font = ui_font(13, 500)
        shortcut_font = ui_font(12, 600, width=125)

        self._tree.clear()
        self._groups = []
        self._rows = []
        for group, specs in self._registry.grouped(SURFACE_HELP):
            entries = [spec for spec in specs if spec.shortcut]
            if not entries:
                continue
            group_label = self._registry.group_label(group)
            self._groups.append(group)
            group_item = QTreeWidgetItem(self._tree, [group_label, ""])
            group_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            group_item.setFirstColumnSpanned(True)
            group_item.setFont(0, group_font)
            group_item.setForeground(0, muted_color)
            group_item.setSizeHint(0, QSize(0, 32))
            group_item.setData(0, ROLE_GROUP, group)
            group_item.setData(0, Qt.ItemDataRole.AccessibleTextRole, group_label)
            for spec in entries:
                resolution = self._registry.resolve(spec)
                child = QTreeWidgetItem(group_item, [resolution.title, spec.shortcut])
                child.setFlags(Qt.ItemFlag.ItemIsEnabled)
                child.setFont(0, title_font)
                child.setFont(1, shortcut_font)
                child.setForeground(0, title_color)
                child.setForeground(1, muted_color)
                child.setTextAlignment(
                    1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                child.setSizeHint(0, QSize(0, 30))
                child.setSizeHint(1, QSize(0, 30))
                child.setData(0, ROLE_GROUP, group)
                child.setData(1, ROLE_SHORTCUT, spec.shortcut)
                child.setData(
                    0,
                    Qt.ItemDataRole.AccessibleTextRole,
                    f"{resolution.title} {spec.shortcut}",
                )
                self._rows.append((group, resolution.title, spec.shortcut))
        self._tree.expandAll()
        shortcut_width = 120
        for _group, _title, shortcut in self._rows:
            shortcut_width = max(shortcut_width, text_width(shortcut, shortcut_font) + 28)
        self._tree.setColumnWidth(1, shortcut_width)
        self._tree.setCurrentIndex(QModelIndex())
        self._tree.clearSelection()
        self._tree.setToolTip(t("command.palette.hint"))

    # ------------------------------------------------------------------ data
    @property
    def tree(self) -> QTreeWidget:
        return self._tree

    def groups(self) -> list[str]:
        return list(self._groups)

    def shortcut_rows(self) -> list[tuple[str, str, str]]:
        return list(self._rows)

    def rendered_shortcuts(self) -> list[str]:
        return [row[2] for row in self._rows]

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._tree.setFocus(Qt.FocusReason.PopupFocusReason)


__all__ = ["ShortcutHelpDialog"]
