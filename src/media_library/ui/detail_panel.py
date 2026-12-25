"""Detail dossier panel construction for the main window.

Split out of :mod:`media_library.ui.main_window_chrome` so the detail panel
(RV-18 / RV-21 work area) has its own module. The builder still attaches every
widget to the window as an attribute, matching the rest of the chrome mixin.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .endfield_widgets import (
    BadgeLabel,
    CornerPanel,
    CoverLabel,
    ElidedLabel,
    Hairline,
    SignalBar,
    StarRating,
)
from .flow_layout import FlowRow
from .paint_kit import SPACE_SCALE as S

# The detail key column grows with the active language's longest key label
# (RV-9): 68 px fits zh_CN, English keys need ~84 px and the Japanese
# "ライブラリフォルダー" needs ~110 px.  The column is capped so the value
# still gets a usable measure inside the 332 px dossier.
DETAIL_KEY_MIN_WIDTH = 68
DETAIL_KEY_MAX_WIDTH = 132


def build_detail_panel(window: Any, parent: QWidget) -> QFrame:
    panel = CornerPanel(parent, cut=18.0)
    panel.setObjectName("itemDetailPanel")
    panel.setFixedWidth(332)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(0)
    window._detail_stack = QStackedWidget(panel)
    window._detail_stack.setObjectName("detailStack")
    layout.addWidget(window._detail_stack)

    empty_page = QWidget(window._detail_stack)
    empty_layout = QVBoxLayout(empty_page)
    empty_layout.setContentsMargins(12, 12, 12, 12)
    empty_layout.setSpacing(0)
    empty_layout.addStretch(1)
    window._detail_empty_title = QLabel(empty_page)
    window._detail_empty_title.setObjectName("detailEmptyTitle")
    window._detail_empty_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    window._detail_empty_title.setWordWrap(True)
    window._detail_empty_text = QLabel(empty_page)
    window._detail_empty_text.setObjectName("detailEmptyText")
    window._detail_empty_text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    window._detail_empty_text.setWordWrap(True)
    empty_layout.addWidget(window._detail_empty_title)
    empty_layout.addSpacing(8)
    empty_layout.addWidget(window._detail_empty_text)
    empty_layout.addStretch(1)
    window._detail_stack.addWidget(empty_page)

    detail_view = QWidget(window._detail_stack)
    detail_view.setObjectName("detailView")
    detail_view_layout = QVBoxLayout(detail_view)
    detail_view_layout.setContentsMargins(0, 0, 0, 0)
    detail_view_layout.setSpacing(4)
    detail_scroll = QScrollArea(detail_view)
    detail_scroll.setObjectName("detailScroll")
    detail_scroll.setWidgetResizable(True)
    detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
    detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    detail_view_layout.addWidget(detail_scroll, 1)
    window._detail_scroll = detail_scroll
    detail_page = QWidget()
    detail_layout = QVBoxLayout(detail_page)
    detail_layout.setContentsMargins(0, 0, 4, 0)
    detail_layout.setSpacing(0)

    window._detail_cover = CoverLabel(detail_page)
    window._detail_cover.setObjectName("detailCover")
    window._detail_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
    window._detail_cover.setFixedHeight(132)
    detail_layout.addWidget(window._detail_cover)
    detail_layout.addSpacing(16)

    window._detail_title = QLabel(detail_page)
    window._detail_title.setObjectName("detailTitle")
    window._detail_title.setWordWrap(True)
    window._detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    window._detail_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    window._detail_title.setMinimumWidth(0)
    detail_layout.addWidget(window._detail_title)
    window._detail_signal_bar = SignalBar(detail_page)
    window._detail_signal_bar.setObjectName("detailSignalBar")
    window._detail_signal_bar.setFixedHeight(3)
    detail_layout.addSpacing(4)
    detail_layout.addWidget(window._detail_signal_bar)
    detail_layout.addSpacing(8)

    window._rating_row_widget = QWidget(detail_page)
    rating_row = QHBoxLayout(window._rating_row_widget)
    rating_row.setContentsMargins(0, 0, 0, 0)
    rating_row.setSpacing(12)
    window._rating_label = QLabel(window._rating_row_widget)
    window._rating_label.setObjectName("detailKey")
    rating_row.addWidget(window._rating_label)
    window._rating_widget = StarRating(window._rating_row_widget)
    rating_row.addWidget(window._rating_widget)
    rating_row.addStretch(1)
    detail_layout.addWidget(window._rating_row_widget)
    detail_layout.addSpacing(12)

    badge_row = FlowRow(detail_page, spacing=8)
    window._detail_badge_row = badge_row
    window._detail_status = BadgeLabel(badge_row)
    window._detail_status.setObjectName("availabilityBadge")
    window._detail_status.setProperty("state", "available")
    window._detail_status.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    badge_row.add_widget(window._detail_status)
    window._bookmark_edit_button = window._new_button(
        badge_row, "miniButton", handler=window._open_bookmark_edit_dialog
    )
    badge_row.add_widget(window._bookmark_edit_button)
    window._delete_bookmark_button = window._new_button(
        badge_row, "dangerButton", handler=window._delete_selected_bookmarks
    )
    window._delete_bookmark_button.hide()
    badge_row.add_widget(window._delete_bookmark_button)
    detail_layout.addWidget(badge_row)
    detail_layout.addSpacing(8)

    tool_row = FlowRow(detail_page, spacing=8)
    window._detail_tool_row = tool_row
    window._item_tags_button = window._new_button(
        tool_row, "miniButton", handler=window._open_item_tags_dialog
    )
    window._metadata_button = window._new_button(
        tool_row, "miniButton", handler=window._open_metadata_dialog
    )
    window._refetch_metadata_button = window._new_button(
        tool_row, "miniButton", handler=window._refetch_current_metadata
    )
    window._refetch_metadata_button.hide()
    window._more_button = window._new_button(
        tool_row, "miniButton", handler=window._show_detail_more_menu
    )
    window._more_button.setObjectName("miniButton")
    tool_row.add_widget(window._item_tags_button)
    tool_row.add_widget(window._metadata_button)
    tool_row.add_widget(window._refetch_metadata_button)
    tool_row.add_widget(window._more_button)
    detail_layout.addWidget(tool_row)
    detail_layout.addSpacing(12)

    detail_layout.addWidget(Hairline(detail_page))
    detail_layout.addSpacing(12)

    specs = (
        ("category", "library.detail.category"),
        ("meta", "library.detail.meta"),
        ("membership", "library.detail.membership"),
        ("location", "library.detail.location"),
        ("description", "bookmark.description"),
        ("root", "library.detail.root"),
        ("indexed", "library.detail.indexed"),
        ("metadata", "metadata.summary.key"),
        ("tags", "library.detail.tags"),
        ("activity", "library.detail.activity"),
        ("executable", "game.executable.key"),
        ("game_activity", "game.activity.key"),
        ("game_progress", "game.progress.key"),
    )
    # Each spec row is a two-column grid: the key column is sized per
    # language in DetailMixin._update_detail_key_column_width(); row
    # actions of the fields below sit on their own line under the value
    # so long labels ("Open folder" / "フォルダーを開く") never squeeze
    # the value or get clipped (RV-9).
    action_fields = {"executable", "game_activity", "game_progress", "root"}
    action_widgets: dict[str, FlowRow] = {}
    for index, (field, key) in enumerate(specs):
        field_widget = QWidget(detail_page)
        field_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        field_widget.setMinimumWidth(0)
        field_layout = QGridLayout(field_widget)
        field_layout.setContentsMargins(0, 0, 0, 0)
        field_layout.setHorizontalSpacing(S["md"])
        field_layout.setVerticalSpacing(S["sm"])
        key_label = QLabel(field_widget)
        key_label.setObjectName("detailKey")
        key_label.setProperty("translation_key", key)
        key_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        key_label.setFixedWidth(DETAIL_KEY_MIN_WIDTH)
        is_path = field in {"root", "location"}
        value_label = ElidedLabel(field_widget) if is_path else QLabel(field_widget)
        value_label.setObjectName("detailValue")
        value_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        value_label.setMinimumWidth(0)
        if is_path:
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        else:
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        field_layout.addWidget(key_label, 0, 0, Qt.AlignmentFlag.AlignTop)
        field_layout.addWidget(value_label, 0, 1)
        field_layout.setColumnStretch(1, 1)
        if field in action_fields:
            action_widget = FlowRow(field_widget, spacing=8)
            action_widget.hide()
            field_layout.addWidget(action_widget, 1, 1)
            action_widgets[field] = action_widget
        detail_layout.addWidget(field_widget)
        window._detail_field_widgets[field] = field_widget
        window._detail_key_labels[field] = key_label
        window._detail_values[field] = value_label
        if index < len(specs) - 1:
            detail_layout.addSpacing(8)

    for field in (
        "activity",
        "metadata",
        "tags",
        "description",
        "executable",
        "game_activity",
        "game_progress",
        "membership",
        "location",
    ):
        window._detail_field_widgets[field].hide()
    window._choose_exe_button = window._new_button(
        action_widgets["executable"],
        "miniButton",
        handler=window._choose_game_executable_clicked,
    )
    window._game_actions_button = window._new_button(
        action_widgets["executable"],
        "miniButton",
        handler=window._open_game_actions,
    )
    window._game_actions_button.hide()
    window._game_history_button = window._new_button(
        action_widgets["game_activity"],
        "miniButton",
        handler=window._open_game_history,
    )
    window._game_progress_combo = QComboBox(action_widgets["game_progress"])
    window._game_progress_combo.setObjectName("categoryCombo")
    window._game_progress_combo.setMinimumWidth(168)
    window._game_progress_combo.currentIndexChanged.connect(window._on_game_progress_combo_changed)
    window._open_folder_button = window._new_button(
        action_widgets["root"],
        "miniButton",
        handler=window._open_current_item_folder,
    )
    window._open_folder_button.hide()
    window._detail_action_widgets = action_widgets
    window._detail_action_buttons = {
        "executable": [window._choose_exe_button, window._game_actions_button],
        "game_activity": [window._game_history_button],
        "game_progress": [window._game_progress_combo],
        "root": [window._open_folder_button],
    }
    for field, action_widget in action_widgets.items():
        for button in window._detail_action_buttons[field]:
            action_widget.add_widget(button)
    membership_label = window._detail_values["membership"]
    membership_label.setTextFormat(Qt.TextFormat.RichText)
    membership_label.setOpenExternalLinks(False)
    membership_label.linkActivated.connect(window._on_membership_link_activated)
    root_value_label = window._detail_values["root"]
    root_value_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    root_value_label.customContextMenuRequested.connect(window._show_detail_path_menu)
    detail_layout.addStretch(1)
    detail_scroll.setWidget(detail_page)

    detail_footer = FlowRow(detail_view, spacing=8)
    detail_footer.setObjectName("detailFooter")
    window._read_button = window._new_button(
        detail_footer, "primaryButton", handler=window._open_current_reader
    )
    window._read_button.hide()
    window._play_button = window._new_button(
        detail_footer, "primaryButton", handler=window._open_current_media
    )
    window._play_button.hide()
    window._favorite_button = window._new_button(
        detail_footer, "favoriteButton", handler=window._toggle_favorite
    )
    window._favorite_button.setCheckable(True)
    detail_footer.add_widget(window._read_button)
    detail_footer.add_widget(window._play_button)
    detail_footer.add_widget(window._favorite_button)
    window._completion_button = window._new_button(
        detail_footer, "miniButton", handler=window._toggle_completion
    )
    window._completion_button.hide()
    detail_footer.add_widget(window._completion_button)
    window._game_fullscreen_button = window._new_button(
        detail_footer, "miniButton", handler=window._open_game_fullscreen
    )
    window._game_fullscreen_button.hide()
    detail_footer.add_widget(window._game_fullscreen_button)
    detail_view_layout.addWidget(Hairline(detail_view))
    detail_view_layout.addWidget(detail_footer)
    window._detail_footer = detail_footer
    window._detail_stack.addWidget(detail_view)
    window._detail_stack.setCurrentIndex(0)
    return panel
