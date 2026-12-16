"""Tag editor, merge confirmation, and the global tag manager dialog."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..tagging import (
    DEFAULT_TAG_COLOR,
    TAG_COLOR_CHOICES,
    TAG_KIND_SOURCE,
    TAG_KINDS,
    TAG_NAME_MAX_LENGTH,
    Tag,
    TagError,
    TagMergeResult,
    order_tag_tree,
)
from .dialog_utils import exec_and_release
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .tag_common import (
    color_display_name,
    group_tags_by_kind,
    make_color_icon,
    tag_error_text,
)
from .widgets import LanguageComboBox

if TYPE_CHECKING:
    from ..app import AppContext


def _split_aliases(text: str) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,，、;；\n]", text):
        value = " ".join(part.split())
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            cleaned.append(value)
    return cleaned


class TagEditorDialog(QDialog):
    """Create or edit a tag's name, DLsite kind, and color."""

    def __init__(
        self,
        context: AppContext,
        tag: Tag | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = context.tags
        self._tag = tag
        self.saved_tag: Tag | None = None
        self.setObjectName("tagEditorDialog")
        self.setWindowTitle(
            self._t("tag.editor.edit_title" if tag is not None else "tag.editor.new_title")
        )
        self.setModal(True)
        self.setMinimumSize(620, 600)
        self.resize(720, 680)
        self._build_ui()
        polish_endfield(self)

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(0)

        badge = QLabel(t("tag.editor.badge"), root)
        badge.setObjectName("eyebrow")
        layout.addWidget(badge)
        layout.addSpacing(2)
        title = QLabel(
            t("tag.editor.edit_title" if self._tag is not None else "tag.editor.new_title"),
            root,
        )
        title.setObjectName("playerHeaderTitle")
        layout.addWidget(title)
        layout.addSpacing(12)

        name_label = QLabel(t("tag.editor.name"), root)
        name_label.setObjectName("detailKey")
        layout.addWidget(name_label)
        layout.addSpacing(4)
        self._name_input = QLineEdit(root)
        self._name_input.setObjectName("metadataInput")
        self._name_input.setMaxLength(TAG_NAME_MAX_LENGTH)
        self._name_input.setPlaceholderText(t("tag.editor.name_placeholder"))
        self._name_input.setAccessibleName(t("tag.editor.name"))
        self._name_input.returnPressed.connect(self._submit)
        layout.addWidget(self._name_input)
        layout.addSpacing(11)

        kind_label = QLabel(t("tag.editor.kind"), root)
        kind_label.setObjectName("detailKey")
        layout.addWidget(kind_label)
        layout.addSpacing(4)
        self._kind_combo = LanguageComboBox(root)
        self._kind_combo.setObjectName("categoryCombo")
        self._kind_combo.setAccessibleName(t("tag.editor.kind"))
        for kind in TAG_KINDS:
            self._kind_combo.addItem(t(f"tag.kind.{kind}"), kind)
        self._kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        layout.addWidget(self._kind_combo)
        layout.addSpacing(4)
        self._kind_source_label = QLabel(root)
        self._kind_source_label.setObjectName("metadataHint")
        layout.addWidget(self._kind_source_label)
        layout.addSpacing(11)

        parent_label = QLabel(t("tag.editor.parent"), root)
        parent_label.setObjectName("detailKey")
        layout.addWidget(parent_label)
        layout.addSpacing(4)
        self._parent_combo = LanguageComboBox(root)
        self._parent_combo.setObjectName("categoryCombo")
        self._parent_combo.setAccessibleName(t("tag.editor.parent"))
        layout.addWidget(self._parent_combo)
        layout.addSpacing(11)

        color_label = QLabel(t("tag.editor.color"), root)
        color_label.setObjectName("detailKey")
        layout.addWidget(color_label)
        layout.addSpacing(4)
        self._color_combo = LanguageComboBox(root)
        self._color_combo.setObjectName("categoryCombo")
        self._color_combo.setAccessibleName(t("tag.editor.color"))
        for _name, value in TAG_COLOR_CHOICES:
            self._color_combo.addItem(
                make_color_icon(value, 14),
                f"{color_display_name(self._context.translator, value)} · {value.upper()}",
                value,
            )
        layout.addWidget(self._color_combo)
        layout.addSpacing(11)

        aliases_label = QLabel(t("tag.editor.aliases"), root)
        aliases_label.setObjectName("detailKey")
        layout.addWidget(aliases_label)
        layout.addSpacing(4)
        self._aliases_input = QLineEdit(root)
        self._aliases_input.setObjectName("metadataInput")
        self._aliases_input.setPlaceholderText(t("tag.editor.aliases_placeholder"))
        self._aliases_input.setAccessibleName(t("tag.editor.aliases"))
        layout.addWidget(self._aliases_input)
        layout.addSpacing(11)

        hint = QLabel(t("tag.editor.hint"), root)
        hint.setObjectName("metadataHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(8)
        self._error_label = QLabel("", root)
        self._error_label.setObjectName("metadataStatus")
        self._error_label.setWordWrap(True)
        set_text_tone(self._error_label, "danger")
        layout.addWidget(self._error_label)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(t("tag.editor.cancel"), root)
        cancel.setObjectName("secondaryButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._save_button = QPushButton(
            t("tag.editor.save" if self._tag is not None else "tag.editor.create"), root
        )
        self._save_button.setObjectName("primaryButton")
        self._save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_button.clicked.connect(self._submit)
        buttons.addWidget(self._save_button)
        layout.addLayout(buttons)

        if self._tag is not None:
            self._name_input.setText(self._tag.name)
            kind_index = self._kind_combo.findData(self._tag.kind)
            if kind_index >= 0:
                self._kind_combo.setCurrentIndex(kind_index)
            color_index = self._color_combo.findData(self._tag.color)
            if color_index < 0:
                # A custom color from a future API may not be in today's palette.
                self._color_combo.addItem(
                    make_color_icon(self._tag.color, 14),
                    f"{self._tag.color.upper()} · {self._tag.color.upper()}",
                    self._tag.color,
                )
                color_index = self._color_combo.count() - 1
            self._color_combo.setCurrentIndex(color_index)
            self._name_input.selectAll()
        else:
            self._color_combo.setCurrentIndex(max(0, self._color_combo.findData(DEFAULT_TAG_COLOR)))
        self._update_kind_source()
        if self._tag is not None:
            self._aliases_input.setText(", ".join(self._tag.aliases))
        self._refresh_parent_options()
        if self._tag is not None and self._tag.parent_id is not None:
            parent_index = self._parent_combo.findData(self._tag.parent_id)
            if parent_index >= 0:
                self._parent_combo.setCurrentIndex(parent_index)
        self._name_input.setFocus()

    def _on_kind_changed(self, *_args) -> None:
        self._update_kind_source()
        self._refresh_parent_options()

    def _update_kind_source(self, *_args) -> None:
        kind = self._kind_combo.currentData() or TAG_KINDS[0]
        self._kind_source_label.setText(
            self._t("tag.editor.kind_source", source=TAG_KIND_SOURCE.get(kind, kind))
        )

    def _refresh_parent_options(self) -> None:
        kind = self._kind_combo.currentData() or TAG_KINDS[0]
        previous = self._parent_combo.currentData() if self._parent_combo.count() else None
        self._parent_combo.blockSignals(True)
        self._parent_combo.clear()
        self._parent_combo.addItem(self._t("tag.editor.parent_none"), None)
        tags = [tag for tag in self._service.list_tags() if tag.kind == kind]
        excluded: set[int] = set()
        if self._tag is not None:
            excluded.add(self._tag.id)
            changed = True
            while changed:
                changed = False
                for candidate in tags:
                    if candidate.parent_id in excluded and candidate.id not in excluded:
                        excluded.add(candidate.id)
                        changed = True
        for tag, depth in order_tag_tree(tags):
            if tag.id in excluded:
                continue
            self._parent_combo.addItem("  " * depth + tag.name, tag.id)
        index = self._parent_combo.findData(previous)
        self._parent_combo.setCurrentIndex(index if index >= 0 else 0)
        self._parent_combo.blockSignals(False)

    def _submit(self) -> None:
        self._error_label.setText("")
        name = self._name_input.text()
        kind = self._kind_combo.currentData()
        color = self._color_combo.currentData()
        parent_id = self._parent_combo.currentData()
        requested_aliases = _split_aliases(self._aliases_input.text())
        self._aliases_input.setText(", ".join(requested_aliases))
        try:
            if self._tag is None:
                tag = self._service.create_tag(name, kind, color, parent_id=parent_id)
            else:
                tag = self._service.update_tag(
                    self._tag.id,
                    name=name,
                    kind=kind,
                    color=color,
                    parent_id=parent_id,
                )
            existing_aliases = set(tag.aliases)
            for alias in requested_aliases:
                if alias.casefold() not in {value.casefold() for value in existing_aliases}:
                    tag = self._service.add_tag_alias(tag.id, alias)
                    existing_aliases.add(alias)
            wanted = {alias.casefold() for alias in requested_aliases}
            for alias in list(tag.aliases):
                if alias.casefold() not in wanted:
                    tag = self._service.remove_tag_alias(tag.id, alias)
        except TagError as exc:
            self._error_label.setText(tag_error_text(self._context.translator, exc))
            return
        self.saved_tag = tag
        self.accept()


class MergeTagDialog(QDialog):
    """Move all source links to a chosen target tag and delete the source."""

    def __init__(
        self,
        context: AppContext,
        source: Tag,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = context.tags
        self._source = source
        self._tags = [tag for tag in self._service.list_tags() if tag.id != source.id]
        self.merge_result: TagMergeResult | None = None
        self.merged = False
        self.setObjectName("mergeTagDialog")
        self.setWindowTitle(self._t("tag.merge.title"))
        self.setModal(True)
        self.setMinimumSize(600, 400)
        self.resize(680, 460)
        self._build_ui()
        polish_endfield(self)
        self._update_explanation()

    @property
    def _selected_target(self) -> Tag | None:
        tag_id = self._target_combo.currentData()
        if tag_id is None:
            return None
        return next((tag for tag in self._tags if tag.id == tag_id), None)

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(0)

        badge = QLabel(t("tag.merge.badge"), root)
        badge.setObjectName("eyebrow")
        layout.addWidget(badge)
        layout.addSpacing(2)
        heading = QLabel(self._source.name, root)
        heading.setObjectName("playerHeaderTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        layout.addSpacing(10)

        source_label = QLabel(t("tag.merge.source", name=self._source.name), root)
        source_label.setObjectName("metadataHint")
        layout.addWidget(source_label)
        layout.addSpacing(12)

        target_label = QLabel(t("tag.merge.target"), root)
        target_label.setObjectName("detailKey")
        layout.addWidget(target_label)
        layout.addSpacing(4)
        self._target_combo = LanguageComboBox(root)
        self._target_combo.setObjectName("categoryCombo")
        self._target_combo.setAccessibleName(t("tag.merge.target"))
        for tag in self._tags:
            self._target_combo.addItem(
                make_color_icon(tag.color, 14),
                f"{tag.name} · {t(f'tag.kind.{tag.kind}')}",
                tag.id,
            )
        if not self._tags:
            self._target_combo.setEnabled(False)
        self._target_combo.currentIndexChanged.connect(self._update_explanation)
        layout.addWidget(self._target_combo)
        layout.addSpacing(12)

        self._explanation_label = QLabel(root)
        self._explanation_label.setObjectName("metadataHint")
        self._explanation_label.setWordWrap(True)
        layout.addWidget(self._explanation_label)
        layout.addSpacing(8)
        self._error_label = QLabel("", root)
        self._error_label.setObjectName("metadataStatus")
        set_text_tone(self._error_label, "danger")
        self._error_label.setWordWrap(True)
        layout.addWidget(self._error_label)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(t("tag.merge.cancel"), root)
        cancel.setObjectName("secondaryButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._confirm_button = QPushButton(t("tag.merge.confirm"), root)
        self._confirm_button.setObjectName("primaryButton")
        self._confirm_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._confirm_button.setEnabled(bool(self._tags))
        self._confirm_button.clicked.connect(self._submit)
        buttons.addWidget(self._confirm_button)
        layout.addLayout(buttons)

    def _update_explanation(self, *_args) -> None:
        target = self._selected_target
        if target is None:
            self._explanation_label.setText(self._t("tag.merge.no_target"))
            self._confirm_button.setEnabled(False)
            return
        self._explanation_label.setText(
            self._t(
                "tag.merge.explain",
                source=self._source.name,
                target=target.name,
                count=self._source.usage_count,
            )
        )
        self._confirm_button.setEnabled(True)

    def _submit(self) -> None:
        target = self._selected_target
        if target is None:
            return
        self._error_label.setText("")
        try:
            result = self._service.merge_tags(self._source.id, target.id)
        except TagError as exc:
            self._error_label.setText(tag_error_text(self._context.translator, exc))
            return
        self.merge_result = result
        self.merged = True
        self.accept()


class TagManagerDialog(QDialog):
    """Global tag CRUD and merge dialog grouped by DLsite kind."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = context.tags
        self._tags: list[Tag] = []
        self._rows: dict[int, int] = {}
        self._selected_tag_id: int | None = None
        self.setObjectName("tagManagerDialog")
        self.setWindowTitle(self._t("tag.manage.window_title"))
        self.setModal(True)
        self.setMinimumSize(760, 580)
        self.resize(860, 660)
        self._build_ui()
        polish_endfield(self)
        self._reload_tags()

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(26, 20, 26, 22)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        badge = QLabel(t("tag.manage.badge"), root)
        badge.setObjectName("eyebrow")
        title = QLabel(t("tag.manage.window_title"), root)
        title.setObjectName("playerHeaderTitle")
        heading.addWidget(badge)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        close_button = QPushButton(t("tag.manage.close"), root)
        close_button.setObjectName("secondaryButton")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.clicked.connect(self.accept)
        header.addWidget(close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        layout.addSpacing(8)

        intro = QLabel(t("tag.manage.intro"), root)
        intro.setObjectName("metadataHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(8)
        self._summary_label = QLabel("", root)
        self._summary_label.setObjectName("resultsLabel")
        layout.addWidget(self._summary_label)
        layout.addSpacing(8)

        self._list = QListWidget(root)
        self._list.setObjectName("tagList")
        self._list.setAccessibleName(t("tag.manage.window_title"))
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setWordWrap(True)
        self._list.currentItemChanged.connect(self._on_current_changed)
        self._list.itemDoubleClicked.connect(self._on_item_activated)
        layout.addWidget(self._list, 1)
        layout.addSpacing(7)

        self._status_label = QLabel("", root)
        self._status_label.setObjectName("metadataStatus")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)
        layout.addSpacing(8)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._new_button = QPushButton(t("tag.manage.new"), root)
        self._new_button.setObjectName("primaryButton")
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self._on_new)
        actions.addWidget(self._new_button)
        self._edit_button = QPushButton(t("tag.manage.edit"), root)
        self._edit_button.setObjectName("secondaryButton")
        self._edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._edit_button.clicked.connect(self._on_edit)
        actions.addWidget(self._edit_button)
        self._merge_button = QPushButton(t("tag.manage.merge"), root)
        self._merge_button.setObjectName("secondaryButton")
        self._merge_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._merge_button.clicked.connect(self._on_merge)
        actions.addWidget(self._merge_button)
        self._delete_button = QPushButton(t("tag.manage.delete"), root)
        self._delete_button.setObjectName("secondaryButton")
        self._delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_button.clicked.connect(self._on_delete)
        actions.addWidget(self._delete_button)
        actions.addStretch(1)
        layout.addLayout(actions)

    def _reload_tags(self) -> None:
        t = self._t
        previous = self._selected_tag_id
        self._tags = self._service.list_tags()
        self._rows = {}
        self._list.blockSignals(True)
        self._list.clear()
        if not self._tags:
            placeholder = QListWidgetItem(t("tag.manage.empty"))
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(placeholder)
        else:
            for kind, tags in group_tags_by_kind(self._tags):
                header = QListWidgetItem(
                    t(
                        "tag.kind.with_source",
                        label=t(f"tag.kind.{kind}"),
                        source=TAG_KIND_SOURCE[kind],
                    )
                )
                header.setFlags(Qt.ItemFlag.ItemIsEnabled)
                header.setData(Qt.ItemDataRole.UserRole, None)
                font = header.font()
                font.setBold(True)
                header.setFont(font)
                header.setForeground(QColor("#8fb5ca"))
                self._list.addItem(header)
                for tag, depth in order_tag_tree(tags):
                    if tag.bookmark_count:
                        label = t(
                            "tag.manage.item_label_with_bookmarks",
                            name=tag.name,
                            count=tag.total_count,
                            bookmarks=tag.bookmark_count,
                        )
                    else:
                        label = t(
                            "tag.manage.item_label",
                            name=tag.name,
                            count=tag.total_count,
                        )
                    if depth:
                        label = "    " * depth + "└ " + label
                    item = QListWidgetItem(
                        make_color_icon(tag.color, 12),
                        label,
                    )
                    item.setData(Qt.ItemDataRole.UserRole, tag.id)
                    tooltip = t(
                        "tag.manage.item_tooltip",
                        kind=t(f"tag.kind.{tag.kind}"),
                        manual=tag.manual_count,
                        metadata=tag.metadata_count,
                        bookmarks=tag.bookmark_count,
                    )
                    if tag.aliases:
                        tooltip += "\n" + t(
                            "tag.manage.item_alias_tooltip", aliases=", ".join(tag.aliases)
                        )
                    item.setToolTip(tooltip)
                    self._list.addItem(item)
                    self._rows[tag.id] = self._list.row(item)
        target_row = self._rows.get(previous) if previous is not None else None
        if target_row is None and self._rows:
            target_row = min(self._rows.values())
        if target_row is not None:
            self._list.setCurrentRow(target_row)
        self._list.blockSignals(False)
        self._on_current_changed()
        self._summary_label.setText(
            t(
                "tag.manage.summary",
                count=len(self._tags),
                links=sum(tag.usage_count for tag in self._tags),
            )
        )

    def _selected_tag(self) -> Tag | None:
        if self._selected_tag_id is None:
            return None
        return next((tag for tag in self._tags if tag.id == self._selected_tag_id), None)

    def _on_current_changed(self, *_args) -> None:
        current = self._list.currentItem()
        tag_id = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        self._selected_tag_id = int(tag_id) if tag_id is not None else None
        has_selection = self._selected_tag() is not None
        self._edit_button.setEnabled(has_selection)
        self._delete_button.setEnabled(has_selection)
        self._merge_button.setEnabled(has_selection and len(self._tags) >= 2)

    def _on_item_activated(self, _item: QListWidgetItem) -> None:
        if self._selected_tag() is not None:
            self._on_edit()

    def _set_status(self, text: str, *, error: bool = False) -> None:
        set_text_tone(self._status_label, "danger" if error else "ink")
        self._status_label.setText(text)

    def _on_new(self) -> None:
        self._set_status("")
        editor = TagEditorDialog(self._context, None, self)
        if exec_and_release(editor) and editor.saved_tag is not None:
            self._selected_tag_id = editor.saved_tag.id
            self._reload_tags()
            self._set_status(self._t("tag.manage.updated"))

    def _on_edit(self) -> None:
        tag = self._selected_tag()
        if tag is None:
            return
        self._set_status("")
        editor = TagEditorDialog(self._context, tag, self)
        if exec_and_release(editor) and editor.saved_tag is not None:
            self._selected_tag_id = editor.saved_tag.id
            self._reload_tags()
            self._set_status(self._t("tag.manage.updated"))

    def _on_merge(self) -> None:
        source = self._selected_tag()
        if source is None:
            return
        self._set_status("")
        if len(self._tags) < 2:
            self._set_status(self._t("tag.merge.no_target"), error=True)
            return
        dialog = MergeTagDialog(self._context, source, self)
        if exec_and_release(dialog) and dialog.merged and dialog.merge_result is not None:
            target = self._service.get_tag(dialog.merge_result.target_id)
            self._selected_tag_id = target.id
            self._reload_tags()
            self._set_status(
                self._t(
                    "tag.manage.merge_success",
                    source=source.name,
                    target=target.name,
                    manual=dialog.merge_result.moved_manual,
                    metadata=dialog.merge_result.moved_metadata,
                    bookmarks=dialog.merge_result.moved_bookmark_links,
                )
            )

    def _on_delete(self) -> None:
        tag = self._selected_tag()
        if tag is None:
            return
        self._set_status("")
        answer = QMessageBox.question(
            self,
            self._t("tag.manage.delete_confirm_title"),
            self._t("tag.manage.delete_confirm", name=tag.name, count=tag.usage_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.delete_tag(tag.id)
        except TagError as exc:
            self._set_status(tag_error_text(self._context.translator, exc), error=True)
            return
        self._selected_tag_id = None
        self._reload_tags()
        self._set_status(self._t("tag.manage.updated"))
