"""Command registry wiring, card/detail command menus and command surfaces."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QWidget

from ..games import is_game_launch_candidate
from ..inbox import INBOX_CATEGORY
from ..library import FOLDER_CATEGORIES, LibraryItem
from ..media_files import (
    TRACKED_CATEGORIES,
    is_item_action_available,
    media_action,
)
from ..reader import READER_EXTENSIONS, discover_readable_files
from .command_registry import (
    SURFACE_CARD,
    SURFACE_DETAIL,
    SURFACE_FILTERS,
    SURFACE_HELP,
    SURFACE_NAV,
    SURFACE_PALETTE,
    SURFACE_TOOLS,
    CommandContext,
    CommandRegistry,
    CommandResolution,
    CommandSpec,
)
from .dialog_utils import exec_and_release
from .endfield_menu import EndfieldMenu
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import (
    BOOKMARKS,
    MIXED_VIEW,
    NAV_ENTRIES,
    NAV_LABEL_KEYS,
    TOOLS_GROUPS,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolCommandMeta:
    key: str
    title_key: str
    tooltip_key: str
    handler: str
    keyword_keys: tuple[str, ...]


TOOL_COMMANDS: tuple[ToolCommandMeta, ...] = (
    ToolCommandMeta(
        "manage",
        "library.roots.button",
        "settings.roots.title",
        "_open_roots_dialog",
        ("command.keyword.open", "command.keyword.folder"),
    ),
    ToolCommandMeta(
        "maintenance",
        "maintenance.button",
        "maintenance.button_tooltip",
        "_open_maintenance_dialog",
        ("command.keyword.tools",),
    ),
    ToolCommandMeta(
        "import_preview",
        "import_preview.button",
        "import_preview.button_tooltip",
        "_open_import_preview_dialog",
        ("command.keyword.open",),
    ),
    ToolCommandMeta(
        "tag_manager",
        "tag.manage.button",
        "tag.manage.button",
        "_open_tag_manager",
        ("command.keyword.tag",),
    ),
    ToolCommandMeta(
        "metadata_health",
        "health.button",
        "health.button_tooltip",
        "_open_metadata_health_dialog",
        ("command.keyword.tools",),
    ),
    ToolCommandMeta(
        "reader",
        "reader.button",
        "reader.button_tooltip",
        "_open_reader_dialog",
        ("command.keyword.reader",),
    ),
    ToolCommandMeta(
        "fulltext_search",
        "fulltext.tool",
        "fulltext.tool_tooltip",
        "_open_fulltext_search",
        ("command.keyword.search",),
    ),
    ToolCommandMeta(
        "duplicates",
        "tools.duplicates",
        "tools.duplicates_tooltip",
        "_open_duplicates",
        ("command.keyword.tools",),
    ),
    ToolCommandMeta(
        "similar_images",
        "tools.similar_images",
        "tools.similar_images_tooltip",
        "_open_similar_images",
        ("command.keyword.tools",),
    ),
    ToolCommandMeta(
        "duplicate_pages",
        "tools.duplicate_pages",
        "tools.duplicate_pages_tooltip",
        "_open_duplicate_pages",
        ("command.keyword.tools",),
    ),
)

TOOL_META_BY_KEY: dict[str, ToolCommandMeta] = {meta.key: meta for meta in TOOL_COMMANDS}


class CommandMixin(MainWindowMixinBase):
    """Build the shared command registry and expose popup command surfaces."""

    # ------------------------------------------------------------------ registration
    def _install_commands(self) -> None:
        """Register every shared command before the chrome builds menus."""
        registry = CommandRegistry(self._translator.tr)
        self._commands = registry

        for index, category in enumerate(NAV_ENTRIES, start=1):
            title_key = NAV_LABEL_KEYS.get(category, f"nav.{category}")

            def navigate(_ctx: CommandContext, value: str = category) -> None:
                self._on_category_clicked(value)

            registry.register(
                CommandSpec(
                    id=f"nav.{category}",
                    title_key=title_key,
                    group="navigation",
                    action=navigate,
                    shortcut=f"Ctrl+{index}",
                    keyword_keys=("command.keyword.navigation",),
                    surfaces=frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP}),
                )
            )

        registry.register(
            CommandSpec(
                id="nav.unavailable",
                title_key="nav.unavailable",
                group="navigation",
                action=lambda _ctx: self._open_unavailable_view(),
                keyword_keys=("command.keyword.navigation",),
                surfaces=frozenset({SURFACE_PALETTE}),
            )
        )
        registry.register(
            CommandSpec(
                id="nav.focus_search",
                title_key="command.search.focus",
                group="navigation",
                action=lambda _ctx: self._focus_search(),
                shortcut="Ctrl+F",
                keyword_keys=("command.keyword.search",),
                surfaces=frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP}),
            )
        )
        registry.register(
            CommandSpec(
                id="nav.settings",
                title_key="settings.open_button",
                group="navigation",
                action=lambda _ctx: self._open_settings(),
                shortcut="Ctrl+,",
                keyword_keys=("command.keyword.settings",),
                surfaces=frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP}),
            )
        )
        registry.register(
            CommandSpec(
                id="nav.command_palette",
                title_key="command.palette.title",
                group="navigation",
                action=lambda _ctx: self._open_command_palette(),
                shortcut="Ctrl+K",
                keyword_keys=("command.keyword.palette",),
                surfaces=frozenset({SURFACE_NAV, SURFACE_HELP}),
            )
        )
        registry.register(
            CommandSpec(
                id="nav.shortcut_help",
                title_key="command.help.title",
                group="navigation",
                action=lambda _ctx: self._open_shortcut_help(),
                shortcut="F1",
                keyword_keys=("command.keyword.help",),
                surfaces=frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP}),
            )
        )
        registry.register(
            CommandSpec(
                id="library.scan",
                title_key="library.scan.button",
                group="library",
                action=lambda _ctx: self._start_scan(),
                shortcut="F5",
                keyword_keys=("command.keyword.scan",),
                surfaces=frozenset({SURFACE_NAV, SURFACE_PALETTE, SURFACE_HELP}),
                enabled=lambda _ctx: not self._scanning,
                disabled_reason_key="command.disabled.scanning",
            )
        )

        for meta in TOOL_COMMANDS:
            handler = getattr(self, meta.handler)

            def run_tool(_ctx: CommandContext, callback=handler) -> None:
                callback()

            registry.register(
                CommandSpec(
                    id=f"tools.{meta.key}",
                    title_key=meta.title_key,
                    group="tools",
                    action=run_tool,
                    keyword_keys=meta.keyword_keys,
                    surfaces=frozenset({SURFACE_TOOLS, SURFACE_PALETTE}),
                    enabled=lambda _ctx: not self._scanning,
                    disabled_reason_key="command.disabled.scanning",
                )
            )

        registry.register(
            CommandSpec(
                id="filters.save_current",
                title_key="filter.saved.save_current",
                group="filters",
                action=lambda _ctx: self._save_current_filter(),
                keyword_keys=("command.keyword.filter",),
                surfaces=frozenset({SURFACE_FILTERS, SURFACE_PALETTE}),
                enabled=lambda _ctx: self._is_filter_view(),
                disabled_reason_key="command.disabled.filter_save_view",
            )
        )

        registry.extend(self._item_command_specs())
        registry.extend(self._reading_help_command_specs())

    def _item_command_specs(self) -> list[CommandSpec]:
        item_surfaces = frozenset({SURFACE_CARD, SURFACE_DETAIL, SURFACE_PALETTE})
        return [
            CommandSpec(
                id="item.primary",
                title_key="command.open",
                group="library",
                action=self._command_primary,
                keyword_keys=(
                    "command.keyword.open",
                    "command.keyword.play",
                    "command.keyword.read",
                ),
                surfaces=item_surfaces,
                enabled=self._command_primary_enabled,
                disabled_reason=self._command_primary_reason,
                title=self._command_primary_title,
            ),
            CommandSpec(
                id="item.open_folder",
                title_key="library.detail.open_folder",
                group="library",
                action=self._command_open_folder,
                keyword_keys=("command.keyword.folder",),
                surfaces=item_surfaces,
                enabled=self._command_open_folder_enabled,
                disabled_reason=self._command_open_folder_reason,
            ),
            CommandSpec(
                id="item.copy_path",
                title_key="library.detail.copy_path",
                group="library",
                action=self._command_copy_path,
                keyword_keys=("command.keyword.path",),
                surfaces=item_surfaces,
                enabled=self._command_copy_path_enabled,
                disabled_reason=lambda _ctx: self._t("command.disabled.no_path"),
            ),
            CommandSpec(
                id="item.favorite",
                title_key="command.favorite",
                group="library",
                action=self._command_toggle_favorite,
                keyword_keys=("command.keyword.favorite",),
                surfaces=item_surfaces,
                enabled=self._command_favorite_enabled,
                disabled_reason=self._command_favorite_reason,
                checked=self._command_is_favorite,
                title=self._command_favorite_title,
            ),
            CommandSpec(
                id="item.add_collection",
                title_key="command.add_to_collection",
                group="organize",
                action=self._command_add_collection,
                keyword_keys=("command.keyword.collection",),
                surfaces=item_surfaces,
                enabled=self._command_add_collection_enabled,
                disabled_reason=lambda _ctx: self._t("command.disabled.not_library_item"),
            ),
            CommandSpec(
                id="item.tags",
                title_key="tag.assign.button",
                group="organize",
                action=self._command_edit_tags,
                keyword_keys=("command.keyword.tag",),
                surfaces=item_surfaces,
                enabled=self._command_edit_tags_enabled,
                disabled_reason=lambda _ctx: self._t("command.disabled.not_library_item"),
            ),
            CommandSpec(
                id="item.completion",
                title_key="command.completion",
                group="reading",
                action=self._command_toggle_completion,
                keyword_keys=("command.keyword.complete",),
                surfaces=item_surfaces,
                enabled=self._command_completion_enabled,
                disabled_reason=lambda _ctx: self._t("command.disabled.not_tracked"),
                checked=self._command_is_completed,
                title=self._command_completion_title,
            ),
        ]

    def _reading_help_command_specs(self) -> list[CommandSpec]:
        """Informational shortcuts that only appear in F1 shortcut help."""
        help_only = frozenset({SURFACE_HELP})
        readings = (
            ("reader.prev", "command.reader.prev", "Left / PgUp / PageUp"),
            ("reader.next", "command.reader.next", "Right / PgDown / Space"),
            ("reader.zoom", "command.reader.zoom", "Ctrl+= / Ctrl+- / Ctrl+0"),
            ("playback.toggle", "command.playback.toggle", "Space"),
            ("playback.seek", "command.playback.seek", "Left / Right"),
            ("playback.volume", "command.playback.volume", "Up / Down"),
            ("playback.mute", "command.playback.mute", "M"),
            ("playback.stop", "command.playback.stop", "S"),
            ("playback.fullscreen", "command.playback.fullscreen", "F / F11"),
            ("playback.subtitle", "command.playback.subtitle", "[ / ]"),
            ("playback.screenshot", "command.playback.screenshot", "C"),
            ("playback.close", "command.playback.close", "Esc"),
        )
        return [
            CommandSpec(
                id=f"help.{key}",
                title_key=title_key,
                group="reading",
                shortcut=shortcut,
                surfaces=help_only,
            )
            for key, title_key, shortcut in readings
        ]

    # ------------------------------------------------------------------ execution & menus
    def _open_collections_workspace_tab(
        self,
        tab: str,
        *,
        initial_collection_id: int | None = None,
        collection_id: int | None = None,
    ) -> None:
        """Jump to one collections tab, optionally selecting one collection."""
        if self._current_category != MIXED_VIEW:
            self._on_category_clicked(MIXED_VIEW)
        workspace = self._collections_workspace
        if tab == "mixed":
            workspace.open_mixed(collection_id)
        else:
            workspace.open_virtual(initial_collection_id)

    def _update_workspace_chrome(self) -> None:
        """Keep the results caption in sync with the active collections tab."""
        if self._current_category != MIXED_VIEW or not hasattr(self, "_results_label"):
            return
        workspace = self._collections_workspace_instance
        if workspace is None:
            return
        if workspace.current_tab == "virtual":
            text = self._t("collections.results.total", count=workspace.result_count)
        else:
            text = self._t("library.results.total", count=workspace.result_count)
        self._results_label.setText(text)

    def _execute_command(self, spec: CommandSpec, context: CommandContext | None = None) -> bool:
        ctx = context or CommandContext()
        resolved = self._commands.resolve(spec, ctx)
        if not resolved.enabled or spec.action is None:
            return False
        spec.action(ctx)
        return True

    def _run_palette_command(self, resolution: CommandResolution, context: CommandContext) -> None:
        if resolution.enabled:
            self._execute_command(resolution.spec, context)

    def _build_item_command_menu(self, surface: str, item: LibraryItem | None) -> EndfieldMenu:
        menu = EndfieldMenu(self)
        context = CommandContext(item=item, source=surface)
        for group, specs in self._commands.grouped(surface, include_destructive=False):
            if not specs:
                continue
            menu.add_header(self._commands.group_label(group))
            for spec in specs:
                menu.add_command(self._commands, spec, context=context)
        return menu

    def _build_tools_menu_from_registry(self, parent: QWidget):
        menu = EndfieldMenu(parent)
        menu.setObjectName("toolsMenu")
        specs_by_key = {
            spec.id.split(".", 1)[1]: spec
            for spec in self._commands.specs(SURFACE_TOOLS)
            if spec.id.startswith("tools.")
        }
        actions_by_key = {}
        self._tools_section_actions = {}
        ordered = []
        for group_key, action_keys in TOOLS_GROUPS:
            header = menu.add_header("")
            self._tools_section_actions[group_key] = header
            for key in action_keys:
                action = menu.add_command(self._commands, specs_by_key[key])
                actions_by_key[key] = action
                ordered.append(action)
        self._tool_actions_by_key = actions_by_key
        self._tool_actions = tuple(ordered)
        self._manage_action = actions_by_key["manage"]
        self._maintenance_action = actions_by_key["maintenance"]
        self._import_preview_action = actions_by_key["import_preview"]
        self._tag_manager_action = actions_by_key["tag_manager"]
        self._metadata_health_action = actions_by_key["metadata_health"]
        self._reader_action = actions_by_key["reader"]
        self._fulltext_search_action = actions_by_key["fulltext_search"]
        self._duplicates_action = actions_by_key["duplicates"]
        self._similar_images_action = actions_by_key["similar_images"]
        self._duplicate_pages_action = actions_by_key["duplicate_pages"]
        return menu

    def _retranslate_tool_actions(self, t) -> None:
        if not hasattr(self, "_tool_actions_by_key"):
            return
        for key, action in self._tool_actions_by_key.items():
            meta = TOOL_META_BY_KEY[key]
            action.setText(t(meta.title_key))
            self._apply_tool_action_tooltip(key, action, t)

    def _apply_tool_action_tooltip(self, key: str, action, t=None) -> None:
        t = t or self._t
        if self._scanning:
            action.setToolTip(t("command.disabled.scanning"))
        else:
            action.setToolTip(t(TOOL_META_BY_KEY[key].tooltip_key))

    def _refresh_tool_action_states(self) -> None:
        if not hasattr(self, "_tool_actions_by_key"):
            return
        scanning = bool(self._scanning)
        t = self._t
        for key, action in self._tool_actions_by_key.items():
            action.setEnabled(not scanning)
            self._apply_tool_action_tooltip(key, action, t)

    # ------------------------------------------------------------------ card context / detail more
    def _show_card_context_menu(self, view, position) -> None:
        index = view.indexAt(position)
        if not index.isValid():
            return
        item = self._model.item(index.row())
        if item is None:
            return
        if not view.selectionModel().isSelected(index):
            view.selectionModel().setCurrentIndex(
                index, QItemSelectionModel.SelectionFlag.ClearAndSelect
            )
        self._current_item = item
        menu = self._build_item_command_menu(SURFACE_CARD, item)
        viewport = getattr(view, "viewport", None)
        global_pos = (
            viewport().mapToGlobal(position) if viewport is not None else view.mapToGlobal(position)
        )
        menu.exec(global_pos)

    def _show_detail_more_menu(self) -> None:
        item = self._current_item
        if item is None:
            return
        menu = self._build_item_command_menu(SURFACE_DETAIL, item)
        button = self._more_button
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _show_detail_path_menu(self, position) -> None:
        item = self._current_item
        if item is None:
            return
        menu = EndfieldMenu(self)
        context = CommandContext(item=item, source=SURFACE_DETAIL)
        for command_id in ("item.open_folder", "item.copy_path"):
            spec = self._commands.get(command_id)
            if spec is not None:
                menu.add_command(self._commands, spec, context=context)
        label = self.sender()
        if isinstance(label, QWidget):
            menu.exec(label.mapToGlobal(position))

    # ------------------------------------------------------------------ command surfaces
    def _open_command_palette(self) -> None:
        from .command_palette import CommandPaletteDialog

        context = CommandContext(item=self._current_item, source=SURFACE_PALETTE)
        dialog = CommandPaletteDialog(
            self._commands,
            self._t,
            context=context,
            on_execute=self._run_palette_command,
            parent=self,
        )
        self._last_command_palette = dialog
        exec_and_release(dialog)

    def _open_shortcut_help(self) -> None:
        from .shortcut_help_dialog import ShortcutHelpDialog

        dialog = ShortcutHelpDialog(self._commands, self._t, self, parent=self)
        self._last_shortcut_help = dialog
        exec_and_release(dialog)

    # ------------------------------------------------------------------ item command handlers
    @staticmethod
    def _command_item(ctx: CommandContext) -> LibraryItem | None:
        item = ctx.item
        return item if isinstance(item, LibraryItem) else None

    def _command_primary_title(self, ctx: CommandContext) -> str:
        item = self._command_item(ctx)
        t = self._t
        if item is None:
            return t("command.open")
        if item.category == BOOKMARKS:
            return t("bookmark.open")
        if item.category == INBOX_CATEGORY:
            return t("inbox.move.button")
        if item.category == "games" and is_game_launch_candidate(item):
            if item.id in self._active_games:
                return t("game.launch.running")
            return t("game.launch.button")
        action = media_action(item.category)
        if action is not None:
            if is_item_action_available(item):
                return t("action.view" if action == "view" else "action.play")
            if self._item_has_readable(item):
                return t("reader.open_button")
            return t("action.view" if action == "view" else "action.play")
        if self._item_has_readable(item) or item.kind in READER_EXTENSIONS:
            return t("reader.open_button")
        return t("command.open")

    def _item_has_readable(self, item: LibraryItem) -> bool:
        if item.availability != "available":
            return False
        try:
            return bool(discover_readable_files(item, limit=1))
        except Exception:
            logger.exception("Could not inspect readable files for %s", item.full_path)
            return False

    def _command_primary_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        if item is None:
            return False
        if item.category == BOOKMARKS:
            return bool(item.full_path)
        if item.category == INBOX_CATEGORY:
            return True
        if item.category == "games" and is_game_launch_candidate(item):
            if item.id in self._active_games:
                return False
            return item.availability == "available"
        if item.availability != "available":
            return False
        if media_action(item.category) is not None and is_item_action_available(item):
            return True
        if self._item_has_readable(item):
            return True
        return False

    def _command_primary_reason(self, ctx: CommandContext) -> str:
        item = self._command_item(ctx)
        t = self._t
        if item is None:
            return t("command.disabled.no_item")
        if item.category == BOOKMARKS and not item.full_path:
            return t("command.disabled.bookmark_url")
        if item.category == "games" and item.id in self._active_games:
            return t("command.disabled.game_running")
        if item.availability != "available":
            return t("command.disabled.offline")
        return t("command.disabled.no_primary")

    def _command_primary(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None:
            self._open_item_action(item)

    def _command_folder_target(self, item: LibraryItem | None) -> Path | None:
        if item is None or item.category == BOOKMARKS or not item.full_path:
            return None
        path = Path(item.full_path)
        return path if path.is_dir() else path.parent

    def _command_open_folder_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        target = self._command_folder_target(item)
        return target is not None and target.exists()

    def _command_open_folder_reason(self, ctx: CommandContext) -> str:
        item = self._command_item(ctx)
        if item is None:
            return self._t("command.disabled.no_item")
        if item.category == BOOKMARKS:
            return self._t("command.disabled.not_library_item")
        return self._t("command.disabled.missing_folder")

    def _command_open_folder(self, ctx: CommandContext) -> None:
        target = self._command_folder_target(self._command_item(ctx))
        if target is not None and target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _command_copy_path_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        return item is not None and bool(item.full_path)

    def _command_copy_path(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None and item.full_path:
            QGuiApplication.clipboard().setText(item.full_path)

    def _command_favorite_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        if item is None or item.category == INBOX_CATEGORY:
            return False
        if item.category == BOOKMARKS:
            return item.id in self._bookmark_map
        return item.id >= 0 and item.category in FOLDER_CATEGORIES

    def _command_favorite_reason(self, ctx: CommandContext) -> str:
        item = self._command_item(ctx)
        if item is None:
            return self._t("command.disabled.no_item")
        if item.category == INBOX_CATEGORY:
            return self._t("command.disabled.inbox_favorite")
        return self._t("command.disabled.not_library_item")

    def _command_favorite_title(self, ctx: CommandContext) -> str:
        if self._command_is_favorite(ctx):
            return self._t("favorite.tooltip.remove")
        return self._t("favorite.tooltip.add")

    def _command_completion_title(self, ctx: CommandContext) -> str:
        if self._command_is_completed(ctx):
            return self._t("library.completion.unmark")
        return self._t("library.completion.mark")

    def _command_is_favorite(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        if item is None:
            return False
        if item.category == BOOKMARKS:
            bookmark = self._bookmark_map.get(item.id)
            return bookmark.favorite if bookmark is not None else bool(item.is_favorite)
        return bool(item.is_favorite)

    def _command_toggle_favorite(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None:
            self._toggle_favorite_for_item(item)

    def _command_add_collection_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        return bool(item is not None and item.id >= 0 and item.category in FOLDER_CATEGORIES)

    def _command_add_collection(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None:
            self._open_add_to_collection_for_items([item])

    def _command_edit_tags_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        return bool(item is not None and item.id >= 0 and item.category in FOLDER_CATEGORIES)

    def _command_edit_tags(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None:
            self._open_tags_for_item(item)

    def _command_completion_enabled(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        return bool(item is not None and item.id >= 0 and item.category in TRACKED_CATEGORIES)

    def _command_is_completed(self, ctx: CommandContext) -> bool:
        item = self._command_item(ctx)
        if item is None or item.id < 0 or item.category not in TRACKED_CATEGORIES:
            return False
        try:
            return self._context.playback_completion.is_completed(item.id)
        except Exception:
            logger.exception("Could not read completion state for item %s", item.id)
            return False

    def _command_toggle_completion(self, ctx: CommandContext) -> None:
        item = self._command_item(ctx)
        if item is not None:
            self._toggle_completion_for_item(item)
