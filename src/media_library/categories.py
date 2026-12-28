"""Single immutable registry for folder-category capabilities.

The five folder categories (``games`` / ``anime`` / ``videos`` / ``images`` /
``voice``) are content capabilities. Navigation-only surfaces such as ``all``,
``bookmarks``, ``mixed``, ``inbox`` and ``unavailable`` live in the UI layer
and are deliberately not registered here.

Adding a folder category or media format:

1. Add or extend one :class:`CategorySpec` in :data:`PRODUCTION_CATEGORY_SPECS`.
   Category ids are lowercase identifiers; ``label_key`` and ``cover_key``
   default to ``nav.<id>`` / ``library.cover.<id>``.
2. Add those two keys to ``zh_CN.json``, ``en.json`` and ``ja.json``. Tests
   verify every registered category key exists in all three locale files.
3. Add category-specific pages or metadata-health rules only where the generic
   capability cannot cover the behaviour. Do not copy category tuples or
   extension sets into other modules: derive them from this registry.

Existing database rows keep storing category id strings, so adding a category
does not change the schema. Tests can register a fake category in-process with
``DEFAULT_CATEGORY_REGISTRY.with_spec(...)`` (or pass a custom ``registry``);
the production registry and legacy constants are never mutated.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

VIDEO_EXTENSIONS = frozenset(
    {
        "mp4",
        "mkv",
        "webm",
        "avi",
        "mov",
        "m4v",
        "ts",
        "m2ts",
        "wmv",
        "flv",
        "mpg",
        "mpeg",
        "ogv",
        "3gp",
        "rmvb",
    }
)
AUDIO_EXTENSIONS = frozenset(
    {"mp3", "flac", "wav", "m4a", "aac", "ogg", "opus", "wma", "ape", "mka", "aiff", "aif"}
)
IMAGE_EXTENSIONS = frozenset(
    {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "avif", "heic", "heif"}
)

ACTION_PLAY = "play"
ACTION_VIEW = "view"
ACTION_LAUNCH_GAME = "launch_game"
ACTION_INDEX = "index"
CATEGORY_ACTIONS = frozenset({ACTION_PLAY, ACTION_VIEW, ACTION_LAUNCH_GAME, ACTION_INDEX})
CATEGORY_ACTIONS_WITH_MEDIA = frozenset({ACTION_PLAY, ACTION_VIEW})
CATEGORY_ACTIONS_WITH_MEMBERS = frozenset({ACTION_PLAY, ACTION_VIEW, ACTION_LAUNCH_GAME})
CATEGORY_NAV_GROUPS = ("browse", "organize")

_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
_EXTENSION_PATTERN = re.compile(r"[a-z0-9][a-z0-9_+-]*")


@dataclass(frozen=True, slots=True)
class CategorySpec:
    """Immutable capability description for one folder category.

    ``action`` distinguishes playback, image viewing, game launching and
    index-only categories. ``extensions`` are lower-case bare extensions;
    ``media_action`` is the legacy play/view action (or ``None`` for launch /
    index-only categories). ``classifies_extension`` controls the legacy
    extension -> category mapping; ``anime`` is a video alias and therefore
    leaves the shared video extensions owned by ``videos``.
    """

    id: str
    order: int
    folder_name: str
    extensions: frozenset[str] = frozenset()
    action: str = ACTION_INDEX
    tracked: bool = False
    label_key: str = ""
    cover_key: str = ""
    nav_group: str = "browse"
    supports_roots: bool = True
    movable: bool = True
    classifies_extension: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or _ID_PATTERN.fullmatch(self.id) is None:
            raise ValueError(f"Category id must be a lowercase identifier: {self.id!r}")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError(f"Category order must be a non-negative integer: {self.order!r}")
        if not isinstance(self.folder_name, str) or not self.folder_name.strip():
            raise ValueError("Category folder_name must be a non-empty string.")
        folder_name = self.folder_name.strip()
        if (
            folder_name in {".", ".."}
            or any(char in folder_name for char in '/\\:<>"|?*')
            or any(ord(char) < 32 for char in folder_name)
        ):
            raise ValueError(f"Category folder_name must be a safe path segment: {folder_name!r}")
        object.__setattr__(self, "folder_name", folder_name)

        if isinstance(self.extensions, str):
            raise ValueError("Category extensions must be an iterable of extension strings.")
        try:
            extensions = tuple(self.extensions)
        except TypeError as exc:
            raise ValueError(
                "Category extensions must be an iterable of extension strings."
            ) from exc
        normalized: set[str] = set()
        for extension in extensions:
            if not isinstance(extension, str):
                raise ValueError(f"Category extension must be text: {extension!r}")
            cleaned = extension.strip().lower().lstrip(".")
            if not cleaned or _EXTENSION_PATTERN.fullmatch(cleaned) is None:
                raise ValueError(f"Invalid category extension: {extension!r}")
            normalized.add(cleaned)
        object.__setattr__(self, "extensions", frozenset(normalized))

        if self.action not in CATEGORY_ACTIONS:
            raise ValueError(f"Unknown category action: {self.action!r}")
        if not isinstance(self.tracked, bool):
            raise ValueError("Category tracked flag must be a boolean.")
        if not isinstance(self.nav_group, str) or self.nav_group not in CATEGORY_NAV_GROUPS:
            raise ValueError(f"Unknown category nav_group: {self.nav_group!r}")
        if not isinstance(self.supports_roots, bool) or not isinstance(self.movable, bool):
            raise ValueError("Category root/movable flags must be booleans.")
        if not isinstance(self.classifies_extension, bool):
            raise ValueError("Category classifies_extension flag must be a boolean.")
        if not isinstance(self.label_key, str) or not isinstance(self.cover_key, str):
            raise ValueError("Category label_key and cover_key must be strings.")
        label_key = self.label_key.strip() or f"nav.{self.id}"
        cover_key = self.cover_key.strip() or f"library.cover.{self.id}"
        object.__setattr__(self, "label_key", label_key)
        object.__setattr__(self, "cover_key", cover_key)

    @property
    def media_action(self) -> Literal["play", "view"] | None:
        if self.action == ACTION_PLAY:
            return "play"
        if self.action == ACTION_VIEW:
            return "view"
        return None

    @property
    def playback(self) -> bool:
        return self.action == ACTION_PLAY

    @property
    def viewable(self) -> bool:
        return self.action == ACTION_VIEW

    @property
    def launches_game(self) -> bool:
        return self.action == ACTION_LAUNCH_GAME

    @property
    def index_only(self) -> bool:
        return self.action == ACTION_INDEX


class UnknownCategoryError(ValueError):
    """A folder-category id was not present in the selected registry."""

    def __init__(self, category: object) -> None:
        self.category = category
        super().__init__(f"Unknown category: {category}")


class CategoryRegistry:
    """Immutable collection of :class:`CategorySpec` objects ordered by ``order``."""

    __slots__ = (
        "_action_categories",
        "_by_id",
        "_classified_member_extensions",
        "_media_extension_categories",
        "_member_category_extensions",
        "_playback_categories",
        "_specs",
        "_tracked_categories",
        "_viewable_categories",
    )

    def __init__(self, specs: Iterable[CategorySpec]) -> None:
        raw_specs = tuple(specs)
        if any(not isinstance(spec, CategorySpec) for spec in raw_specs):
            raise TypeError("CategoryRegistry accepts only CategorySpec objects.")
        ordered = tuple(sorted(raw_specs, key=lambda spec: spec.order))
        seen_ids: set[str] = set()
        seen_orders: set[int] = set()
        classified_members: dict[str, str] = {}
        for spec in ordered:
            if spec.id in seen_ids:
                raise ValueError(f"Category already registered: {spec.id}")
            if spec.order in seen_orders:
                raise ValueError(f"Category order is already registered: {spec.order}")
            seen_ids.add(spec.id)
            seen_orders.add(spec.order)
            if spec.action not in CATEGORY_ACTIONS_WITH_MEMBERS or not spec.classifies_extension:
                continue
            for extension in sorted(spec.extensions):
                owner = classified_members.get(extension)
                if owner is not None and owner != spec.id:
                    raise ValueError(
                        f"Extension {extension!r} is already claimed by category {owner!r}."
                    )
                classified_members[extension] = spec.id

        media_extension_categories = {
            extension: spec.id
            for spec in ordered
            if spec.media_action is not None and spec.classifies_extension
            for extension in sorted(spec.extensions)
        }
        member_category_extensions = {
            spec.id: spec.extensions
            for spec in ordered
            if spec.action in CATEGORY_ACTIONS_WITH_MEMBERS and spec.extensions
        }
        self._specs = ordered
        self._by_id = MappingProxyType({spec.id: spec for spec in ordered})
        self._classified_member_extensions = MappingProxyType(classified_members)
        self._media_extension_categories = MappingProxyType(media_extension_categories)
        self._member_category_extensions = MappingProxyType(member_category_extensions)
        self._playback_categories = frozenset(spec.id for spec in ordered if spec.playback)
        self._viewable_categories = frozenset(spec.id for spec in ordered if spec.viewable)
        self._action_categories = self._playback_categories | self._viewable_categories
        self._tracked_categories = frozenset(spec.id for spec in ordered if spec.tracked)

    def __iter__(self) -> Iterator[CategorySpec]:
        return iter(self._specs)

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, category: object) -> bool:
        return self.find(category) is not None

    def all(self) -> tuple[CategorySpec, ...]:
        return self._specs

    def find(self, category: object) -> CategorySpec | None:
        if not isinstance(category, str):
            return None
        return self._by_id.get(category)

    def spec(self, category: str) -> CategorySpec:
        spec = self.find(category)
        if spec is None:
            raise UnknownCategoryError(category)
        return spec

    def with_spec(self, spec: CategorySpec) -> CategoryRegistry:
        """Return a new registry containing one extra spec; never mutates self."""
        if not isinstance(spec, CategorySpec):
            raise TypeError("CategoryRegistry.with_spec accepts only CategorySpec.")
        return CategoryRegistry((*self._specs, spec))

    def with_specs(self, specs: Iterable[CategorySpec]) -> CategoryRegistry:
        """Return a new registry with extra specs for isolated tests or tooling."""
        return CategoryRegistry((*self._specs, *tuple(specs)))

    def folder_categories(self) -> tuple[str, ...]:
        return tuple(spec.id for spec in self._specs)

    def category_order(self) -> dict[str, int]:
        return {spec.id: spec.order for spec in self._specs}

    def category_folder_names(self) -> dict[str, str]:
        return {spec.id: spec.folder_name for spec in self._specs}

    def label_keys(self) -> dict[str, str]:
        return {spec.id: spec.label_key for spec in self._specs}

    def cover_keys(self) -> dict[str, str]:
        return {spec.id: spec.cover_key for spec in self._specs}

    def category_label_key(self, category: str) -> str:
        spec = self.find(category)
        return spec.label_key if spec is not None else f"nav.{category}"

    def category_cover_key(self, category: str) -> str:
        spec = self.find(category)
        return spec.cover_key if spec is not None else f"library.cover.{category}"

    def nav_categories(self, nav_group: str) -> tuple[str, ...]:
        if nav_group not in CATEGORY_NAV_GROUPS:
            raise ValueError(f"Unknown category nav_group: {nav_group!r}")
        return tuple(spec.id for spec in self._specs if spec.nav_group == nav_group)

    def category_media_extensions(self) -> dict[str, frozenset[str]]:
        return {
            spec.id: spec.extensions
            for spec in self._specs
            if spec.media_action is not None and spec.extensions
        }

    def media_extension_categories(self) -> dict[str, str]:
        return {
            extension: category
            for extension, category in self._media_extension_categories.items()
            if self._by_id[category].media_action is not None
        }

    def member_category_extensions(self) -> dict[str, frozenset[str]]:
        return dict(self._member_category_extensions)

    def member_extension_categories(self) -> dict[str, str]:
        return dict(self._classified_member_extensions)

    def playback_categories(self) -> frozenset[str]:
        return self._playback_categories

    def viewable_categories(self) -> frozenset[str]:
        return self._viewable_categories

    def action_categories(self) -> frozenset[str]:
        return self._action_categories

    def tracked_categories(self) -> frozenset[str]:
        return self._tracked_categories

    def media_action(self, category: str) -> Literal["play", "view"] | None:
        spec = self.find(category)
        return spec.media_action if spec is not None else None

    def supports_media_filename(self, category: str, filename: str) -> bool:
        extensions = self.category_media_extensions().get(category)
        if extensions is None:
            return False
        return Path(filename).suffix.lower().lstrip(".") in extensions

    def order_sql_case(self, column: str = "library_items.category") -> str:
        """Return the SQL CASE expression used for category ordering."""
        clauses = " ".join(f"WHEN '{spec.id}' THEN {spec.order}" for spec in self._specs)
        return f"CASE {column} {clauses} ELSE 99 END"


PRODUCTION_CATEGORY_SPECS: tuple[CategorySpec, ...] = (
    CategorySpec(
        id="games",
        order=0,
        folder_name="游戏",
        extensions=frozenset({"exe"}),
        action=ACTION_LAUNCH_GAME,
    ),
    CategorySpec(
        id="anime",
        order=1,
        folder_name="番剧",
        extensions=VIDEO_EXTENSIONS,
        action=ACTION_PLAY,
        tracked=True,
        # Video extensions belong to "videos" in the legacy extension map;
        # "anime" is selected by folder/name heuristics rather than suffix.
        classifies_extension=False,
    ),
    CategorySpec(
        id="videos",
        order=2,
        folder_name="视频",
        extensions=VIDEO_EXTENSIONS,
        action=ACTION_PLAY,
        tracked=True,
    ),
    CategorySpec(
        id="images",
        order=3,
        folder_name="图片",
        extensions=IMAGE_EXTENSIONS,
        action=ACTION_VIEW,
    ),
    CategorySpec(
        id="voice",
        order=4,
        folder_name="音声",
        extensions=AUDIO_EXTENSIONS,
        action=ACTION_PLAY,
        tracked=True,
    ),
)

DEFAULT_CATEGORY_REGISTRY = CategoryRegistry(PRODUCTION_CATEGORY_SPECS)

# Legacy public constants are derived once from the production registry.
FOLDER_CATEGORIES: tuple[str, ...] = DEFAULT_CATEGORY_REGISTRY.folder_categories()
CATEGORY_ORDER: dict[str, int] = DEFAULT_CATEGORY_REGISTRY.category_order()
CATEGORY_FOLDER_NAMES: dict[str, str] = DEFAULT_CATEGORY_REGISTRY.category_folder_names()
CATEGORY_LABEL_KEYS: dict[str, str] = DEFAULT_CATEGORY_REGISTRY.label_keys()
CATEGORY_COVER_KEYS: dict[str, str] = DEFAULT_CATEGORY_REGISTRY.cover_keys()
CATEGORY_MEDIA_EXTENSIONS: dict[str, frozenset[str]] = (
    DEFAULT_CATEGORY_REGISTRY.category_media_extensions()
)
MEDIA_EXTENSION_CATEGORIES: dict[str, str] = DEFAULT_CATEGORY_REGISTRY.media_extension_categories()
MEMBER_CATEGORY_EXTENSIONS: dict[str, frozenset[str]] = (
    DEFAULT_CATEGORY_REGISTRY.member_category_extensions()
)
MEMBER_EXTENSION_CATEGORIES: dict[str, str] = (
    DEFAULT_CATEGORY_REGISTRY.member_extension_categories()
)
PLAYBACK_CATEGORIES: frozenset[str] = DEFAULT_CATEGORY_REGISTRY.playback_categories()
VIEWABLE_CATEGORIES: frozenset[str] = DEFAULT_CATEGORY_REGISTRY.viewable_categories()
ACTION_CATEGORIES: frozenset[str] = DEFAULT_CATEGORY_REGISTRY.action_categories()
TRACKED_CATEGORIES: frozenset[str] = DEFAULT_CATEGORY_REGISTRY.tracked_categories()


def all_category_specs(
    *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> tuple[CategorySpec, ...]:
    """Return the immutable tuple of folder category specs in display order."""
    return registry.all()


def category_spec(
    category: str, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> CategorySpec:
    """Return one folder category spec or raise :class:`UnknownCategoryError`."""
    return registry.spec(category)


def category_label_key(
    category: str, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> str:
    """Return the translation key for a folder category or navigation surface."""
    return registry.category_label_key(category)


def category_cover_key(
    category: str, *, registry: CategoryRegistry = DEFAULT_CATEGORY_REGISTRY
) -> str:
    """Return the cover placeholder translation key for a category or surface."""
    return registry.category_cover_key(category)
