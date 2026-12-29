"""Image category root grid and reusable layered album browser."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QModelIndex, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ....images.models import AlbumView, ImageRootEntry
from ....library import LibraryItem
from ....media_files import IMAGE_EXTENSIONS, MediaFile
from ...collections_dialog import CollectionItemPickerDialog
from ...dialog_base import fit_dialog_to_screen
from ...dialog_utils import exec_and_release
from ...endfield_polish import polish_endfield
from ...image_compare import (
    MAX_COMPARE_IMAGES,
    MIN_COMPARE_IMAGES,
    ImageCompareDialog,
)
from ...image_viewer import ImageViewerDialog
from ...motion import fade_in
from ...paint_kit import SPACE_SCALE as S
from ...service_contracts import TranslatorText
from ...viewmodels import (
    ImageBrowserViewModel,
    ImageChromeState,
    QueryListViewModel,
)
from ..common.card_page import LibraryCardsPage
from ..common.error_presenter import ErrorPresenter
from ..shell import (
    AppShell,
    ChromeModel,
    QueryState,
    ViewState,
    view_state_from_chrome,
)

logger = logging.getLogger(__name__)


def _subtitle(kind: str, image_count: int, folder_count: int, t) -> str:
    if kind == "collection":
        return t("image.page.collection_badge", count=image_count)
    if kind == "image_folder":
        return t("image.page.folder_badge", images=image_count, folders=folder_count)
    return ""


class ImageBrowserWidget(LibraryCardsPage):
    """Root image grid or layered album view; changes stay local to the gallery."""

    changed = Signal()
    message = Signal(str)

    def __init__(
        self,
        context,
        parent: QWidget | None = None,
        *,
        defer_load: bool = False,
        chrome_shell_factory: Callable[[QWidget, TranslatorText], AppShell] | None = None,
    ) -> None:
        super().__init__(
            context,
            parent,
            grid_object_name="imageCardGrid",
            categories=("images",),
            emit_empty_detail=True,
        )
        self._service = context.images
        self._album_stack: list[AlbumView] = []
        self._root_entries: dict[str, ImageRootEntry] = {}
        self._view: AlbumView | None = None
        self._library_by_id: dict[int, LibraryItem] = {}
        self._library_by_path: dict[str, LibraryItem] = {}
        self._image_roots: list[str] = []
        self._library_lookup_fresh = False
        self._root_hidden_count = 0
        self._root_image_total = 0
        self._root_query = ""
        self._chrome_empty = True
        self._chrome_shell_factory = chrome_shell_factory
        self._browser_view_model = ImageBrowserViewModel()
        self.list_state: QueryListViewModel[str] = QueryListViewModel()
        self._view_generation = 0
        self._build_ui()
        if not defer_load:
            self.show_root()

    def _default_chrome_shell(self, parent: QWidget, translator: TranslatorText) -> AppShell:
        return AppShell(
            parent,
            translator=translator,
            button_factory=QPushButton,
            preferred_action_object_name="secondaryButton",
            summary_tone="muted",
            heading_object_name="imageBreadcrumb",
            shell_object_name="imageNavBar",
        )

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["sm"])
        factory = self._chrome_shell_factory or self._default_chrome_shell
        self._chrome_shell = factory(self, self._context.translator)
        self._chrome_shell.actionTriggered.connect(self._handle_chrome_action)
        layout.addWidget(self._chrome_shell)
        self._add_card_area(layout)
        self.grid.selectionModel().currentChanged.connect(self._on_grid_current_changed)
        self.grid.selectionModel().selectionChanged.connect(self._on_grid_selection_changed)
        self._render_chrome()
        self.nav_bar = self._chrome_shell
        self.back_button = self._chrome_shell.button("back")
        self.breadcrumb_label = self._chrome_shell.heading_label
        self.compare_button = self._chrome_shell.button("compare")
        self.hidden_button = self._chrome_shell.button("hidden")
        self.add_button = self._chrome_shell.button("add")
        self.summary_label = self._chrome_shell.summary_label

    # Catalog lookup uses named placeholders instead of QObject.tr's positional signature.
    def tr(self, key: str, **kwargs) -> str:  # type: ignore[override]
        return self._context.translator.tr(key, **kwargs)

    @property
    def chrome_shell(self) -> AppShell:
        return self._chrome_shell

    @property
    def chrome_model(self) -> ChromeModel:
        return self._chrome_model

    def view_snapshot(self) -> ChromeModel:
        return self._chrome_model

    def view_state(self) -> ViewState:
        """Return the stable page state contract (U8); widgets stay private."""
        query = (
            QueryState(search=self._root_query, view_mode="cards")
            if not self._album_stack
            else None
        )
        return view_state_from_chrome(
            self._chrome_model,
            generation=self._view_generation,
            query=query,
            translate=self.tr,
        )

    def apply_theme(self) -> None:
        self._chrome_shell.apply_theme()

    def dispose(self) -> None:
        self._chrome_shell.dispose()

    def retranslate(self) -> None:
        self._render_chrome()
        if self._chrome_empty:
            if self._album_stack:
                self._set_empty("image.page.empty_album_title", "image.page.empty_album")
            else:
                query = self._root_query.strip()
                if query:
                    self._set_empty(
                        "image.page.empty_search_title",
                        "image.page.empty_search",
                        query=query,
                    )
                else:
                    self._set_empty("image.page.empty_title", "image.page.empty")

    def _set_empty(self, title_key: str, description_key: str, **kwargs) -> None:
        self.empty_title.setText(self.tr(title_key))
        self.empty_description.setText(self.tr(description_key, **kwargs))
        self.empty_state.setVisible(True)

    # ------------------------------------------------------------------ state
    def _selection_keys(self) -> tuple[str, ...]:
        key = self.current_card_key()
        return (key,) if key is not None else ()

    def show_root(self, query: str = "") -> None:
        self._album_stack.clear()
        self._view = None
        generation = self.list_state.request(query, preserve_keys=self._selection_keys())
        self._render_root(query, generation)

    def show_collection(self, collection_id: int) -> None:
        view = self._service.open_collection(collection_id)
        self._album_stack = [view]
        self._view = view
        generation = self.list_state.request(preserve_keys=self._selection_keys())
        self._render_album(generation)

    def show_folder(self, folder_path: str | Path, title: str | None = None) -> None:
        view = self._service.open_folder(folder_path, title=title)
        self._album_stack = [view]
        self._view = view
        generation = self.list_state.request(preserve_keys=self._selection_keys())
        self._render_album(generation)

    def refresh(self, query: str = "") -> None:
        generation = self.list_state.request(query, preserve_keys=self._selection_keys())
        if self._album_stack:
            current = self._album_stack[-1]
            if current.ref.kind == "collection" and current.ref.collection_id is not None:
                try:
                    self._album_stack[-1] = self._service.open_collection(current.ref.collection_id)
                    self._view = self._album_stack[-1]
                    self._render_album(generation)
                    return
                except Exception:
                    logger.exception("Could not refresh image collection")
                    if generation is not None:
                        self.list_state.fail(generation, "Could not refresh image collection")
            elif current.ref.kind == "folder" and current.ref.path:
                try:
                    self._album_stack[-1] = self._service.open_folder(
                        current.ref.path, title=current.title
                    )
                    self._view = self._album_stack[-1]
                    self._render_album(generation)
                    return
                except Exception:
                    logger.exception("Could not refresh image folder")
                    if generation is not None:
                        self.list_state.fail(generation, "Could not refresh image folder")
        self._album_stack.clear()
        self._view = None
        fallback = self.list_state.request(query, preserve_keys=self._selection_keys())
        self._render_root(query, fallback)

    def go_back(self) -> None:
        if len(self._album_stack) > 1:
            self._album_stack.pop()
            self._view = self._album_stack[-1]
            generation = self.list_state.request(preserve_keys=self._selection_keys())
            self._render_album(generation)
        else:
            self.show_root()

    @property
    def current_album(self) -> AlbumView | None:
        return self._view

    @property
    def card_keys(self) -> tuple[str, ...]:
        """Public stable keys of the cards currently shown in the grid."""
        return tuple(self._grid_row_keys)

    @property
    def card_titles(self) -> tuple[str, ...]:
        """Public titles of the items currently shown in the grid."""
        return tuple(item.title for item in self._grid_model.items())

    def activate_card(self, key: str) -> None:
        """Activate the card for ``key`` using public stable key routing."""
        self._activate_card(key)

    def _on_grid_current_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        del previous
        if not current.isValid() or not (0 <= current.row() < len(self._grid_row_keys)):
            self.detailItemChanged.emit(None)
            return
        self.detailItemChanged.emit(self._detail_item_for_key(self._grid_row_keys[current.row()]))

    def current_card_key(self) -> str | None:
        """Return the key of the selected card, or ``None`` when nothing is selected."""
        index = self.grid.currentIndex()
        row = index.row()
        if index.isValid() and 0 <= row < len(self._grid_row_keys):
            return self._grid_row_keys[row]
        return None

    def select_card(self, key: str) -> bool:
        """Select the card for ``key`` in the current grid and refresh its dossier.

        Used after a selection-preserving rebuild (rating, favourite, metadata
        refresh) so the right-hand detail panel follows the same card instead
        of closing. Returns ``False`` when the rebuilt grid has no such card.
        """
        row = self._grid_row_index.get(key)
        if row is None:
            return False
        index = self._grid_model.index(row, 0)
        selection = self.grid.selectionModel()
        already_current = self.grid.currentIndex() == index
        self.grid.setCurrentIndex(index)
        if not selection.isSelected(index):
            selection.select(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
        self.grid.scrollTo(index)
        if already_current:
            # A model reset can leave the same row current, in which case
            # setCurrentIndex() is a no-op and currentChanged never fires.
            self.detailItemChanged.emit(self._detail_item_for_key(key))
        return True

    def invalidate_library_lookup(self) -> None:
        """Rebuild the borrowed library rows on the next dossier lookup."""
        self._library_lookup_fresh = False

    @staticmethod
    def _path_key(path: str | Path) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def _refresh_library_lookup(self) -> None:
        self._library_lookup_fresh = True
        self._library_by_id = {}
        self._library_by_path = {}
        self._image_roots = []
        try:
            for item in self._context.library.list_items("images"):
                self._library_by_id[item.id] = item
                self._library_by_path[self._path_key(item.full_path)] = item
            roots = self._context.library.list_roots("images")
            self._image_roots = sorted(
                (str(root.path) for root in roots if root.path),
                key=len,
                reverse=True,
            )
        except Exception:
            logger.exception("Could not prepare image detail lookup")

    def _root_for_path(self, full_path: str) -> str:
        key = self._path_key(full_path)
        for root in self._image_roots:
            root_key = self._path_key(root)
            if key == root_key or key.startswith(root_key + os.sep):
                return root
        return ""

    def _detail_item_for_key(self, key: str) -> LibraryItem | None:
        if not self._library_lookup_fresh:
            self._refresh_library_lookup()
        try:
            row = self._grid_row_index[key]
        except KeyError:
            return None
        card = self._grid_model.item(row)
        if card is None:
            return None
        real: LibraryItem | None = None
        if not self._album_stack:
            entry = self._root_entries.get(key)
            if entry is None or entry.kind == "collection":
                return None
            if entry.item_id is not None:
                real = self._library_by_id.get(entry.item_id)
            if real is None:
                real = self._library_by_path.get(self._path_key(card.full_path))
        else:
            real = self._library_by_path.get(self._path_key(card.full_path))
        if real is not None:
            return replace(
                real,
                cover_path=card.cover_path or real.cover_path,
                availability=card.availability,
            )
        # Nested album files can exist only on disk. Keep a read-only summary
        # (negative id) so the shared detail panel still explains them.
        try:
            stat = Path(card.full_path).stat()
            size = stat.st_size if Path(card.full_path).is_file() else None
            modified = stat.st_mtime_ns
        except OSError:
            size = None
            modified = None
        return replace(
            card,
            root_id=-1,
            root_path=self._root_for_path(card.full_path),
            size_bytes=size,
            modified_ns=modified,
            indexed_at="",
        )

    # ------------------------------------------------------------------ rendering
    def _hidden_count(self) -> int:
        try:
            return int(self._context.library.hidden_counts_by_category().get("images", 0))
        except Exception:
            logger.exception("Could not read hidden image count")
            return 0

    def _render_root(self, query: str = "", generation: int | None = None) -> None:
        t = self.tr
        # Detail lookup is only needed once a card is selected.  Loading every
        # image row here doubled the DB work on each root/album render.
        self._library_lookup_fresh = False
        entries = self._service.root_entries()
        text = query.strip().casefold()
        if text:
            entries = [
                entry
                for entry in entries
                if text in entry.title.casefold() or text in entry.description.casefold()
            ]
        self._root_entries = {entry.entry_id: entry for entry in entries}
        items: list[LibraryItem] = []
        keys: list[str] = []
        for index, entry in enumerate(entries):
            if entry.kind == "collection":
                kind = "collection"
            elif entry.kind == "image_folder":
                kind = "folder"
            else:
                suffix = Path(entry.folder_path or entry.title).suffix.lower().lstrip(".")
                kind = suffix or "file"
            badge = _subtitle(entry.kind, entry.image_count, entry.folder_count, t)
            items.append(
                self._card_item(
                    index,
                    title=entry.title,
                    name=entry.description or entry.title,
                    kind=kind,
                    cover_path=entry.cover_path,
                    availability=entry.availability,
                    full_path=entry.folder_path or "",
                    relative_path=entry.description or entry.title,
                    badges=(badge,) if badge else (),
                )
            )
            keys.append(entry.entry_id)
        self._root_hidden_count = self._hidden_count()
        self._root_image_total = sum(
            entry.image_count for entry in entries if entry.kind in ("image", "image_folder")
        )
        self._root_query = query
        self._chrome_empty = not items
        self._set_grid_items(items, keys)
        self.grid.setVisible(bool(items))
        self.empty_state.setVisible(not items)
        if not items:
            if text:
                self._set_empty(
                    "image.page.empty_search_title",
                    "image.page.empty_search",
                    query=query.strip(),
                )
            else:
                self._set_empty("image.page.empty_title", "image.page.empty")
        if generation is not None:
            self.list_state.apply_result(generation, keys, total=len(items))
            restored = self.list_state.selected_keys
            if restored and restored[0] in self._grid_row_index:
                self.select_card(str(restored[0]))
        self._render_chrome()

    def _render_album(self, generation: int | None = None) -> None:
        t = self.tr
        self._library_lookup_fresh = False
        view = self._album_stack[-1]
        self._view = view
        items: list[LibraryItem] = []
        keys: list[str] = []
        index = 0
        for folder in view.folders:
            items.append(
                self._card_item(
                    index,
                    title=folder.name,
                    name=folder.name,
                    kind="folder",
                    cover_path=folder.cover_path,
                    availability=folder.availability,
                    full_path=folder.path,
                    relative_path=folder.name,
                    badges=(
                        t(
                            "image.page.folder_badge",
                            images=folder.image_count,
                            folders=folder.folder_count,
                        ),
                    ),
                )
            )
            keys.append(f"folder:{folder.path}")
            index += 1
        for image in view.images:
            items.append(
                self._card_item(
                    index,
                    title=Path(image.name).stem or image.name,
                    name=image.name,
                    kind=Path(image.name).suffix.lower().lstrip(".") or "file",
                    cover_path=image.path if image.availability == "available" else None,
                    availability=image.availability,
                    full_path=image.path,
                    relative_path=image.relative_path,
                    badges=(),
                )
            )
            keys.append(f"image:{image.path}")
            index += 1
        self._chrome_empty = not items
        self._set_grid_items(items, keys)
        self.grid.setVisible(bool(items))
        self.empty_state.setVisible(not items)
        if not items:
            self._set_empty("image.page.empty_album_title", "image.page.empty_album")
        if generation is not None:
            self.list_state.apply_result(generation, keys, total=len(items))
        self._render_chrome()
        restored = self.list_state.selected_keys
        if restored and restored[0] in self._grid_row_index:
            self.select_card(str(restored[0]))
        fade_in(self.grid)

    # ------------------------------------------------------------------ actions
    def _activate_card(self, key: str) -> None:
        if not self._album_stack:
            entry = self._root_entries.get(key)
            if entry is None:
                return
            if entry.kind == "image":
                self._open_single_entry(entry)
                return
            try:
                if entry.kind == "collection" and entry.collection_id is not None:
                    self.show_collection(entry.collection_id)
                elif entry.folder_path:
                    self.show_folder(entry.folder_path, title=entry.title)
            except Exception as exc:
                logger.exception("Could not open image album")
                ErrorPresenter(self.tr).present(
                    exc,
                    parent=self,
                    title=self.tr("image.page.error_title"),
                    retry=partial(self._activate_card, key),
                )
            return
        view = self._album_stack[-1]
        if key.startswith("folder:"):
            path = key[len("folder:") :]
            folder = next((item for item in view.folders if item.path == path), None)
            if folder is None:
                return
            try:
                child = self._service.open_folder(folder.path, title=folder.name)
                self._album_stack.append(child)
                self._render_album()
            except Exception as exc:
                logger.exception("Could not open image folder")
                ErrorPresenter(self.tr).present(
                    exc,
                    parent=self,
                    title=self.tr("image.page.error_title"),
                    retry=partial(self._activate_card, key),
                )
            return
        if key.startswith("image:"):
            path = key[len("image:") :]
            self._open_album_image(view, path)

    def _on_grid_selection_changed(self, selected=None, deselected=None) -> None:
        del selected, deselected
        self._update_compare_button()

    def _selected_compare_files(self) -> list[MediaFile]:
        selection = self.grid.selectionModel()
        if selection is None:
            return []
        rows = sorted({index.row() for index in selection.selectedIndexes()})
        files: list[MediaFile] = []
        if self._album_stack:
            view = self._album_stack[-1]
            by_key = {f"image:{image.path}": image for image in view.images}
            for row in rows:
                if not 0 <= row < len(self._grid_row_keys):
                    continue
                image = by_key.get(self._grid_row_keys[row])
                if image is None:
                    continue
                if image.availability != "available" or not Path(image.path).is_file():
                    continue
                files.append(MediaFile(path=Path(image.path), relative_path=image.relative_path))
            return files
        for row in rows:
            if not 0 <= row < len(self._grid_row_keys):
                continue
            entry = self._root_entries.get(self._grid_row_keys[row])
            if entry is None or entry.kind != "image" or not entry.folder_path:
                continue
            path = Path(entry.folder_path)
            if entry.availability != "available" or not path.is_file():
                continue
            files.append(MediaFile(path=path, relative_path=entry.description or path.name))
        return files

    def _selected_row_keys(self) -> tuple[str, ...]:
        selection = self.grid.selectionModel()
        if selection is None:
            return ()
        rows = sorted({index.row() for index in selection.selectedIndexes()})
        return tuple(
            self._grid_row_keys[row] for row in rows if 0 <= row < len(self._grid_row_keys)
        )

    def _render_chrome(self) -> None:
        album_mode = bool(self._album_stack)
        view = self._album_stack[-1] if album_mode else None
        selection = self._selected_row_keys()
        files = self._selected_compare_files()
        if album_mode:
            assert view is not None
            album_images = len(view.images) + sum(folder.image_count for folder in view.folders)
            state = ImageChromeState(
                album_mode=True,
                album_titles=tuple(item.title for item in self._album_stack),
                is_collection=view.ref.kind == "collection",
                album_images=album_images,
                album_folders=len(view.folders),
                root_hidden_count=self._root_hidden_count,
                root_image_total=self._root_image_total,
                compare_count=len(files),
                empty=self._chrome_empty,
                selection=selection,
            )
        else:
            state = ImageChromeState(
                album_mode=False,
                root_hidden_count=self._root_hidden_count,
                root_image_total=self._root_image_total,
                compare_count=len(files),
                empty=self._chrome_empty,
                selection=selection,
            )
        model = self._browser_view_model.build_model(
            state,
            self.tr,
            min_compare=MIN_COMPARE_IMAGES,
            max_compare=MAX_COMPARE_IMAGES,
        )
        self._chrome_model = model
        self._view_generation = self._browser_view_model.generation
        self._chrome_shell.render_model(model)

    def _handle_chrome_action(self, action_id: str) -> None:
        if action_id == "back":
            self.go_back()
        elif action_id == "compare":
            self._open_compare()
        elif action_id == "hidden":
            self._show_hidden()
        elif action_id == "add":
            self._add_pictures()

    def _update_compare_button(self) -> None:
        self._render_chrome()

    def _open_compare(self) -> None:
        files = self._selected_compare_files()
        if not MIN_COMPARE_IMAGES <= len(files) <= MAX_COMPARE_IMAGES:
            return
        dialog = ImageCompareDialog(self._context, files, self)
        exec_and_release(dialog)

    def _open_single_entry(self, entry: ImageRootEntry) -> None:
        if not entry.folder_path:
            return
        try:
            view = self._service.open_entry(entry)
        except Exception as exc:
            ErrorPresenter(self.tr).present(
                exc,
                parent=self,
                title=self.tr("image.page.error_title"),
                retry=lambda: self._open_single_entry(entry),
            )
            return
        self._show_viewer(view, entry.folder_path)

    def _open_album_image(self, view: AlbumView, path: str) -> None:
        target = next((image for image in view.images if image.path == path), None)
        if target is None:
            return
        if target.availability != "available" or not Path(target.path).is_file():
            QMessageBox.information(
                self,
                self.tr("image.page.unavailable_title"),
                self.tr("image.page.unavailable", name=target.name),
            )
            return
        self._show_viewer(view, path)

    def _show_viewer(self, view: AlbumView, start_path: str) -> None:
        files = [
            MediaFile(path=Path(image.path), relative_path=image.relative_path)
            for image in view.images
            if image.availability == "available" and Path(image.path).is_file()
        ]
        start_index = 0
        for index, media in enumerate(files):
            if str(media.path) == start_path:
                start_index = index
                break
        if not files:
            QMessageBox.information(
                self,
                self.tr("image.page.unavailable_title"),
                self.tr("image.page.no_images"),
            )
            return
        dialog = ImageViewerDialog(
            self._context,
            None,
            files,
            self,
            title=view.title,
        )
        if start_index:
            dialog._go_to(start_index)
        exec_and_release(dialog)

    def _add_pictures(self) -> None:
        view = self._view
        if view is None or view.ref.kind != "collection" or view.ref.collection_id is None:
            return
        collection_id = view.ref.collection_id
        try:
            all_collections = self._context.collections.list_collections()
            memberships: dict[int, set[int]] = {}
            for record in all_collections:
                memberships[record.id] = {
                    member.item_id for member in self._context.collections.list_members(record.id)
                }
            all_collected = set().union(*memberships.values()) if memberships else set()
            current_ids = memberships.get(collection_id, set())
            image_items = [
                item
                for item in self._context.library.list_items("all")
                if item.category == "images"
                and (
                    item.kind == "folder"
                    or Path(item.name).suffix.lower().lstrip(".") in IMAGE_EXTENSIONS
                )
            ]
            candidates = {
                item.id for item in image_items if item.id not in (all_collected - current_ids)
            }
            excluded = sum(1 for item in image_items if item.id in (all_collected - current_ids))
            description = self.tr("collections.picker.image_description", count=excluded)
            picker = CollectionItemPickerDialog(
                self._context.library,
                existing_item_ids=current_ids,
                translator=self._context.translator,
                parent=self,
                allowed_item_ids=candidates,
                description_override=description,
            )
            accepted = exec_and_release(picker) == QDialog.DialogCode.Accepted
            selected = picker.selected_item_ids() if accepted else []
            if not selected:
                return
            added = self._context.collections.add_items(collection_id, selected)
            self.message.emit(self.tr("image.page.added", count=added))
            self.changed.emit()
            self.refresh()
        except Exception as exc:
            logger.exception("Could not add pictures to collection")
            ErrorPresenter(self.tr).present(
                exc,
                parent=self,
                title=self.tr("image.page.error_title"),
                retry=self._add_pictures,
            )

    def _show_hidden(self) -> None:
        try:
            ids = self._context.library.hidden_library_item_ids()
            titles = [
                item.effective_title
                for item in self._context.library.list_items("images", include_mixed_hidden=True)
                if item.id in ids
            ]
        except Exception as exc:
            logger.exception("Could not list hidden images")
            titles = []
            ErrorPresenter(self.tr).present(
                exc,
                parent=self,
                title=self.tr("image.page.error_title"),
                retry=self._show_hidden,
            )
        body = "\n".join(f"• {title}" for title in titles) or self.tr("image.page.hidden_empty")
        QMessageBox.information(
            self,
            self.tr("image.page.hidden_title"),
            body,
        )


# Backwards-friendly name used by the root main window.
ImageLibraryPage = ImageBrowserWidget


class AlbumBrowserDialog(QDialog):
    """Standalone layered album viewer reused from mixed collections."""

    def __init__(
        self,
        context,
        parent: QWidget | None = None,
        *,
        folder_path: str | Path | None = None,
        collection_id: int | None = None,
        title: str | None = None,
        initial_image: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._t = context.translator.tr
        self.setObjectName("albumBrowserDialog")
        self.setWindowTitle(title or self._t("image.page.dialog_title"))
        self.setModal(True)
        self.resize(1080, 720)
        self.setMinimumSize(720, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        self.browser = ImageBrowserWidget(context, self)
        layout.addWidget(self.browser, 1)
        polish_endfield(self)
        if collection_id is not None:
            self.browser.show_collection(collection_id)
        elif folder_path is not None and initial_image is not None:
            self.browser.show_folder(folder_path, title=title)
            view = self.browser.current_album
            if view is not None:
                self.browser._show_viewer(view, initial_image)
        elif folder_path is not None:
            self.browser.show_folder(folder_path, title=title)
        else:
            self.browser.show_root()
        fit_dialog_to_screen(self)

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)
