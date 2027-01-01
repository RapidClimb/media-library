"""The first-level collections workspace with virtual / mixed secondary tabs."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .collections_dialog import CollectionsDialog
from .endfield_widgets import ChamferButton
from .features.mixed import MixedCollectionsPage
from .paint_kit import SPACE_SCALE as S
from .reading_queue_dialog import ReadingQueuePanel
from .viewmodels import QueryListViewModel

TAB_VIRTUAL = "virtual"
TAB_MIXED = "mixed"
TAB_QUEUE = "queue"
WORKSPACE_TABS: tuple[str, ...] = (TAB_VIRTUAL, TAB_MIXED, TAB_QUEUE)


class CollectionsWorkspacePage(QWidget):
    """Single workspace that hosts both collection systems behind two tabs.

    The two collection models and their membership rules remain untouched:
    the virtual tab embeds :class:`CollectionsDialog` as a plain panel, while
    the mixed tab embeds :class:`MixedCollectionsPage`.
    """

    openLibraryItem = Signal(object)
    launchGameRequested = Signal(object)
    scanRequested = Signal()
    contentChanged = Signal()
    tabChanged = Signal(str)
    receiptRecorded = Signal(object)

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._current_tab = TAB_VIRTUAL
        self._query = ""
        self.list_state: QueryListViewModel[str] = QueryListViewModel()
        self._mixed_loaded = False
        self._tab_buttons: dict[str, ChamferButton] = {}
        self._build_ui()
        self.set_tab(TAB_VIRTUAL)
        self.retranslate()

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])

        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(S["sm"])
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._virtual_tab_button = ChamferButton(self)
        self._virtual_tab_button.setObjectName("secondaryButton")
        self._virtual_tab_button.setCheckable(True)
        self._virtual_tab_button.setAutoDefault(False)
        self._mixed_tab_button = ChamferButton(self)
        self._mixed_tab_button.setObjectName("secondaryButton")
        self._mixed_tab_button.setCheckable(True)
        self._mixed_tab_button.setAutoDefault(False)
        self._queue_tab_button = ChamferButton(self)
        self._queue_tab_button.setObjectName("secondaryButton")
        self._queue_tab_button.setCheckable(True)
        self._queue_tab_button.setAutoDefault(False)
        self._tab_buttons = {
            TAB_VIRTUAL: self._virtual_tab_button,
            TAB_MIXED: self._mixed_tab_button,
            TAB_QUEUE: self._queue_tab_button,
        }
        for tab, button in self._tab_buttons.items():
            self._tab_group.addButton(button)
            button.clicked.connect(lambda _checked=False, target=tab: self.set_tab(target))
            tab_row.addWidget(button)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)

        self._stack = QStackedWidget(self)
        self._stack.setObjectName("collectionsWorkspaceStack")
        self._virtual_panel = CollectionsDialog(context=self._context, parent=self, embedded=True)
        self._virtual_panel.receiptRecorded.connect(self.receiptRecorded)
        model = self._virtual_panel._collections_list.model()
        if model is not None:
            model.rowsInserted.connect(self._emit_content_changed)
            model.rowsRemoved.connect(self._emit_content_changed)
            model.modelReset.connect(self._emit_content_changed)
        self._mixed_page = MixedCollectionsPage(self._context, self, defer_load=True)
        self._mixed_page.openLibraryItem.connect(self.openLibraryItem)
        self._mixed_page.launchGameRequested.connect(self.launchGameRequested)
        self._mixed_page.scanRequested.connect(self.scanRequested)
        self._mixed_page.contentChanged.connect(self._emit_content_changed)
        self._queue_panel = ReadingQueuePanel(self._context, self)
        self._queue_panel.receiptRecorded.connect(self.receiptRecorded)
        self._queue_panel.openItemRequested.connect(self._emit_open_queue_item)
        self._queue_panel.contentChanged.connect(self._emit_content_changed)
        self._stack.addWidget(self._virtual_panel)
        self._stack.addWidget(self._mixed_page)
        self._stack.addWidget(self._queue_panel)
        layout.addWidget(self._stack, 1)

    def _emit_content_changed(self, *_args) -> None:
        self.contentChanged.emit()

    def _emit_open_queue_item(self, item_id: int) -> None:
        try:
            items = self._context.library.list_items(None)
        except Exception:
            return
        item = next((candidate for candidate in items if candidate.id == int(item_id)), None)
        if item is not None:
            self.openLibraryItem.emit(item)

    # ------------------------------------------------------------------ public API
    @property
    def current_tab(self) -> str:
        return self._current_tab

    @property
    def virtual_panel(self) -> CollectionsDialog:
        return self._virtual_panel

    @property
    def mixed_page(self) -> MixedCollectionsPage:
        return self._mixed_page

    @property
    def queue_panel(self) -> ReadingQueuePanel:
        return self._queue_panel

    @property
    def result_count(self) -> int:
        if self._current_tab == TAB_VIRTUAL:
            return self._virtual_panel.collection_count
        if self._current_tab == TAB_QUEUE:
            return self._queue_panel.queue_count()
        return self._mixed_page.card_count

    def set_tab(self, tab: str, *, force: bool = False) -> None:
        if tab not in WORKSPACE_TABS:
            return
        changed = tab != self._current_tab or force
        self._current_tab = tab
        generation = self.list_state.request(self._query, preserve_keys=(tab,))
        for name, button in self._tab_buttons.items():
            button.blockSignals(True)
            button.setChecked(name == tab)
            button.blockSignals(False)
        if tab == TAB_QUEUE:
            self._stack.setCurrentWidget(self._queue_panel)
            if changed or force:
                self._queue_panel.refresh()
        elif tab == TAB_MIXED:
            self._stack.setCurrentWidget(self._mixed_page)
            if not self._mixed_loaded or self._query.strip() != getattr(
                self._mixed_page, "_query", ""
            ):
                self._mixed_page.refresh(self._query)
                self._mixed_loaded = True
        else:
            self._stack.setCurrentWidget(self._virtual_panel)
            if changed:
                self._virtual_panel._refresh_collections(
                    select_id=self._virtual_panel.current_collection_id
                )
        if generation is not None:
            self.list_state.apply_result(generation, (tab,), total=self.result_count)
        if changed:
            self.tabChanged.emit(tab)
            self.contentChanged.emit()

    def refresh(self, query: str = "") -> None:
        """Apply the window search query to the mixed tab when active."""
        self._query = query
        generation = self.list_state.request(query, preserve_keys=(self._current_tab,))
        try:
            if self._current_tab == TAB_QUEUE:
                self._queue_panel.refresh()
            elif self._current_tab == TAB_MIXED:
                self._mixed_page.refresh(query)
                self._mixed_loaded = True
            else:
                self._virtual_panel._refresh_collections(
                    select_id=self._virtual_panel.current_collection_id
                )
        except Exception as exc:
            if generation is not None:
                self.list_state.fail(generation, str(exc))
            raise
        if generation is not None:
            self.list_state.apply_result(generation, (self._current_tab,), total=self.result_count)

    def open_virtual(self, initial_collection_id: int | None = None) -> None:
        self.set_tab(TAB_VIRTUAL)
        self._virtual_panel._refresh_collections(select_id=initial_collection_id)
        self.contentChanged.emit()

    def open_mixed(self, collection_id: int | None = None) -> None:
        self.set_tab(TAB_MIXED)
        if collection_id is not None:
            self._mixed_page.open_collection(collection_id)
        elif not self._mixed_loaded:
            self._mixed_page.refresh(self._query)
            self._mixed_loaded = True
        self.contentChanged.emit()

    def open_queue(self) -> None:
        self.set_tab(TAB_QUEUE, force=True)
        self._queue_panel.refresh()
        self.contentChanged.emit()

    def retranslate(self) -> None:
        t = self._t
        labels = {
            TAB_VIRTUAL: t("collections.tab.virtual"),
            TAB_MIXED: t("collections.tab.mixed"),
            TAB_QUEUE: t("collections.tab.queue"),
        }
        tooltips = {
            TAB_VIRTUAL: t("collections.description"),
            TAB_MIXED: t("mixed.manager.description"),
            TAB_QUEUE: t("queue.description"),
        }
        for tab, button in self._tab_buttons.items():
            label = labels[tab]
            button.setText(label)
            button.setAccessibleName(label)
            button.setToolTip(tooltips[tab])
        self._virtual_panel.retranslate()
        self._mixed_page.retranslate()
        self._queue_panel.retranslate()
        self.contentChanged.emit()
