"""First-level mixed collections page: cards, filters and opening members."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ....categories import CATEGORY_LABEL_KEYS
from ....filesystem import walk_without_links
from ....games import GameLaunchError, launch_game_process
from ....library import LibraryItem
from ....media_files import IMAGE_EXTENSIONS
from ....mixed import MixedCollection, MixedMember
from ....path_identity import extension_key
from ...dialog_utils import exec_and_release
from ...endfield_widgets import ChamferButton as QPushButton
from ...formatting import format_clock
from ...motion import fade_in
from ...paint_kit import SPACE_SCALE as S
from ...player_dialog import PlayerDialog
from ...viewmodels import QueryListViewModel
from ..common.card_page import LibraryCardsPage
from ..images.image_page import AlbumBrowserDialog
from .mixed_manager_dialog import MixedCollectionsManagerDialog

logger = logging.getLogger(__name__)

_TYPE_KEYS = {**CATEGORY_LABEL_KEYS, "mixed": "mixed.type.mixed"}


def _media_count_summary(record: MixedCollection, t) -> str:
    order = ("images", "voice", "games", "videos")
    parts = [
        t(f"mixed.count.{category}", count=record.type_counts[category])
        for category in order
        if record.type_counts.get(category)
    ]
    return " / ".join(parts) if parts else t("mixed.empty_badge")


class MixedCollectionsPage(LibraryCardsPage):
    """Display mixed collections without duplicating any built-in collection UI."""

    openLibraryItem = Signal(object)
    launchGameRequested = Signal(object)
    scanRequested = Signal()
    contentChanged = Signal()

    def __init__(
        self,
        context,
        parent: QWidget | None = None,
        *,
        defer_load: bool = False,
    ) -> None:
        super().__init__(
            context,
            parent,
            grid_object_name="mixedCardGrid",
            categories=("images", "videos", "voice", "games", "mixed"),
            emit_empty_detail=False,
        )
        self._service = context.mixed
        self._collections: dict[int, MixedCollection] = {}
        self._collection: MixedCollection | None = None
        self._node_stack: list[MixedMember] = []
        self._members: dict[str, MixedMember] = {}
        self._filter = "all"
        self._query = ""
        self.list_state: QueryListViewModel[str] = QueryListViewModel()
        self._build_ui()
        if not defer_load:
            self.refresh()

    def _build_ui(self) -> None:
        t = self._t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])
        bar = QHBoxLayout()
        bar.setSpacing(S["sm"])
        self.back_button = QPushButton(t("mixed.page.back"), self)
        self.back_button.setObjectName("secondaryButton")
        self.back_button.clicked.connect(self.go_back)
        bar.addWidget(self.back_button)
        self.breadcrumb_label = QLabel(t("mixed.page.root_title"), self)
        self.breadcrumb_label.setObjectName("dialogDescription")
        bar.addWidget(self.breadcrumb_label)
        bar.addStretch(1)
        self.filter_combo = QComboBox(self)
        self.filter_combo.setObjectName("mixedFilterCombo")
        for key in ("all", "images", "voice", "videos", "games"):
            self.filter_combo.addItem(t(f"mixed.filter.{key}"), key)
        self.filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.filter_combo)
        self.manage_button = QPushButton(t("mixed.page.manage"), self)
        self.manage_button.setObjectName("primaryButton")
        self.manage_button.clicked.connect(self._open_manager)
        bar.addWidget(self.manage_button)
        layout.addLayout(bar)
        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("settingsHint")
        layout.addWidget(self.summary_label)
        self._add_card_area(layout)
        self.grid.selectionModel().currentChanged.connect(self._remember_card_selection)

    # Catalog lookup uses named placeholders instead of QObject.tr's positional signature.
    def tr(self, key: str, **kwargs) -> str:  # type: ignore[override]
        return self._context.translator.tr(key, **kwargs)

    def retranslate(self) -> None:
        """Refresh static chrome and filter labels after a language switch."""
        t = self._t
        self.back_button.setText(t("mixed.page.back"))
        self.manage_button.setText(t("mixed.page.manage"))
        if self._collection is None:
            self.breadcrumb_label.setText(t("mixed.page.root_title"))
        current = self.filter_combo.currentData()
        self.filter_combo.blockSignals(True)
        for index, key in enumerate(("all", "images", "voice", "videos", "games")):
            if index < self.filter_combo.count():
                self.filter_combo.setItemText(index, t(f"mixed.filter.{key}"))
        self.filter_combo.blockSignals(False)
        if current is not None:
            self.filter_combo.setCurrentIndex(max(0, self.filter_combo.findData(current)))
        self.refresh(self._query)

    # ------------------------------------------------------------------ state
    def _remember_card_selection(self, current, previous=None) -> None:
        del previous
        row = current.row() if current is not None and current.isValid() else -1
        if 0 <= row < len(self._grid_row_keys):
            self.list_state.set_selected_keys((self._grid_row_keys[row],))
        else:
            self.list_state.set_selected_keys(())

    def _selection_keys(self) -> tuple[str, ...]:
        row = self.grid.currentIndex().row()
        if 0 <= row < len(self._grid_row_keys):
            return (self._grid_row_keys[row],)
        return ()

    def _restore_card_selection(self) -> None:
        keys = self.list_state.restored_keys(self._grid_row_keys)
        if not keys:
            return
        row = self._grid_row_index.get(keys[0])
        if row is None:
            return
        index = self.grid.model().index(row, 0)
        self.grid.setCurrentIndex(index)

    def refresh(self, query: str = "") -> None:
        self._query = query.strip()
        generation = self.list_state.request(self._query, preserve_keys=self._selection_keys())
        try:
            if self._collection is not None:
                try:
                    self._collection = self._service.get_collection(self._collection.id)
                except Exception:
                    logger.exception("Selected mixed collection disappeared")
                    self._collection = None
                    self._node_stack.clear()
            if self._collection is None:
                self._render_collections(generation)
            else:
                self._render_members(generation)
        except Exception as exc:
            if generation is not None:
                self.list_state.fail(generation, str(exc))
            raise
        self.contentChanged.emit()

    def go_back(self) -> None:
        if self._node_stack:
            self._node_stack.pop()
            generation = self.list_state.request(self._query)
            self._render_members(generation)
            self.contentChanged.emit()
        elif self._collection is not None:
            self._collection = None
            self._node_stack.clear()
            self._filter = "all"
            self.filter_combo.blockSignals(True)
            self.filter_combo.setCurrentIndex(0)
            self.filter_combo.blockSignals(False)
            generation = self.list_state.request(self._query)
            self._render_collections(generation)
            self.contentChanged.emit()
        else:
            self.scanRequested.emit()

    def open_collection(self, collection_id: int) -> None:
        self._collection = self._service.get_collection(collection_id)
        self._node_stack.clear()
        generation = self.list_state.request(self._query)
        self._render_members(generation)
        self.contentChanged.emit()

    @property
    def current_collection_id(self) -> int | None:
        return self._collection.id if self._collection is not None else None

    def _on_filter_changed(self, _index: int) -> None:
        self._filter = str(self.filter_combo.currentData() or "all")
        if self._collection is not None:
            generation = self.list_state.request(self._query)
            self._render_members(generation)

    def _set_empty(self, title: str, description: str) -> None:
        self.empty_title.setText(title)
        self.empty_description.setText(description)
        self.empty_state.setVisible(True)

    # ------------------------------------------------------------------ rendering
    def _node_cover(self, member: MixedMember) -> str | None:
        try:
            if member.library_item is not None:
                item = member.library_item
                if item.cover_path:
                    return item.cover_path
                if item.category == "images" and item.availability == "available":
                    if item.kind == "folder":
                        return self._context.images.first_image(item.full_path)
                    if extension_key(item.name) in IMAGE_EXTENSIONS:
                        return item.full_path
                return None
            if member.availability != "available":
                return None
            if member.category == "images" or extension_key(member.name) in IMAGE_EXTENSIONS:
                if member.is_folder:
                    return self._context.images.first_image(member.full_path)
                if extension_key(member.name) in IMAGE_EXTENSIONS:
                    return member.full_path
        except Exception:
            logger.debug("Could not resolve cover for mixed member %s", member.id, exc_info=True)
        return None

    def _collection_cover(self, record: MixedCollection) -> str | None:
        if record.effective_cover_node_id is None:
            return None
        try:
            roots = self._service.list_root_members(record.id)
        except Exception:
            return None
        member = next((node for node in roots if node.id == record.effective_cover_node_id), None)
        return self._node_cover(member) if member is not None else None

    def _render_collections(self, generation: int | None = None) -> None:
        t = self.tr
        records = self._service.list_collections()
        visible = [record for record in records if not record.is_empty]
        text = self._query.casefold()
        if text:
            visible = [record for record in visible if text in record.name.casefold()]
        self._collections = {record.id: record for record in visible}
        items: list[LibraryItem] = []
        keys: list[str] = []
        for index, record in enumerate(visible):
            items.append(
                self._card_item(
                    index,
                    category="mixed",
                    title=record.name,
                    name=record.name,
                    kind="folder",
                    cover_path=self._collection_cover(record),
                    availability="available",
                    full_path=record.source_path,
                    relative_path=record.source_relpath,
                    badges=(
                        t("mixed.card_badge", members=record.member_count),
                        _media_count_summary(record, t),
                    ),
                )
            )
            keys.append(f"collection:{record.id}")
        self._set_grid_items(items, keys)
        self.back_button.setVisible(False)
        self.breadcrumb_label.setVisible(False)
        self.filter_combo.setVisible(False)
        self.manage_button.setVisible(True)
        self.summary_label.setVisible(False)
        self.grid.setVisible(bool(items))
        self.empty_state.setVisible(not items)
        if not items:
            if text:
                self._set_empty(
                    t("mixed.page.empty_search_title"),
                    t("mixed.page.empty_search", query=self._query),
                )
            else:
                self._set_empty(
                    t("mixed.page.empty_title"),
                    t("mixed.page.empty"),
                )
        if generation is not None:
            self.list_state.apply_result(generation, keys, total=len(items))
            self._restore_card_selection()

    def _current_nodes(self) -> list[MixedMember]:
        if self._collection is None:
            return []
        if self._node_stack:
            return self._service.list_child_members(self._node_stack[-1].id)
        nodes = self._service.list_root_members(self._collection.id)
        if self._filter != "all":
            nodes = [node for node in nodes if node.category == self._filter]
        if self._query:
            needle = self._query.casefold()
            nodes = [
                node
                for node in nodes
                if needle in node.name.casefold() or needle in node.effective_title.casefold()
            ]
        return nodes

    def _member_subtitle(self, member: MixedMember) -> str:
        t = self.tr
        type_label = t(_TYPE_KEYS.get(member.category, "mixed.type.mixed"))
        if (
            member.category == "games"
            and member.library_item is not None
            and member.source_kind != "managed"
        ):
            # Linked library games share the normal game session ledger; show
            # their accumulated play time right on the mixed-collection card.
            try:
                stats = self._context.games.stats(member.library_item.id)
                if stats.total_seconds > 0:
                    return t(
                        "mixed.member_game_time",
                        time=format_clock(stats.total_seconds),
                    )
            except Exception:
                logger.debug("Could not read game stats for mixed member %s", member.id)
        if member.is_folder:
            if member.category == "images":
                try:
                    images, folders = self._context.images.folder_counts(member.full_path)
                    return t(
                        "mixed.member_folder_counts",
                        type=type_label,
                        images=images,
                        folders=folders,
                    )
                except Exception:
                    logger.debug(
                        "Could not read image folder counts for mixed member %s", member.id
                    )
            return t("mixed.member_folder", type=type_label)
        return type_label

    def _render_members(self, generation: int | None = None) -> None:
        t = self.tr
        if self._collection is None:
            return
        nodes = self._current_nodes()
        self._members = {f"member:{node.id}": node for node in nodes}
        items: list[LibraryItem] = []
        keys: list[str] = []
        for index, node in enumerate(nodes):
            items.append(
                self._card_item(
                    index,
                    category=node.category if node.category in _TYPE_KEYS else "mixed",
                    title=node.effective_title,
                    name=node.name,
                    kind="folder" if node.is_folder else node.kind,
                    cover_path=self._node_cover(node),
                    availability=node.availability,
                    full_path=node.full_path,
                    relative_path=node.relative_path or node.name,
                    badges=(self._member_subtitle(node),) if node.is_folder else (),
                )
            )
            keys.append(f"member:{node.id}")
        self._set_grid_items(items, keys)
        self.back_button.setVisible(True)
        self.breadcrumb_label.setVisible(True)
        self.filter_combo.setVisible(not self._node_stack)
        self.manage_button.setVisible(False)
        names = [self._collection.name] + [node.name for node in self._node_stack]
        self.breadcrumb_label.setText(" / ".join([t("mixed.page.root_title"), *names]))
        self.summary_label.setVisible(True)
        self.summary_label.setText(t("mixed.page.collection_summary", count=len(nodes)))
        self.grid.setVisible(bool(items))
        self.empty_state.setVisible(not items)
        if not items:
            self._set_empty(
                t("mixed.page.empty_collection_title"),
                t("mixed.page.empty_collection"),
            )
        if generation is not None:
            self.list_state.apply_result(generation, keys, total=len(items))
            self._restore_card_selection()
        fade_in(self.grid)

    # ------------------------------------------------------------------ actions
    def _activate_card(self, key: str) -> None:
        if key.startswith("collection:"):
            try:
                collection_id = int(key.split(":", 1)[1])
                self.open_collection(collection_id)
            except Exception as exc:
                logger.exception("Could not open mixed collection")
                QMessageBox.warning(self, self.tr("mixed.page.error_title"), str(exc))
            return
        member = self._members.get(key)
        if member is None:
            return
        if (
            member.is_folder
            and member.category in ("mixed", "games")
            and member.source_kind == "managed"
        ):
            if member.category == "games":
                if member.library_item is not None:
                    self.launchGameRequested.emit(member.library_item)
                    return
                self._launch_managed(member)
                return
            self._node_stack.append(member)
            self._render_members()
            return
        self._open_member(member)

    def _open_member(self, member: MixedMember) -> None:
        try:
            if member.library_item is not None:
                item = member.library_item
                if item.category == "games":
                    self.launchGameRequested.emit(item)
                    return
                if item.category == "images":
                    if item.kind == "folder":
                        dialog = AlbumBrowserDialog(
                            self._context,
                            self,
                            folder_path=item.full_path,
                            title=item.effective_title,
                        )
                        exec_and_release(dialog)
                    else:
                        self.openLibraryItem.emit(item)
                else:
                    self.openLibraryItem.emit(item)
                return
            if not member.availability == "available":
                QMessageBox.information(
                    self,
                    self.tr("mixed.page.unavailable_title"),
                    self.tr("mixed.page.unavailable", name=member.name),
                )
                return
            if member.category == "images":
                target = Path(member.full_path)
                if member.is_folder:
                    dialog = AlbumBrowserDialog(
                        self._context, self, folder_path=target, title=member.effective_title
                    )
                else:
                    dialog = AlbumBrowserDialog(
                        self._context,
                        self,
                        folder_path=target.parent,
                        title=target.parent.name,
                        initial_image=str(target),
                    )
                exec_and_release(dialog)
                return
            if member.category in ("videos", "voice"):
                files = self._discover_managed_files(member)
                if not files:
                    QMessageBox.information(
                        self,
                        self.tr("mixed.page.unavailable_title"),
                        self.tr("mixed.page.no_playable"),
                    )
                    return
                synthetic = self._synthetic_item(member)
                player_dialog = PlayerDialog(
                    self._context,
                    synthetic,
                    files,
                    self,
                    track_activity=False,
                )
                exec_and_release(player_dialog)
                return
            if member.category == "games":
                if member.library_item is not None:
                    self.launchGameRequested.emit(member.library_item)
                    return
                self._launch_managed(member)
                return
            if member.is_folder:
                self._node_stack.append(member)
                self._render_members()
        except Exception as exc:
            logger.exception("Could not open mixed member %s", member.id)
            QMessageBox.warning(self, self.tr("mixed.page.error_title"), str(exc))

    def _discover_managed_files(self, member: MixedMember):
        from ....media_files import MediaFile, natural_sort_key

        extensions = (
            (
                ".mp4",
                ".mkv",
                ".webm",
                ".avi",
                ".mov",
                ".m4v",
                ".ts",
                ".m2ts",
                ".wmv",
                ".flv",
                ".mpg",
                ".mpeg",
                ".ogv",
                ".3gp",
                ".rmvb",
            )
            if member.category == "videos"
            else (
                ".mp3",
                ".flac",
                ".wav",
                ".m4a",
                ".aac",
                ".ogg",
                ".opus",
                ".wma",
                ".ape",
                ".mka",
                ".aiff",
                ".aif",
            )
        )
        root = Path(member.full_path)
        if not root.is_dir():
            if root.is_file() and root.suffix.lower() in extensions:
                return [MediaFile(path=root, relative_path=root.name)]
            return []
        found: list[MediaFile] = []
        for directory, _subdirs, filenames in walk_without_links(
            root, prune_dirs=lambda name: name.startswith(".")
        ):
            for name in filenames:
                if name.startswith(".") or Path(name).suffix.lower() not in extensions:
                    continue
                path = Path(directory) / name
                try:
                    relative = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                found.append(MediaFile(path=path, relative_path=relative))
        found.sort(key=lambda media: natural_sort_key(media.relative_path))
        return found

    def _synthetic_item(self, member: MixedMember) -> LibraryItem:
        from datetime import UTC, datetime

        category = member.category
        if category == "videos" and member.is_folder:
            category = "anime"
        root = str(
            Path(member.full_path).parent if not member.is_folder else Path(member.full_path)
        )
        return LibraryItem(
            id=0,
            root_id=0,
            category=category,
            relative_path=member.relative_path or member.name,
            name=member.name,
            title=member.effective_title,
            kind=member.kind,
            size_bytes=member.size_bytes,
            modified_ns=member.modified_ns,
            indexed_at=datetime.now(UTC).isoformat(timespec="seconds"),
            is_missing=False,
            availability="available",
            root_path=root,
            full_path=member.full_path,
            display_title=member.effective_title,
        )

    def _launch_managed(self, member: MixedMember) -> None:
        root = Path(member.full_path)
        executable: Path | None = None
        if root.is_file() and root.suffix.casefold() == ".exe":
            executable = root
        elif root.is_dir():
            for directory, _subdirs, filenames in walk_without_links(
                root, prune_dirs=lambda name: name.startswith(".")
            ):
                for name in sorted(filenames, key=str.casefold):
                    if name.casefold().endswith(".exe"):
                        executable = Path(directory) / name
                        break
                if executable is not None:
                    break
        if executable is None:
            QMessageBox.information(
                self,
                self.tr("mixed.page.unavailable_title"),
                self.tr("mixed.page.no_executable"),
            )
            return
        try:
            session = launch_game_process(executable)
            session.close_tracking()
        except GameLaunchError as exc:
            QMessageBox.warning(self, self.tr("mixed.page.error_title"), str(exc))

    def _open_manager(self) -> None:
        dialog = MixedCollectionsManagerDialog(
            self._context,
            self,
            self._collection.id if self._collection is not None else None,
        )
        dialog.exec()
        requested = getattr(dialog, "open_collection_id", None)
        dialog.deleteLater()
        if requested is not None:
            try:
                self.open_collection(requested)
                return
            except Exception:
                logger.exception("Could not open requested mixed collection")
        self.refresh()
