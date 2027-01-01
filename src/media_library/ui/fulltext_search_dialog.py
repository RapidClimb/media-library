"""Full-text search dialog: body snippets, items, collections and saved filters."""

from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QRect, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..errors import sanitize_error_detail, to_app_error
from ..filters import SavedFilter, SavedFilterService
from ..search_index import query_is_indexed, search_entity_ids_for_database
from ..text_index import TextHit, TextSearchCancelled
from .dialog_base import CenteredDialog
from .dialog_scaffold import DialogHeader, EmptyState
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton as QPushButton
from .formatting import format_size
from .list_rows import apply_two_line_row, split_row_text
from .search_preview import PreviewData, SearchPreviewPane

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class _BodySearchBridge(QObject):
    completed = Signal(int, str, object)
    failed = Signal(int, str, str)
    cancelled = Signal(int)
    finished = Signal(object)


class _BodySearchThread(QRunnable):
    """Run one ``search_hits`` call off the GUI thread; cancellation is cooperative.

    The task is a ``QRunnable`` on an application-lifetime pool rather than a
    dialog-owned ``QThread``: closing/destroying the dialog can never destroy
    a running Qt thread, and the runtime releases the bridge only after the
    worker has actually finished.
    """

    def __init__(
        self,
        text_index: Any,
        token: int,
        query: str,
        *,
        limit: int = 60,
    ) -> None:
        super().__init__()
        self._text_index = text_index
        self._token = token
        self._query = query
        self._limit = limit
        self._cancel_requested = False
        self.bridge = _BodySearchBridge()

    def cancel(self) -> None:
        self._cancel_requested = True

    def is_cancelled(self) -> bool:
        return self._cancel_requested

    def _emit_safely(self, signal: Any, *args: Any) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def run(self) -> None:  # QRunnable entry point
        try:
            if self._cancel_requested:
                self._emit_safely(self.bridge.cancelled, self._token)
                return
            try:
                hits = self._text_index.search_hits(
                    self._query, limit=self._limit, cancel=self.is_cancelled
                )
            except TextSearchCancelled:
                self._emit_safely(self.bridge.cancelled, self._token)
                return
            except Exception as exc:  # a failed search must never crash the dialog
                if self._cancel_requested:
                    self._emit_safely(self.bridge.cancelled, self._token)
                    return
                self._emit_safely(
                    self.bridge.failed,
                    self._token,
                    self._query,
                    to_app_error(exc).detail or type(exc).__name__,
                )
                return
            if self._cancel_requested:
                self._emit_safely(self.bridge.cancelled, self._token)
                return
            self._emit_safely(self.bridge.completed, self._token, self._query, hits)
        finally:
            self._emit_safely(self.bridge.finished, self)


class _BodySearchRuntime(QObject):
    """Application-lifetime owner for body search workers and their bridges."""

    def __init__(self) -> None:
        super().__init__()
        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(2)
        self._pool.setExpiryTimeout(3000)
        self._tasks: dict[int, _BodySearchThread] = {}

    def submit(self, task: _BodySearchThread) -> None:
        self._tasks[id(task)] = task
        task.bridge.finished.connect(self._release_task)
        self._pool.start(task)

    @Slot(object)
    def _release_task(self, task: object) -> None:
        if not isinstance(task, _BodySearchThread):
            return
        self._tasks.pop(id(task), None)
        try:
            task.bridge.deleteLater()
        except RuntimeError:
            pass

    def active_count(self) -> int:
        return len(self._tasks)


_BODY_SEARCH_RUNTIME: _BodySearchRuntime | None = None


def _body_search_runtime() -> _BodySearchRuntime:
    global _BODY_SEARCH_RUNTIME
    if _BODY_SEARCH_RUNTIME is None:
        _BODY_SEARCH_RUNTIME = _BodySearchRuntime()
    return _BODY_SEARCH_RUNTIME


def active_body_search_count() -> int:
    """Return the number of body-search workers still owned by the runtime."""
    runtime = _BODY_SEARCH_RUNTIME
    return 0 if runtime is None else runtime.active_count()


