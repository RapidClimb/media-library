"""Create/edit dialog for website bookmarks and their local icon/tags."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..bookmarks import (
    BOOKMARK_DESCRIPTION_MAX_LENGTH,
    BOOKMARK_TITLE_MAX_LENGTH,
    BOOKMARK_URL_MAX_LENGTH,
    Bookmark,
    BookmarkError,
)
from ..tagging import TagError
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import CoverLabel
from .tag_common import group_tags_by_kind, make_color_icon, tag_error_text

if TYPE_CHECKING:
    from ..app import AppContext

_ERROR_MAX_LENGTHS = {
    "bookmark.error.url_too_long": BOOKMARK_URL_MAX_LENGTH,
    "bookmark.error.title_too_long": BOOKMARK_TITLE_MAX_LENGTH,
    "bookmark.error.description_too_long": BOOKMARK_DESCRIPTION_MAX_LENGTH,
}


def bookmark_error_text(context: AppContext, exc: Exception) -> str:
    t = context.translator.tr
    if isinstance(exc, BookmarkError) and exc.code:
        maximum = _ERROR_MAX_LENGTHS.get(exc.code, 0)
        return t(exc.code, max=maximum)
    if isinstance(exc, TagError):
        return tag_error_text(context.translator, exc)
    return t("bookmark.error.generic", detail=str(exc))


class BookmarkDialog(QDialog):
    """Store only URL, title, icon, description, and tags; never fetch the page."""

    def __init__(
        self,
        context: AppContext,
        bookmark: Bookmark | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._service = context.bookmarks
        self._bookmark = bookmark
        self._tags = context.tags.list_tags()
        self._tag_checks: dict[int, QCheckBox] = {}
        self._icon_filename: str | None = bookmark.icon_filename if bookmark else None
        self._pending_icons: set[str] = set()
        self.saved_bookmark: Bookmark | None = None
        self.setObjectName("bookmarkDialog")
        self.setWindowTitle(
            self._t(
                "bookmark.dialog.edit_title"
                if bookmark is not None
                else "bookmark.dialog.new_title"
            )
        )
        self.setModal(True)
        self.setMinimumSize(680, 640)
        self.resize(760, 720)
        self._build_ui()
        polish_endfield(self)
        if bookmark is not None:
            self._url_input.setText(bookmark.url)
            self._title_input.setText(bookmark.title)
            self._description_input.setPlainText(bookmark.description)
        self._update_icon_preview()
        self._url_input.setFocus()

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

        badge = QLabel(t("bookmark.dialog.badge"), root)
        badge.setObjectName("eyebrow")
        layout.addWidget(badge)
        layout.addSpacing(2)
        self._heading = QLabel(
            t(
                "bookmark.dialog.edit_title"
                if self._bookmark is not None
                else "bookmark.dialog.new_title"
            ),
            root,
        )
        self._heading.setObjectName("playerHeaderTitle")
        layout.addWidget(self._heading)
        layout.addSpacing(6)
        hint = QLabel(t("bookmark.dialog.hint"), root)
        hint.setObjectName("metadataHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(10)

        url_label = QLabel(t("bookmark.field.url"), root)
        url_label.setObjectName("detailKey")
        layout.addWidget(url_label)
        layout.addSpacing(3)
        self._url_input = QLineEdit(root)
        self._url_input.setObjectName("metadataLookupInput")
        self._url_input.setMaxLength(BOOKMARK_URL_MAX_LENGTH + 100)
        self._url_input.setPlaceholderText(t("bookmark.url.placeholder"))
        self._url_input.setAccessibleName(t("bookmark.field.url"))
        layout.addWidget(self._url_input)
        layout.addSpacing(8)

        title_label = QLabel(t("bookmark.field.title"), root)
        title_label.setObjectName("detailKey")
        layout.addWidget(title_label)
        layout.addSpacing(3)
        self._title_input = QLineEdit(root)
        self._title_input.setObjectName("metadataInput")
        self._title_input.setMaxLength(BOOKMARK_TITLE_MAX_LENGTH)
        self._title_input.setPlaceholderText(t("bookmark.title.placeholder"))
        self._title_input.setAccessibleName(t("bookmark.field.title"))
        layout.addWidget(self._title_input)
        layout.addSpacing(8)

        description_label = QLabel(t("bookmark.description"), root)
        description_label.setObjectName("detailKey")
        layout.addWidget(description_label)
        layout.addSpacing(3)
        self._description_input = QPlainTextEdit(root)
        self._description_input.setObjectName("metadataDescription")
        self._description_input.setMaximumHeight(78)
        self._description_input.setPlaceholderText(t("bookmark.description.placeholder"))
        self._description_input.setAccessibleName(t("bookmark.description"))
        layout.addWidget(self._description_input)
        layout.addSpacing(8)

        icon_label = QLabel(t("bookmark.icon.label"), root)
        icon_label.setObjectName("detailKey")
        layout.addWidget(icon_label)
        layout.addSpacing(3)
        icon_row = QHBoxLayout()
        icon_row.setSpacing(12)
        self._icon_preview = CoverLabel(root)
        self._icon_preview.setObjectName("bookmarkIconPreview")
        self._icon_preview.setFixedSize(64, 64)
        self._icon_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_row.addWidget(self._icon_preview)
        icon_actions = QVBoxLayout()
        icon_actions.setSpacing(5)
        icon_buttons = QHBoxLayout()
        icon_buttons.setSpacing(8)
        self._choose_icon_button = QPushButton(t("bookmark.icon.choose"), root)
        self._choose_icon_button.setObjectName("secondaryButton")
        self._choose_icon_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._choose_icon_button.clicked.connect(self._choose_icon)
        icon_buttons.addWidget(self._choose_icon_button)
        self._remove_icon_button = QPushButton(t("bookmark.icon.remove"), root)
        self._remove_icon_button.setObjectName("miniButton")
        self._remove_icon_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_icon_button.clicked.connect(self._remove_icon)
        icon_buttons.addWidget(self._remove_icon_button)
        icon_buttons.addStretch(1)
        icon_actions.addLayout(icon_buttons)
        icon_hint = QLabel(t("bookmark.icon.hint"), root)
        icon_hint.setObjectName("metadataHint")
        icon_hint.setWordWrap(True)
        icon_actions.addWidget(icon_hint)
        icon_actions.addStretch(1)
        icon_row.addLayout(icon_actions, 1)
        layout.addLayout(icon_row)
        layout.addSpacing(10)

        tags_label = QLabel(t("bookmark.tags.label"), root)
        tags_label.setObjectName("detailKey")
        layout.addWidget(tags_label)
        layout.addSpacing(3)
        self._tags_scroll = QScrollArea(root)
        self._tags_scroll.setObjectName("detailScroll")
        self._tags_scroll.setWidgetResizable(True)
        self._tags_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tags_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tags_scroll.setMinimumHeight(110)
        tags_content = QWidget()
        tags_content.setObjectName("root")
        tags_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tags_layout = QVBoxLayout(tags_content)
        tags_layout.setContentsMargins(4, 4, 10, 4)
        tags_layout.setSpacing(0)
        if not self._tags:
            empty_tags = QLabel(t("tag.assign.empty"), tags_content)
            empty_tags.setObjectName("metadataHint")
            empty_tags.setWordWrap(True)
            tags_layout.addWidget(empty_tags)
        existing_tag_ids = (
            {tag.id for tag in self._bookmark.tags} if self._bookmark is not None else set()
        )
        for kind, tags in group_tags_by_kind(self._tags):
            kind_heading = QLabel(t(f"tag.kind.{kind}"), tags_content)
            kind_heading.setObjectName("sectionHeading")
            tags_layout.addWidget(kind_heading)
            tags_layout.addSpacing(3)
            for tag in tags:
                checkbox = QCheckBox(tag.name, tags_content)
                checkbox.setIcon(make_color_icon(tag.color, 12))
                checkbox.setIconSize(QSize(12, 12))
                checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
                checkbox.setChecked(tag.id in existing_tag_ids)
                tags_layout.addWidget(checkbox)
                self._tag_checks[tag.id] = checkbox
            tags_layout.addSpacing(8)
        tags_layout.addStretch(1)
        self._tags_scroll.setWidget(tags_content)
        layout.addWidget(self._tags_scroll, 1)
        layout.addSpacing(7)

        self._error_label = QLabel("", root)
        self._error_label.setObjectName("metadataStatus")
        set_text_tone(self._error_label, "attention")
        self._error_label.setWordWrap(True)
        layout.addWidget(self._error_label)
        layout.addSpacing(7)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(t("bookmark.dialog.cancel"), root)
        cancel.setObjectName("secondaryButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._save_button = QPushButton(
            t("bookmark.dialog.save" if self._bookmark is not None else "bookmark.dialog.create"),
            root,
        )
        self._save_button.setObjectName("primaryButton")
        self._save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_button.clicked.connect(self._submit)
        buttons.addWidget(self._save_button)
        layout.addLayout(buttons)

    def _update_icon_preview(self) -> None:
        path = self._service.icon_path(self._icon_filename)
        pixmap = QPixmap(str(path)) if path is not None and path.is_file() else QPixmap()
        if pixmap.isNull():
            self._icon_preview.setPixmap(QPixmap())
            self._icon_preview.setText(self._t("bookmark.icon.none"))
        else:
            self._icon_preview.setText("")
            self._icon_preview.setPixmap(
                pixmap.scaled(
                    64,
                    64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self._remove_icon_button.setEnabled(bool(self._icon_filename))

    def _choose_icon(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            self._t("bookmark.icon.choose_title"),
            "",
            self._t("bookmark.icon.filter"),
        )
        if not path:
            return
        self._error_label.setText("")
        try:
            filename = self._service.import_icon(Path(path))
        except BookmarkError as exc:
            self._error_label.setText(bookmark_error_text(self._context, exc))
            return
        if self._icon_filename in self._pending_icons:
            previous = self._icon_filename
            self._pending_icons.discard(previous)
            self._service.discard_icon(previous)
        self._icon_filename = filename
        self._pending_icons.add(filename)
        self._update_icon_preview()

    def _remove_icon(self) -> None:
        if self._icon_filename in self._pending_icons:
            previous = self._icon_filename
            self._pending_icons.discard(previous)
            self._service.discard_icon(previous)
        self._icon_filename = None
        self._update_icon_preview()

    def _submit(self) -> None:
        self._error_label.setText("")
        selected_tag_ids = [tag.id for tag in self._tags if self._tag_checks[tag.id].isChecked()]
        try:
            if self._bookmark is None:
                saved = self._service.create_bookmark(
                    self._url_input.text(),
                    self._title_input.text(),
                    self._description_input.toPlainText(),
                    icon_filename=self._icon_filename,
                    tag_ids=selected_tag_ids,
                )
            else:
                saved = self._service.update_bookmark(
                    self._bookmark.id,
                    url=self._url_input.text(),
                    title=self._title_input.text(),
                    description=self._description_input.toPlainText(),
                    icon_filename=self._icon_filename,
                    tag_ids=selected_tag_ids,
                )
        except (BookmarkError, TagError) as exc:
            self._error_label.setText(bookmark_error_text(self._context, exc))
            return
        self._pending_icons.clear()
        self.saved_bookmark = saved
        self.accept()

    def _discard_pending_icons(self) -> None:
        for filename in list(self._pending_icons):
            self._service.discard_icon(filename)
        self._pending_icons.clear()

    def done(self, result: int) -> None:
        if result != QDialog.DialogCode.Accepted:
            self._discard_pending_icons()
        super().done(result)
