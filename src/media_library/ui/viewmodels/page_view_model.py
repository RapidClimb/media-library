"""Pure-Python page view models for pilot surface pages (B4).

View models compute page state and immutable ``ChromeModel`` descriptions from
plain inputs.  They never import Qt widgets, never hold a ``QWidget`` and never
read window private attributes; pages bind their widgets to the computed model
and the U8 ``ViewState`` contract.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ...unavailable import (
    REASON_ITEM_MISSING,
    REASON_MOVING,
    REASON_ROOT_MISSING,
    REASON_VOLUME_OFFLINE,
    UnavailableSnapshot,
)
from ..features.shell.chrome_model import ChromeAction, ChromeModel, chrome_args

__all__ = [
    "ImageBrowserViewModel",
    "ImageChromeState",
    "UnavailableViewModel",
]

_UNAVAILABLE_ACTION_SIGNALS: dict[str, str] = {
    "relocate": "relocateRequested",
    "roots": "rootsRequested",
    "activity": "activityRequested",
}


class UnavailableViewModel:
    """Snapshot -> chrome model state for ``UnavailablePage``."""

    def __init__(self) -> None:
        self._snapshot = UnavailableSnapshot()
        self._error = ""
        self._generation = 0
        self._model: ChromeModel | None = None

    @property
    def snapshot(self) -> UnavailableSnapshot:
        return self._snapshot

    @property
    def error(self) -> str:
        return self._error

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def model(self) -> ChromeModel | None:
        return self._model

    def set_snapshot(self, snapshot: UnavailableSnapshot, *, error: str = "") -> ChromeModel:
        """Adopt a new snapshot / error and return the rebuilt chrome model."""
        self._snapshot = snapshot
        self._error = error
        return self._rebuild()

    def _rebuild(self) -> ChromeModel:
        model = build_unavailable_model(self._snapshot, self._error)
        self._model = model
        self._generation += 1
        return model

    @staticmethod
    def action_signal(action_id: str) -> str | None:
        """Map a chrome action id to the page signal name it emits."""
        return _UNAVAILABLE_ACTION_SIGNALS.get(action_id)


def build_unavailable_model(snapshot: UnavailableSnapshot, error: str) -> ChromeModel:
    """Build the immutable chrome model for an unavailable snapshot.</summary>"""
    counts = snapshot.counts
    actions = (
        ChromeAction(
            "relocate",
            label_key="unavailable.action.relocate",
            tooltip_key="unavailable.action.relocate.tooltip",
            accessible_key="unavailable.action.relocate",
        ),
        ChromeAction(
            "roots",
            label_key="unavailable.action.roots",
            tooltip_key="unavailable.action.roots.tooltip",
            accessible_key="unavailable.action.roots",
        ),
        ChromeAction(
            "activity",
            label_key="unavailable.action.activity",
            tooltip_key="unavailable.action.activity.tooltip",
            accessible_key="unavailable.action.activity",
        ),
    )
    if error:
        state = "error"
    elif snapshot.is_empty:
        state = "empty"
    else:
        state = "ready"
    return ChromeModel(
        surface_id="unavailable",
        eyebrow_key="nav.organize",
        title_key="nav.unavailable",
        summary_key="unavailable.summary",
        summary_args=chrome_args(
            total=snapshot.total,
            volume_offline=counts.get(REASON_VOLUME_OFFLINE, 0),
            path_missing=counts.get(REASON_ROOT_MISSING, 0),
            item_missing=counts.get(REASON_ITEM_MISSING, 0),
            moving=counts.get(REASON_MOVING, 0),
        ),
        layout="inline",
        secondary_actions=actions,
        state=state,
        error_message=error,
        available_commands=frozenset({"nav.unavailable"}),
    )


@dataclass(frozen=True, slots=True)
class ImageChromeState:
    """Plain inputs describing the image browser chrome at one point in time."""

    album_mode: bool = False
    album_titles: tuple[str, ...] = ()
    is_collection: bool = False
    album_images: int = 0
    album_folders: int = 0
    root_hidden_count: int = 0
    root_image_total: int = 0
    compare_count: int = 0
    empty: bool = False
    selection: tuple[str, ...] = ()


class ImageBrowserViewModel:
    """Chrome / action state for ``ImageBrowserWidget`` without Qt widgets."""

    def __init__(self) -> None:
        self._generation = 0
        self._model: ChromeModel | None = None

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def model(self) -> ChromeModel | None:
        return self._model

    def build_model(
        self,
        state: ImageChromeState,
        translate: Callable[..., str],
        *,
        min_compare: int = 2,
        max_compare: int = 4,
    ) -> ChromeModel:
        model = build_image_chrome_model(
            state,
            translate,
            min_compare=min_compare,
            max_compare=max_compare,
        )
        self._model = model
        self._generation += 1
        return model


def build_image_chrome_model(
    state: ImageChromeState,
    translate: Callable[..., str],
    *,
    min_compare: int = 2,
    max_compare: int = 4,
) -> ChromeModel:
    """Build the stacked chrome model for the image root or an album view."""
    compare_count = state.compare_count
    compare_enabled = min_compare <= compare_count <= max_compare
    compare_visible = True if state.album_mode else compare_count >= min_compare
    compare_tooltip_key = "compare.action_tooltip" if compare_enabled else "compare.action_need"
    if state.album_mode:
        names = list(state.album_titles)
        heading = " / ".join([translate("image.page.root_title"), *names])
        heading_key = ""
        heading_visible = True
        add_visible = state.is_collection
        add_enabled = state.is_collection
        hidden_visible = False
        back_visible = True
        shell_visible = True
        summary_visible = True
        summary_args = chrome_args(
            images=state.album_images,
            folders=state.album_folders,
        )
        summary_key = "image.page.album_summary"
        compare_visible = True
    else:
        heading = ""
        heading_key = "image.page.root_title"
        heading_visible = False
        add_visible = False
        add_enabled = False
        hidden_visible = state.root_hidden_count > 0
        back_visible = False
        shell_visible = hidden_visible or compare_visible
        summary_visible = False
        summary_args = chrome_args(count=state.root_image_total)
        summary_key = "image.page.root_summary"
    actions = (
        ChromeAction(
            "back",
            label_key="image.page.back",
            command_id="image.back",
            placement="leading",
            visible=back_visible,
        ),
        ChromeAction(
            "compare",
            label_key="compare.action",
            command_id="image.compare",
            tooltip_key=compare_tooltip_key,
            visible=compare_visible,
            enabled=compare_enabled,
        ),
        ChromeAction(
            "hidden",
            label_key="image.page.hidden",
            label_args=chrome_args(count=state.root_hidden_count),
            command_id="image.hidden",
            visible=hidden_visible,
        ),
        ChromeAction(
            "add",
            label_key="image.page.add",
            command_id="image.add",
            visible=add_visible,
            enabled=add_enabled,
        ),
    )
    return ChromeModel(
        surface_id="images",
        eyebrow_key="nav.images",
        title_key="image.page.root_title",
        summary_key=summary_key,
        summary_args=summary_args,
        summary_visible=summary_visible,
        heading=heading,
        heading_key=heading_key,
        heading_visible=heading_visible,
        layout="stacked",
        visible=shell_visible,
        secondary_actions=actions,
        state="empty" if state.empty else "ready",
        selection=state.selection,
        available_commands=frozenset({"nav.images"}),
    )
