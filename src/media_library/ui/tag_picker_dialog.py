"""Dialogs for editing one item's tags, bulk-adding tags, and filtering by tags."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..library import LibraryItem
from ..tagging import TagError, order_tag_tree
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .tag_common import group_tags_by_kind, make_color_icon, tag_error_text

if TYPE_CHECKING:
    from ..app import AppContext


def _filter_year(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1000 <= value <= 9999 else None


def _filter_text(value: object) -> str:
    return " ".join(str(value).split()) if isinstance(value, str) else ""


def _parse_filter_year(text: str) -> int | None:
    raw = text.strip()
    if len(raw) != 4 or not raw.isdigit():
        return None
    value = int(raw)
    return value if 1000 <= value <= 9999 else None


class TagAssignmentDialog(QDialog):
    """Single-item manual tag editor or multi-item additive tag picker."""

    def __init__(
        self,
        context: AppContext,
        items: Sequence[LibraryItem],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        item_list = list(items)
        if not item_list:
            raise ValueError("At least one library item is required.")
        self._context = context
        self._t = context.translator.tr
        self._service = context.tags
        self._items = item_list
        self._single = len(item_list) == 1
        self._tags = self._service.list_tags()
        self._checks: dict[int, QCheckBox] = {}
        self._read_only_tag_ids: set[int] = set()
        self._item_tag_ids: set[int] = set()
        self.saved = False
        if self._single:
            item_tags = self._service.tags_for_item(item_list[0].id)
            self._item_tag_ids = {tag.id for tag in item_tags}
            self._read_only_tag_ids = {tag.id for tag in item_tags if tag.is_metadata}

        self.setObjectName("tagAssignmentDialog")
        self.setWindowTitle(
            self._t("tag.assign.edit_title", title=item_list[0].effective_title)
            if self._single
            else self._t("tag.assign.bulk_title")
        )
        self.setModal(True)
        self.setMinimumSize(620, 540)
        self.resize(700, 640)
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

        badge = QLabel(
            t("tag.assign.badge_single" if self._single else "tag.assign.badge_bulk"),
            root,
        )
        badge.setObjectName("eyebrow")
        layout.addWidget(badge)
        layout.addSpacing(2)
        self._title_label = QLabel(
            t("tag.assign.edit_title", title=self._items[0].effective_title)
            if self._single
            else t("tag.assign.bulk_title"),
            root,
        )
        self._title_label.setObjectName("playerHeaderTitle")
        self._title_label.setWordWrap(True)
        layout.addWidget(self._title_label)
        layout.addSpacing(8)
        intro_text = (
            t("tag.assign.single_intro")
            if self._single
            else t("tag.assign.bulk_intro", count=len(self._items))
        )
        self._intro_label = QLabel(intro_text, root)
        self._intro_label.setObjectName("metadataHint")
        self._intro_label.setWordWrap(True)
        layout.addWidget(self._intro_label)
        layout.addSpacing(10)
        if not self._single:
            mode_row = QHBoxLayout()
            mode_row.setSpacing(10)
            mode_label = QLabel(t("tag.assign.mode_label"), root)
            mode_label.setObjectName("detailKey")
            mode_row.addWidget(mode_label)
            self._bulk_mode_group = QButtonGroup(self)
            self._bulk_add_radio = QRadioButton(t("tag.assign.mode_add"), root)
            self._bulk_remove_radio = QRadioButton(t("tag.assign.mode_remove"), root)
            for radio in (self._bulk_add_radio, self._bulk_remove_radio):
                radio.setObjectName("tagMatchRadio")
                radio.setCursor(Qt.CursorShape.PointingHandCursor)
                self._bulk_mode_group.addButton(radio)
                mode_row.addWidget(radio)
                mode_row.addSpacing(12)
            self._bulk_add_radio.setChecked(True)
            mode_row.addStretch(1)
            layout.addLayout(mode_row)
            layout.addSpacing(10)

        self._scroll = QScrollArea(root)
        self._scroll.setObjectName("detailScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("root")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        groups_layout = QVBoxLayout(content)
        groups_layout.setContentsMargins(4, 4, 10, 4)
        groups_layout.setSpacing(0)
        if not self._tags:
            empty = QLabel(t("tag.assign.empty"), content)
            empty.setObjectName("metadataHint")
            empty.setWordWrap(True)
            groups_layout.addWidget(empty)
        for kind, tags in group_tags_by_kind(self._tags):
            heading = QLabel(t(f"tag.kind.{kind}"), content)
            heading.setObjectName("sectionHeading")
            groups_layout.addWidget(heading)
            groups_layout.addSpacing(4)
            for tag, depth in order_tag_tree(tags):
                display_name = ("    " * depth + ("└ " if depth else "")) + tag.name
                checkbox = QCheckBox(display_name, content)
                checkbox.setIcon(make_color_icon(tag.color, 12))
                checkbox.setIconSize(QSize(12, 12))
                checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
                if tag.aliases:
                    checkbox.setToolTip(
                        t("tag.assign.alias_tooltip", aliases=", ".join(tag.aliases))
                    )
                if self._single:
                    checked = tag.id in self._item_tag_ids
                    if tag.id in self._read_only_tag_ids:
                        checkbox.setChecked(True)
                        checkbox.setEnabled(False)
                        checkbox.setText(display_name + t("tag.assign.metadata_suffix"))
                        checkbox.setToolTip(t("tag.assign.metadata_tooltip"))
                    else:
                        checkbox.setChecked(checked)
                else:
                    checkbox.setChecked(False)
                groups_layout.addWidget(checkbox)
                self._checks[tag.id] = checkbox
            groups_layout.addSpacing(10)
        groups_layout.addStretch(1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)
        layout.addSpacing(8)

        self._error_label = QLabel("", root)
        self._error_label.setObjectName("metadataStatus")
        set_text_tone(self._error_label, "attention")
        self._error_label.setWordWrap(True)
        layout.addWidget(self._error_label)
        layout.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(t("tag.assign.cancel"), root)
        cancel.setObjectName("secondaryButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._apply_button = QPushButton(
            t("tag.assign.save" if self._single else "tag.assign.apply_bulk"), root
        )
        self._apply_button.setObjectName("primaryButton")
        self._apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_button.setEnabled(bool(self._tags))
        self._apply_button.clicked.connect(self._submit)
        buttons.addWidget(self._apply_button)
        layout.addLayout(buttons)
        if not self._single:
            self._bulk_add_radio.toggled.connect(self._on_bulk_mode_changed)
            self._on_bulk_mode_changed()

    def _on_bulk_mode_changed(self, *_args) -> None:
        if self._single:
            return
        remove = self._bulk_remove_radio.isChecked()
        self._title_label.setText(
            self._t("tag.assign.bulk_remove_title" if remove else "tag.assign.bulk_title")
        )
        self.setWindowTitle(
            self._t("tag.assign.bulk_remove_title" if remove else "tag.assign.bulk_title")
        )
        self._intro_label.setText(
            self._t(
                "tag.assign.bulk_remove_intro" if remove else "tag.assign.bulk_intro",
                count=len(self._items),
            )
        )
        self._apply_button.setText(
            self._t("tag.assign.apply_bulk_remove" if remove else "tag.assign.apply_bulk")
        )

    def _submit(self) -> None:
        self._error_label.setText("")
        if not self._tags:
            return
        if self._single:
            item = self._items[0]
            try:
                for tag in self._tags:
                    if tag.id in self._read_only_tag_ids:
                        continue
                    if self._checks[tag.id].isChecked():
                        self._service.add_tags_to_items([item.id], [tag.id])
                    else:
                        self._service.remove_tags_from_items([item.id], [tag.id])
            except TagError as exc:
                self._error_label.setText(tag_error_text(self._context.translator, exc))
                return
        else:
            selected = [tag.id for tag in self._tags if self._checks[tag.id].isChecked()]
            if not selected:
                self._error_label.setText(self._t("tag.assign.choose_tag"))
                return
            item_ids = [item.id for item in self._items]
            try:
                if self._bulk_remove_radio.isChecked():
                    self._service.remove_tags_from_items(item_ids, selected, origin="manual")
                else:
                    self._service.add_tags_to_items(item_ids, selected)
            except TagError as exc:
                self._error_label.setText(tag_error_text(self._context.translator, exc))
                return
        self.saved = True
        self.accept()


class TagFilterDialog(QDialog):
    """Pick tags and choose whether any or all must match."""

    def __init__(
        self,
        context: AppContext,
        selected_ids: Sequence[int] = (),
        match_mode: str = "any",
        parent: QWidget | None = None,
        *,
        advanced: dict[str, object] | None = None,
        advanced_enabled: bool = True,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = context.tags
        self._tags = self._service.list_tags()
        self._initial_selected = {int(tag_id) for tag_id in selected_ids}
        self._checks: dict[int, QCheckBox] = {}
        self.selected_tag_ids: tuple[int, ...] = ()
        self.match_mode = match_mode if match_mode in ("any", "all") else "any"
        self._advanced_enabled = bool(advanced_enabled)
        values = advanced if isinstance(advanced, dict) else {}
        self.rating_min = 0
        raw_rating = values.get("rating_min", 0)
        if isinstance(raw_rating, int) and not isinstance(raw_rating, bool):
            self.rating_min = max(0, min(5, raw_rating))
        self.year_from = _filter_year(values.get("year_from"))
        self.year_to = _filter_year(values.get("year_to"))
        self.creator = _filter_text(values.get("creator"))
        self.artists = _filter_text(values.get("artists"))
        self.voice_actors = _filter_text(values.get("voice_actors"))
        availability = values.get("availability", "all")
        self.availability = (
            str(availability)
            if availability in {"all", "available", "offline", "missing"}
            else "all"
        )
        completion = values.get("completion", "all")
        self.completion = (
            str(completion) if completion in {"all", "finished", "unfinished"} else "all"
        )
        self.setObjectName("tagFilterDialog")
        self.setWindowTitle(self._t("tag.filter.title"))
        self.setModal(True)
        self.setMinimumSize(660, 680)
        self.resize(780, 780)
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

        badge = QLabel(t("tag.filter.badge"), root)
        badge.setObjectName("eyebrow")
        layout.addWidget(badge)
        layout.addSpacing(2)
        title = QLabel(t("tag.filter.title"), root)
        title.setObjectName("playerHeaderTitle")
        layout.addWidget(title)
        layout.addSpacing(8)
        intro = QLabel(t("tag.filter.intro"), root)
        intro.setObjectName("metadataHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(10)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        mode_label = QLabel(t("tag.filter.match_label"), root)
        mode_label.setObjectName("detailKey")
        mode_row.addWidget(mode_label)
        self._mode_group = QButtonGroup(self)
        self._any_radio = QRadioButton(t("tag.filter.match_any"), root)
        self._all_radio = QRadioButton(t("tag.filter.match_all"), root)
        for radio in (self._any_radio, self._all_radio):
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            radio.setObjectName("tagMatchRadio")
            self._mode_group.addButton(radio)
            mode_row.addWidget(radio)
            mode_row.addSpacing(12)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)
        layout.addSpacing(10)
        if self.match_mode == "all":
            self._all_radio.setChecked(True)
        else:
            self._any_radio.setChecked(True)

        self._scroll = QScrollArea(root)
        self._scroll.setObjectName("detailScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("root")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        groups_layout = QVBoxLayout(content)
        groups_layout.setContentsMargins(4, 4, 10, 4)
        groups_layout.setSpacing(0)
        if not self._tags:
            empty = QLabel(t("tag.filter.empty"), content)
            empty.setObjectName("metadataHint")
            empty.setWordWrap(True)
            groups_layout.addWidget(empty)
        for kind, tags in group_tags_by_kind(self._tags):
            heading = QLabel(t(f"tag.kind.{kind}"), content)
            heading.setObjectName("sectionHeading")
            groups_layout.addWidget(heading)
            groups_layout.addSpacing(4)
            for tag, depth in order_tag_tree(tags):
                display_name = ("    " * depth + ("└ " if depth else "")) + tag.name
                checkbox = QCheckBox(display_name, content)
                checkbox.setIcon(make_color_icon(tag.color, 12))
                checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
                checkbox.setChecked(tag.id in self._initial_selected)
                if tag.aliases:
                    checkbox.setToolTip(
                        t("tag.assign.alias_tooltip", aliases=", ".join(tag.aliases))
                    )
                groups_layout.addWidget(checkbox)
                self._checks[tag.id] = checkbox
            groups_layout.addSpacing(10)
        groups_layout.addStretch(1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)
        layout.addSpacing(8)

        advanced_heading = QLabel(t("filter.advanced.heading"), root)
        advanced_heading.setObjectName("sectionHeading")
        layout.addWidget(advanced_heading)
        layout.addSpacing(4)
        advanced_grid = QGridLayout()
        advanced_grid.setHorizontalSpacing(12)
        advanced_grid.setVerticalSpacing(4)

        def field_label(key: str) -> QLabel:
            label = QLabel(t(key), root)
            label.setObjectName("detailKey")
            return label

        self._rating_filter_combo = QComboBox(root)
        self._rating_filter_combo.setObjectName("categoryCombo")
        self._rating_filter_combo.setAccessibleName(t("filter.rating.label"))
        self._rating_filter_combo.addItem(t("filter.rating.any"), 0)
        for stars in range(1, 6):
            self._rating_filter_combo.addItem(t("filter.rating.at_least", value=stars), stars)
        self._rating_filter_combo.setCurrentIndex(
            max(0, self._rating_filter_combo.findData(self.rating_min))
        )

        self._year_from_edit = QLineEdit(root)
        self._year_from_edit.setObjectName("metadataInput")
        self._year_from_edit.setMaxLength(4)
        self._year_from_edit.setValidator(QIntValidator(1000, 9999, self))
        self._year_from_edit.setPlaceholderText(t("filter.year.from_placeholder"))
        self._year_from_edit.setText(str(self.year_from) if self.year_from is not None else "")
        self._year_to_edit = QLineEdit(root)
        self._year_to_edit.setObjectName("metadataInput")
        self._year_to_edit.setMaxLength(4)
        self._year_to_edit.setValidator(QIntValidator(1000, 9999, self))
        self._year_to_edit.setPlaceholderText(t("filter.year.to_placeholder"))
        self._year_to_edit.setText(str(self.year_to) if self.year_to is not None else "")
        year_row = QHBoxLayout()
        year_row.setSpacing(6)
        year_row.addWidget(self._year_from_edit)
        dash = QLabel("–", root)
        dash.setObjectName("metadataHint")
        year_row.addWidget(dash)
        year_row.addWidget(self._year_to_edit)

        self._availability_combo = QComboBox(root)
        self._availability_combo.setObjectName("categoryCombo")
        self._availability_combo.setAccessibleName(t("filter.availability.label"))
        for key in ("all", "available", "offline", "missing"):
            self._availability_combo.addItem(t(f"filter.availability.{key}"), key)
        self._availability_combo.setCurrentIndex(
            max(0, self._availability_combo.findData(self.availability))
        )

        self._completion_combo = QComboBox(root)
        self._completion_combo.setObjectName("categoryCombo")
        self._completion_combo.setAccessibleName(t("filter.completion.label"))
        for key in ("all", "finished", "unfinished"):
            self._completion_combo.addItem(t(f"filter.completion.{key}"), key)
        self._completion_combo.setCurrentIndex(
            max(0, self._completion_combo.findData(self.completion))
        )

        advanced_grid.addWidget(field_label("filter.rating.label"), 0, 0)
        advanced_grid.addWidget(field_label("filter.year.label"), 0, 1)
        advanced_grid.addWidget(field_label("filter.availability.label"), 0, 2)
        advanced_grid.addWidget(self._rating_filter_combo, 1, 0)
        advanced_grid.addLayout(year_row, 1, 1)
        advanced_grid.addWidget(self._availability_combo, 1, 2)

        self._creator_input = QLineEdit(root)
        self._creator_input.setObjectName("metadataInput")
        self._creator_input.setPlaceholderText(t("filter.placeholder.contains"))
        self._creator_input.setText(self.creator)
        self._artists_input = QLineEdit(root)
        self._artists_input.setObjectName("metadataInput")
        self._artists_input.setPlaceholderText(t("filter.placeholder.contains"))
        self._artists_input.setText(self.artists)
        self._voice_actors_input = QLineEdit(root)
        self._voice_actors_input.setObjectName("metadataInput")
        self._voice_actors_input.setPlaceholderText(t("filter.placeholder.contains"))
        self._voice_actors_input.setText(self.voice_actors)
        advanced_grid.addWidget(field_label("filter.creator.label"), 2, 0)
        advanced_grid.addWidget(field_label("filter.artists.label"), 2, 1)
        advanced_grid.addWidget(field_label("filter.voice_actors.label"), 2, 2)
        advanced_grid.addWidget(self._creator_input, 3, 0)
        advanced_grid.addWidget(self._artists_input, 3, 1)
        advanced_grid.addWidget(self._voice_actors_input, 3, 2)
        advanced_grid.addWidget(field_label("filter.completion.label"), 4, 0)
        advanced_grid.addWidget(self._completion_combo, 5, 0)
        layout.addLayout(advanced_grid)
        self._advanced_widgets = (
            self._rating_filter_combo,
            self._year_from_edit,
            self._year_to_edit,
            self._availability_combo,
            self._completion_combo,
            self._creator_input,
            self._artists_input,
            self._voice_actors_input,
        )
        if not self._advanced_enabled:
            for widget in self._advanced_widgets:
                widget.setEnabled(False)
                widget.setToolTip(t("filter.advanced.disabled_bookmark"))
        layout.addSpacing(8)

        buttons = QHBoxLayout()
        clear = QPushButton(t("tag.filter.clear"), root)
        clear.setObjectName("secondaryButton")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear_checks)
        buttons.addWidget(clear)
        buttons.addStretch(1)
        cancel = QPushButton(t("tag.filter.cancel"), root)
        cancel.setObjectName("secondaryButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._apply_button = QPushButton(t("tag.filter.apply"), root)
        self._apply_button.setObjectName("primaryButton")
        self._apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_button.clicked.connect(self._apply)
        buttons.addWidget(self._apply_button)
        layout.addLayout(buttons)

    def _clear_checks(self) -> None:
        for checkbox in self._checks.values():
            checkbox.setChecked(False)
        if self._advanced_enabled:
            self._rating_filter_combo.setCurrentIndex(0)
            self._year_from_edit.clear()
            self._year_to_edit.clear()
            self._availability_combo.setCurrentIndex(
                max(0, self._availability_combo.findData("all"))
            )
            self._completion_combo.setCurrentIndex(max(0, self._completion_combo.findData("all")))
            self._creator_input.clear()
            self._artists_input.clear()
            self._voice_actors_input.clear()

    def _apply(self) -> None:
        self.selected_tag_ids = tuple(
            tag.id for tag in self._tags if self._checks[tag.id].isChecked()
        )
        self.match_mode = "all" if self._all_radio.isChecked() else "any"
        if self._advanced_enabled:
            self.rating_min = int(self._rating_filter_combo.currentData() or 0)
            self.year_from = _parse_filter_year(self._year_from_edit.text())
            self.year_to = _parse_filter_year(self._year_to_edit.text())
            if (
                self.year_from is not None
                and self.year_to is not None
                and self.year_from > self.year_to
            ):
                self.year_from, self.year_to = self.year_to, self.year_from
            self.creator = self._creator_input.text().strip()
            self.artists = self._artists_input.text().strip()
            self.voice_actors = self._voice_actors_input.text().strip()
            self.availability = str(self._availability_combo.currentData() or "all")
            self.completion = str(self._completion_combo.currentData() or "all")
        self.accept()