class FullTextSearchDialog(CenteredDialog):
    """Search the rebuildable text cache plus collections and saved filters.

    ``activated_kind`` / ``activated_id`` describe the row accepted by the
    user: ``item``, ``collection`` or ``filter``.  The dialog itself only reads
    the local database; the owner performs navigation after ``exec``.
    """

    def __init__(
        self,
        context: AppContext,
        parent: QWidget | None = None,
        *,
        initial_query: str = "",
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._filters = SavedFilterService(context.database)
        self._enabled = bool(context.settings.fulltext_search_enabled)
        self.activated_kind: str | None = None
        self.activated_id: int | None = None
        self.activated_hit: TextHit | None = None
        self.activated_query = ""
        self.activated_action = "open"
        self._preview_visible = True
        self._search_token = 0
        self._active_query = ""
        self._search_thread: _BodySearchThread | None = None
        self._threads: list[_BodySearchThread] = []
        self._closing = False
        self.result_counts: dict[str, int] = {
            "body": 0,
            "item": 0,
            "collection": 0,
            "filter": 0,
        }
        self._row_entries: list[tuple[str, str]] = []
        self.setObjectName("fullTextSearchDialog")
        self.setWindowTitle(self._t("fulltext.title"))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(720, 620)
        self.resize(900, 640)
        self._build_ui()
        self.register_cleanup(self._cancel_all_searches, name="fulltext.body_search")
        polish_endfield(self)
        self._preview_pane.apply_polish()
        self._apply_preview_orientation()
        self._refresh_state(initial_query=initial_query)
        self._center_on_parent(parent)

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)

        self._close_header_button = QPushButton(t("fulltext.close"), root)
        self._close_header_button.setObjectName("secondaryButton")
        self._close_header_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_header_button.clicked.connect(self.reject)
        self._header = DialogHeader(
            root,
            eyebrow=t("fulltext.badge"),
            title=t("fulltext.title"),
            description=t("fulltext.intro"),
            trailing=self._close_header_button,
        )
        self._header.add_to(layout)
        layout.addSpacing(16)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._query_input = QLineEdit(root)
        self._query_input.setObjectName("fulltextSearchInput")
        self._query_input.setClearButtonEnabled(True)
        self._query_input.setMaxLength(160)
        self._query_input.setPlaceholderText(t("fulltext.search.placeholder"))
        self._query_input.setAccessibleName(t("fulltext.search.accessible"))
        self._query_input.returnPressed.connect(self.search)
        search_row.addWidget(self._query_input, 1)
        self._search_button = QPushButton(t("fulltext.search.button"), root)
        self._search_button.setObjectName("primaryButton")
        self._search_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_button.clicked.connect(self.search)
        search_row.addWidget(self._search_button)
        self._cancel_button = QPushButton(t("fulltext.search.cancel"), root)
        self._cancel_button.setObjectName("secondaryButton")
        self._cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_button.hide()
        self._cancel_button.clicked.connect(self._cancel_search)
        search_row.addWidget(self._cancel_button)
        self._preview_button = QPushButton(t("fulltext.preview.toggle"), root)
        self._preview_button.setObjectName("secondaryButton")
        self._preview_button.setCheckable(True)
        self._preview_button.setChecked(True)
        self._preview_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._preview_button.setAccessibleName(t("fulltext.preview.toggle"))
        self._preview_button.setToolTip(t("fulltext.preview.toggle_tooltip"))
        self._preview_button.toggled.connect(self._on_preview_toggled)
        search_row.addWidget(self._preview_button)
        layout.addLayout(search_row)
        layout.addSpacing(8)

        self._summary_label = QLabel(root)
        self._summary_label.setObjectName("playerContext")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)
        layout.addSpacing(12)

        self._body_splitter = QSplitter(Qt.Orientation.Horizontal, root)
        self._body_splitter.setObjectName("fulltextBodySplitter")
        self._body_splitter.setChildrenCollapsible(False)
        self._body_splitter.setHandleWidth(4)

        self._list = QListWidget(self._body_splitter)
        self._list.setObjectName("fulltextResultsList")
        self._list.setAccessibleName(t("fulltext.results.accessible"))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setWordWrap(True)
        self._list.setUniformItemSizes(False)
        self._list.setMouseTracking(True)
        self._list.itemSelectionChanged.connect(self._update_open_button)
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        self._list.itemActivated.connect(self._on_item_activated)
        self._body_splitter.addWidget(self._list)

        self._preview_pane = SearchPreviewPane(self._t, self._body_splitter)
        self._preview_pane.action_requested.connect(self._on_preview_action)
        self._body_splitter.addWidget(self._preview_pane)
        self._body_splitter.setStretchFactor(0, 3)
        self._body_splitter.setStretchFactor(1, 2)
        self._body_splitter.setSizes([520, 320])
        layout.addWidget(self._body_splitter, 1)

        self._empty_state = EmptyState(parent=root)
        self._empty_state.hide()
        layout.addWidget(self._empty_state, 1)

        layout.addSpacing(12)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._hint_label = QLabel(root)
        self._hint_label.setObjectName("settingsHint")
        self._hint_label.setWordWrap(True)
        footer.addWidget(self._hint_label, 1)
        self._open_button = QPushButton(t("fulltext.open_selected"), root)
        self._open_button.setObjectName("secondaryButton")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self._open_selected)
        self._open_button.setEnabled(False)
        footer.addWidget(self._open_button)
        layout.addLayout(footer)

    # ------------------------------------------------------------------ state
    def _stats_line(self) -> str:
        try:
            stats = self._context.text_index.stats()
        except Exception:
            logger.exception("Could not read full-text index statistics")
            return self._t("fulltext.index.unavailable")
        if stats.last_indexed_at is None and stats.total == 0:
            return self._t("fulltext.index.not_built")
        return self._t(
            "fulltext.index.summary",
            indexed=stats.indexed,
            chunks=stats.chunks,
            skipped=stats.skipped,
        )

    def _refresh_state(self, *, initial_query: str = "") -> None:
        self._enabled = bool(self._context.settings.fulltext_search_enabled)
        self.activated_action = "open"
        self._query_input.setEnabled(self._enabled)
        self._search_button.setEnabled(self._enabled)
        self._preview_button.setEnabled(self._enabled)
        self._preview_button.setToolTip(
            self._t("fulltext.preview.toggle_tooltip")
            if self._enabled
            else self._t("fulltext.disabled.summary")
        )
        self._open_button.setEnabled(False)
        self._list.clear()
        self._row_entries.clear()
        self._preview_pane.set_result(None, "")
        for key in self.result_counts:
            self.result_counts[key] = 0
        if not self._enabled:
            self._summary_label.setText(self._t("fulltext.disabled.summary"))
            self._body_splitter.hide()
            self._list.hide()
            self._empty_state.set_text(
                self._t("fulltext.disabled.title"), self._t("fulltext.disabled.desc")
            )
            self._empty_state.show()
            self._hint_label.setText(self._t("fulltext.disabled.hint"))
            return
        self._summary_label.setText(self._stats_line())
        self._hint_label.setText(self._t("fulltext.hint"))
        if initial_query.strip():
            self._query_input.setText(initial_query.strip())
            self.search()
            return
        self._show_empty(
            self._t("fulltext.empty.prompt_title"), self._t("fulltext.empty.prompt_desc")
        )

    def _show_empty(self, title: str, description: str) -> None:
        self._body_splitter.hide()
        self._list.hide()
        self._preview_pane.set_result(None, "")
        self._empty_state.set_text(title, description)
        self._empty_state.show()
        self._open_button.setEnabled(False)

    def _show_results(self) -> None:
        self._empty_state.hide()
        self._body_splitter.show()
        self._list.show()
        self._preview_pane.setVisible(self._preview_visible)
        self._apply_preview_orientation()
        self._apply_splitter_sizes()
        self._refresh_row_heights()
        if self._list.count():
            self._list.setCurrentRow(0)
        self._update_preview()
        self._update_open_button()

    def _on_current_row_changed(self, _row: int) -> None:
        self._update_preview()
        self._update_open_button()

    def _update_preview(self) -> None:
        item = self._list.currentItem()
        if item is None:
            self._preview_pane.set_result(None, "")
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        preview = (
            data[3]
            if isinstance(data, tuple) and len(data) >= 4 and isinstance(data[3], PreviewData)
            else None
        )
        query = self._active_query or self._query_input.text().strip()
        self._preview_pane.set_result(preview, query)

    def _on_preview_toggled(self, checked: bool) -> None:
        self._preview_visible = bool(checked)
        if self._body_splitter.isHidden() or not self._list.count():
            return
        self._preview_pane.setVisible(self._preview_visible)
        if self._preview_visible:
            self._apply_preview_orientation()
            self._apply_splitter_sizes()
            self._update_preview()
        self._refresh_row_heights()

    def _apply_preview_orientation(self) -> None:
        if not hasattr(self, "_body_splitter"):
            return
        narrow = self.width() < 840
        orientation = Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal
        changed = self._body_splitter.orientation() != orientation
        self._body_splitter.setOrientation(orientation)
        if narrow:
            self._preview_pane.setMinimumWidth(0)
            self._list.setMinimumWidth(0)
            self._list.setMinimumHeight(96)
        else:
            self._preview_pane.setMinimumWidth(320)
            self._list.setMinimumWidth(300)
            self._list.setMinimumHeight(120)
        if changed and self._preview_visible and not self._body_splitter.isHidden():
            self._apply_splitter_sizes()

    def _apply_splitter_sizes(self) -> None:
        if not hasattr(self, "_body_splitter"):
            return
        width = max(1, self._body_splitter.width())
        height = max(1, self._body_splitter.height())
        handle = self._body_splitter.handleWidth()
        if not self._preview_visible:
            return
        if self._body_splitter.orientation() == Qt.Orientation.Vertical:
            preview_height = min(250, max(226, int(height * 0.6)))
            preview_height = min(preview_height, max(120, height - 94))
            list_height = max(80, height - preview_height - handle)
            self._body_splitter.setSizes([list_height, preview_height])
        else:
            preview_width = max(320, int(width * 0.38))
            preview_width = min(preview_width, max(300, width - 320))
            list_width = max(300, width - preview_width - handle)
            self._body_splitter.setSizes([list_width, preview_width])

    def _on_preview_action(self, action: str) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(data, tuple) or len(data) < 2:
            return
        kind = str(data[0])
        entity_id = int(data[1])
        hit = data[2] if len(data) >= 3 and isinstance(data[2], TextHit) else None
        query = self._active_query or self._query_input.text().strip()
        if action == "reveal":
            if kind != "item":
                return
            self.activated_action = "reveal"
        elif action == "locate":
            if not isinstance(hit, TextHit):
                return
            self.activated_action = "locate"
        elif action == "open":
            self.activated_action = "open_item" if kind == "item" and hit is not None else "open"
        else:
            return
        self.activated_kind = kind
        self.activated_id = entity_id
        self.activated_hit = hit
        self.activated_query = query if hit is not None else ""
        self.accept()

    # ------------------------------------------------------------------ search
    def search(self) -> None:
        if not self._enabled:
            return
        query = self._query_input.text().strip()
        self._invalidate_active_search()
        self._search_token += 1
        token = self._search_token
        self._active_query = query
        self.activated_kind = None
        self.activated_id = None
        self.activated_hit = None
        self.activated_query = ""
        self.activated_action = "open"
        for key in self.result_counts:
            self.result_counts[key] = 0
        self._list.clear()
        self._row_entries.clear()
        self._preview_pane.set_result(None, query)
        if not query:
            self._cancel_button.hide()
            self._summary_label.setText(self._stats_line())
            self._show_empty(
                self._t("fulltext.empty.prompt_title"), self._t("fulltext.empty.prompt_desc")
            )
            return
        short_scan = not query_is_indexed(query)
        status_key = "fulltext.search.short_scanning" if short_scan else "fulltext.search.searching"
        self._summary_label.setText(self._t(status_key))
        self._cancel_button.show()
        self._body_splitter.hide()
        self._list.hide()
        self._empty_state.hide()
        self._open_button.setEnabled(False)
        self._start_body_search(query, token)

    def _invalidate_active_search(self) -> None:
        thread = self._search_thread
        if thread is not None:
            thread.cancel()
        self._search_thread = None

    def _start_body_search(self, query: str, token: int) -> None:
        thread = _BodySearchThread(self._context.text_index, token, query, limit=60)
        bridge = thread.bridge
        bridge.completed.connect(self._on_search_completed)
        bridge.failed.connect(self._on_search_failed)
        bridge.cancelled.connect(self._on_search_cancelled)
        bridge.finished.connect(self._on_thread_finished)
        self._threads.append(thread)
        self._search_thread = thread
        _body_search_runtime().submit(thread)

    def _on_thread_finished(self, thread: object) -> None:
        if not isinstance(thread, _BodySearchThread):
            return
        if thread in self._threads:
            self._threads.remove(thread)
        if self._search_thread is thread:
            self._search_thread = None

    def _on_search_completed(self, token: int, query: str, hits: object) -> None:
        if self._closing or token != self._search_token:
            return
        self._search_thread = None
        self._cancel_button.hide()
        compacted = self._compact_hits(list(hits) if isinstance(hits, list) else [])
        self._finish_results(query, compacted)

    def _on_search_failed(self, token: int, query: str, detail: str) -> None:
        if self._closing or token != self._search_token:
            return
        logger.warning("Full-text body search failed: %s", sanitize_error_detail(detail))
        self._search_thread = None
        self._cancel_button.hide()
        self._finish_results(query, [])

    def _on_search_cancelled(self, token: int) -> None:
        if self._closing or token != self._search_token:
            return
        self._search_thread = None
        self._cancel_button.hide()
        self._summary_label.setText(self._t("fulltext.search.cancelled"))
        self._show_empty(
            self._t("fulltext.search.cancelled_title"),
            self._t("fulltext.search.cancelled_desc"),
        )

    def _cancel_search(self) -> None:
        thread = self._search_thread
        if thread is None:
            return
        thread.cancel()
        self._search_token += 1
        self._search_thread = None
        self._cancel_button.hide()
        self._summary_label.setText(self._t("fulltext.search.cancelled"))
        self._show_empty(
            self._t("fulltext.search.cancelled_title"),
            self._t("fulltext.search.cancelled_desc"),
        )

    def _cancel_all_searches(self) -> None:
        self._closing = True
        for thread in list(self._threads):
            thread.cancel()
        self._search_thread = None

    # ------------------------------------------------------------------ preview payloads
    def _item_meta(self, item: Any) -> str:
        if item is None:
            return ""
        parts: list[str] = []
        category = getattr(item, "category", "")
        if category:
            parts.append(self._t(f"nav.{category}"))
        size = format_size(getattr(item, "size_bytes", None))
        if size:
            parts.append(size)
        return " / ".join(part for part in parts if part)

    def _can_reveal(self, item: Any) -> bool:
        return (
            item is not None
            and bool(getattr(item, "full_path", ""))
            and getattr(item, "category", "") != "bookmarks"
        )

    def _hit_display_path(self, item: Any, hit: TextHit) -> str:
        relative = hit.relative_path
        if item is not None:
            full_path = str(getattr(item, "full_path", ""))
            if full_path:
                base = Path(full_path)
                if getattr(item, "kind", "") == "folder" and relative:
                    return str(base.joinpath(*PurePosixPath(relative).parts))
                return str(base)
        return relative

    def _hit_preview(self, hit: TextHit, title: str, item: Any) -> PreviewData:
        source_label = self._t(f"fulltext.source.{hit.source_kind}")
        meta = " / ".join(part for part in (source_label, self._item_meta(item)) if part)
        return PreviewData(
            kind="item",
            title=title,
            meta=meta,
            path=self._hit_display_path(item, hit),
            snippet=hit.snippet,
            can_reveal=self._can_reveal(item),
            can_locate=True,
        )

    def _metadata_preview(self, item: Any) -> PreviewData:
        return PreviewData(
            kind="item",
            title=item.effective_title,
            meta=self._item_meta(item),
            path=str(getattr(item, "full_path", "") or getattr(item, "relative_path", "")),
            snippet=self._t("fulltext.preview.metadata_only"),
            can_reveal=self._can_reveal(item),
            can_locate=False,
        )

    def _collection_preview(self, record: Any) -> PreviewData:
        description = record.description.strip()
        meta = " / ".join(
            part
            for part in (
                self._t("fulltext.preview.kind.collection"),
                self._t("fulltext.result.collection_meta", count=record.item_count),
            )
            if part
        )
        return PreviewData(
            kind="collection",
            title=record.name,
            meta=meta,
            snippet=description or record.name,
        )

    def _filter_preview(self, saved: SavedFilter) -> PreviewData:
        return PreviewData(
            kind="filter",
            title=saved.name,
            meta=self._t("fulltext.preview.kind.filter"),
            snippet=saved.name,
        )

    def _finish_results(self, query: str, hits: list[TextHit]) -> None:
        self._active_query = query
        self.activated_action = "open"
        body_item_ids = {hit.item_id for hit in hits}
        try:
            metadata_items = [
                item
                for item in self._context.library.list_items(None, query, include_text=False)
                if item.id not in body_item_ids
            ][:20]
        except Exception:
            logger.exception("Catalog metadata search failed")
            metadata_items = []
        collections = self._search_collections(query)[:20]
        saved_filters = self._search_filters(query)[:20]
        titles: dict[int, str] = {}
        items_by_id: dict[int, Any] = {}
        if hits or metadata_items:
            ids = {hit.item_id for hit in hits} | {item.id for item in metadata_items}
            try:
                loaded = self._context.library.get_items_by_ids(sorted(ids))
            except Exception:
                logger.exception("Could not load item details for search results")
                loaded = {}
            items_by_id.update(loaded)
            titles = {item_id: item.effective_title for item_id, item in loaded.items()}
        for item in metadata_items:
            titles.setdefault(item.id, item.effective_title)
            items_by_id.setdefault(item.id, item)

        for hit in hits:
            title = titles.get(hit.item_id) or self._t("fulltext.untitled_item", id=hit.item_id)
            source_label = self._t(f"fulltext.source.{hit.source_kind}")
            text = self._t(
                "fulltext.result.body",
                source=source_label,
                title=title,
                path=hit.relative_path,
                chunk=hit.chunk_index + 1,
                snippet=hit.snippet,
            )
            hint_key = (
                "fulltext.result.hint.jump"
                if hit.source_kind in {"txt", "epub"}
                else "fulltext.result.hint.snippet"
            )
            text = f"{text}\n{self._t(hint_key)}"
            lines = text.splitlines()
            self._append_row(
                "item",
                hit.item_id,
                text,
                hit=hit,
                primary=lines[0] if lines else text,
                secondary=lines[1] if len(lines) > 1 else "",
                extra=lines[2] if len(lines) > 2 else "",
                preview=self._hit_preview(hit, title, items_by_id.get(hit.item_id)),
            )
            self.result_counts["body"] += 1
        for item in metadata_items:
            category = self._t(f"nav.{item.category}")
            text = self._t(
                "fulltext.result.item",
                title=item.effective_title,
                category=category,
                path=item.relative_path,
            )
            self._append_row(
                "item",
                item.id,
                text,
                preview=self._metadata_preview(item),
            )
            self.result_counts["item"] += 1
        for record in collections:
            description = record.description.strip()
            meta = description or self._t(
                "fulltext.result.collection_meta", count=record.item_count
            )
            text = self._t(
                "fulltext.result.collection",
                name=record.name,
                meta=meta,
            )
            self._append_row(
                "collection",
                record.id,
                text,
                preview=self._collection_preview(record),
            )
            self.result_counts["collection"] += 1
        for saved in saved_filters:
            text = self._t("fulltext.result.filter", name=saved.name)
            self._append_row(
                "filter",
                saved.id,
                text,
                preview=self._filter_preview(saved),
            )
            self.result_counts["filter"] += 1

        total = sum(self.result_counts.values())
        self._summary_label.setText(
            self._t(
                "fulltext.summary",
                body=self.result_counts["body"],
                items=self.result_counts["item"],
                collections=self.result_counts["collection"],
                filters=self.result_counts["filter"],
                indexed=self._index_line(),
            )
        )
        if total == 0:
            self._show_empty(
                self._t("fulltext.empty.no_results_title"),
                self._t("fulltext.empty.no_results_desc", query=query),
            )
        else:
            self._show_results()

    def _index_line(self) -> str:
        return self._stats_line()

    @staticmethod
    def _compact_hits(hits: list[TextHit]) -> list[TextHit]:
        counts: dict[tuple[int, str], int] = {}
        compacted: list[TextHit] = []
        for hit in hits:
            key = (hit.item_id, hit.relative_path)
            count = counts.get(key, 0)
            if count >= 3:
                continue
            counts[key] = count + 1
            compacted.append(hit)
            if len(compacted) >= 45:
                break
        return compacted

    def _search_collections(self, query: str) -> list[Any]:
        try:
            records = self._context.collections.list_collections()
        except Exception:
            logger.exception("Could not list collections for search")
            return []
        ids = self._entity_ids(query, "collection")
        if ids is None:
            folded = query.casefold()
            matches = [
                record
                for record in records
                if folded in record.name.casefold() or folded in record.description.casefold()
            ]
        else:
            matches = [record for record in records if record.id in ids]
        matches.sort(key=lambda record: (record.name.casefold(), record.id))
        return matches

    def _search_filters(self, query: str) -> list[SavedFilter]:
        try:
            records = self._filters.list_filters()
        except Exception:
            logger.exception("Could not list saved filters for search")
            return []
        ids = self._entity_ids(query, "saved_filter")
        if ids is None:
            folded = query.casefold()
            matches = [record for record in records if folded in record.name.casefold()]
        else:
            matches = [record for record in records if record.id in ids]
        matches.sort(key=lambda record: (record.name.casefold(), record.id))
        return matches

    def _entity_ids(self, query: str, entity_type: str) -> set[int] | None:
        try:
            return search_entity_ids_for_database(self._context.database, query, entity_type)
        except Exception:
            logger.exception("Entity search failed for %s", entity_type)
            return None

    # ------------------------------------------------------------------ rows / activation
    def _append_row(
        self,
        kind: str,
        entity_id: int,
        text: str,
        *,
        hit: TextHit | None = None,
        primary: str | None = None,
        secondary: str | None = None,
        extra: str = "",
        preview: PreviewData | None = None,
    ) -> None:
        row = QListWidgetItem(text)
        row.setData(Qt.ItemDataRole.UserRole, (kind, int(entity_id), hit, preview))
        self._row_entries.append((kind, text))
        self._list.addItem(row)
        if "\n" in text:
            if primary is None or secondary is None:
                split_primary, split_secondary = split_row_text(text)
                primary = split_primary if primary is None else primary
                secondary = split_secondary if secondary is None else secondary
            apply_two_line_row(
                self._list,
                row,
                primary=primary,
                secondary=secondary,
                extra=extra,
            )

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        self._activate(item)

    def _open_selected(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        self._activate(item)

    def _activate(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(data, tuple) or len(data) not in {2, 3, 4}:
            return
        kind, entity_id = data[0], data[1]
        hit = data[2] if len(data) >= 3 else None
        if kind not in {"item", "collection", "filter"}:
            return
        self.activated_action = "open"
        self.activated_kind = str(kind)
        self.activated_id = int(entity_id)
        if isinstance(hit, TextHit):
            self.activated_hit = hit
            self.activated_query = self._active_query or self._query_input.text().strip()
        else:
            self.activated_hit = None
            self.activated_query = ""
        self.accept()

    def _update_open_button(self) -> None:
        enabled = (
            self._enabled and self._list.currentItem() is not None and not self._list.isHidden()
        )
        self._open_button.setEnabled(enabled)

    def _refresh_row_heights(self) -> None:
        if not hasattr(self, "_list") or not hasattr(self, "_row_entries"):
            return
        metrics = self._list.fontMetrics()
        width = max(180, self._list.viewport().width() - 32)
        wrap_flags = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
        for index in range(self._list.count()):
            item = self._list.item(index)
            if item is None:
                continue
            height = 0
            for paragraph in item.text().split("\n") or [""]:
                bounds = metrics.boundingRect(QRect(0, 0, width, 10000), wrap_flags, paragraph)
                height += max(metrics.lineSpacing(), bounds.height())
            item.setSizeHint(QSize(0, height + 20))

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self._apply_preview_orientation()
        self._refresh_row_heights()

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._apply_preview_orientation()
        if self._preview_visible and not self._body_splitter.isHidden():
            self._apply_splitter_sizes()
        self._refresh_row_heights()
