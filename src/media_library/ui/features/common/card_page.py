"""Shared card grid, empty state, selection keys, and thumbnail jobs for feature pages."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QModelIndex, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ....library import LibraryItem
from ....tasks.jobs import JobManager, JobSpec
from ...library_view import (
    CELL_HEIGHT,
    CELL_WIDTH,
    LibraryCardDelegate,
    LibraryGridView,
    LibraryListModel,
)
from ...paint_kit import SPACE_SCALE as S


class LibraryCardsPage(QWidget):
    """Common widget scaffolding for the image and mixed-collection card pages."""

    detailItemChanged = Signal(object)

    def __init__(
        self,
        context,
        parent: QWidget | None,
        *,
        grid_object_name: str,
        categories: Sequence[str],
        thumbnail_prefix: str,
        emit_empty_detail: bool,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self._jobs = JobManager(self)
        self._jobs.event.connect(self._on_thumbnail_event)
        self._grid_object_name = grid_object_name
        self._card_categories = tuple(categories)
        self._thumbnail_prefix = thumbnail_prefix
        self._emit_empty_detail = emit_empty_detail
        self._grid_row_keys: list[str] = []
        self._grid_row_index: dict[str, int] = {}

    @property
    def card_count(self) -> int:
        return len(self._grid_row_keys)

    def _add_card_area(self, layout: QVBoxLayout) -> None:
        t = self._t
        self._grid_model = LibraryListModel(self)
        self._delegate = LibraryCardDelegate(self)
        self._delegate.thumbnails = getattr(self._context, "thumbnails", None)
        self._delegate.set_texts(
            category_labels={key: t(f"nav.{key}") for key in self._card_categories},
            cover_labels={key: t(f"library.cover.{key}") for key in self._card_categories},
            status_labels={
                "offline": t("library.status.offline"),
                "missing": t("library.status.missing"),
            },
            folder_label=t("library.kind.folder"),
        )
        self.grid = LibraryGridView(self)
        self.grid.setObjectName(self._grid_object_name)
        self.grid.setModel(self._grid_model)
        self.grid.setItemDelegate(self._delegate)
        self.grid.setViewMode(LibraryGridView.ViewMode.IconMode)
        self.grid.setFlow(LibraryGridView.Flow.LeftToRight)
        self.grid.setWrapping(True)
        self.grid.setResizeMode(LibraryGridView.ResizeMode.Adjust)
        self.grid.setMovement(LibraryGridView.Movement.Static)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setUniformItemSizes(True)
        self.grid.setSpacing(0)
        self.grid.setGridSize(QSize(CELL_WIDTH, CELL_HEIGHT))
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid.setMouseTracking(True)
        self.grid.setFrameShape(QFrame.Shape.NoFrame)
        self.grid.doubleClicked.connect(self._on_grid_double_clicked)
        layout.addWidget(self.grid, 1)
        self.empty_state = QWidget(self)
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(S["xxl"], S["lg"], S["xxl"], S["lg"])
        empty_layout.addStretch(1)
        self.empty_title = QLabel("", self.empty_state)
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setWordWrap(True)
        self.empty_description = QLabel("", self.empty_state)
        self.empty_description.setObjectName("emptyDescription")
        self.empty_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_description.setWordWrap(True)
        empty_layout.addWidget(self.empty_title)
        empty_layout.addSpacing(S["sm"])
        empty_layout.addWidget(self.empty_description)
        empty_layout.addStretch(1)
        layout.addWidget(self.empty_state, 1)
        self.empty_state.setVisible(False)

    def _card_item(
        self,
        index: int,
        *,
        title: str,
        name: str,
        kind: str,
        cover_path: str | None,
        availability: str,
        full_path: str,
        relative_path: str,
        badges: tuple[str, ...] = (),
        category: str = "images",
    ) -> LibraryItem:
        return LibraryItem(
            id=-(index + 1),
            root_id=-1,
            category=category,
            relative_path=relative_path,
            name=name,
            title=title,
            kind=kind,
            size_bytes=None,
            modified_ns=None,
            indexed_at="",
            is_missing=availability != "available",
            availability=availability,
            root_path="",
            full_path=full_path,
            display_title=title,
            cover_path=cover_path,
            badges=badges,
        )

    def _set_grid_items(self, items: list[LibraryItem], keys: list[str]) -> None:
        self._grid_row_keys = list(keys)
        self._grid_row_index = {}
        for row, key in enumerate(self._grid_row_keys):
            self._grid_row_index.setdefault(key, row)
        self._grid_model.set_items(items)
        if self._emit_empty_detail:
            self.detailItemChanged.emit(None)
        cache = getattr(self._context, "thumbnails", None)
        if cache is None:
            return
        for item in items:
            cover = item.cover_path
            if not cover:
                continue
            key = f"{self._thumbnail_prefix}:{abs(hash(cover))}:{cover}"

            def runner(ctx, path=cover) -> str:
                del ctx
                return str(cache.get_or_create(path))

            self._jobs.start(JobSpec(key, "thumbnail", runner, group="thumbnail"))

    def _on_thumbnail_event(self, event) -> None:
        if event.key.startswith(f"{self._thumbnail_prefix}:") and event.event in (
            "finished",
            "failed",
            "cancelled",
        ):
            self.grid.viewport().update()

    def _on_grid_double_clicked(self, index: QModelIndex) -> None:
        if 0 <= index.row() < len(self._grid_row_keys):
            self._activate_card(self._grid_row_keys[index.row()])

    def _activate_card(self, key: str) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


__all__ = ["LibraryCardsPage"]
