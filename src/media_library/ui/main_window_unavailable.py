"""Unavailable buffer wiring for the main window (N-14).

Keeps the read-only unavailable counts for the info-row entry, polls root /
volume state while any root is unavailable, and requests a rescan as soon as
a root comes back so entries return to their normal views automatically.

Root probing touches drive letters and disconnected volumes, so the timer only
starts a job on the shared JobManager; the result is applied on the UI thread.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from ..library.models import ROOT_STATE_ONLINE
from ..tasks.jobs import JobEvent, JobSpec
from ..unavailable import UnavailableCounts, UnavailableService
from .main_window_base import MainWindowMixinBase
from .main_window_chrome import UNAVAILABLE_VIEW

if TYPE_CHECKING:
    from .unavailable_page import UnavailablePage

logger = logging.getLogger(__name__)

#: Poll interval while at least one root is offline / path-missing.
UNAVAILABLE_POLL_INTERVAL_MS = 5000
UNAVAILABLE_PROBE_JOB_KEY = "unavailable:probe"
_UNAVAILABLE_PROBE_JOB_KIND = "unavailable_probe"
_EMPTY_COUNTS = UnavailableCounts()


class UnavailableMixin(MainWindowMixinBase):
    """Unavailable buffer entry, polling and auto-recovery."""

    def _init_unavailable_monitor(self) -> None:
        self._unavailable_service = UnavailableService(
            self._context.database, self._library, self._context.mover
        )
        self._unavailable_counts: UnavailableCounts | None = None
        self._unavailable_root_states: dict[int, str] = {}
        self._unavailable_probe_running = False
        self._unavailable_page_instance: UnavailablePage | None = None
        self._unavailable_timer = QTimer(self)
        self._unavailable_timer.setInterval(UNAVAILABLE_POLL_INTERVAL_MS)
        self._unavailable_timer.timeout.connect(self._poll_unavailable_roots)

    @property
    def _unavailable_page(self) -> UnavailablePage:
        """Build the unavailable view lazily when first opened or refreshed."""
        page = self._unavailable_page_instance
        if page is None:
            from .unavailable_page import UnavailablePage as _UnavailablePage

            page = _UnavailablePage(self._context, self)
            page.relocateRequested.connect(self._on_unavailable_relocate_requested)
            page.rootsRequested.connect(self._open_roots_dialog)
            page.activityRequested.connect(self._open_activity_panel)
            self._stack.addWidget(page)
            from .endfield_polish import polish_endfield

            polish_endfield(page)
            self._unavailable_page_instance = page
        return page

    # ------------------------------------------------------------------ entry / badges
    def _update_unavailable_entry(self) -> None:
        button = getattr(self, "_unavailable_button", None)
        if button is None:
            return
        counts = self._unavailable_counts or _EMPTY_COUNTS
        total = counts.total
        visible = total > 0 or self._current_category == UNAVAILABLE_VIEW
        button.setText(self._t("unavailable.button", count=total))
        button.setAccessibleName(self._t("unavailable.button", count=total))
        button.setToolTip(self._t("unavailable.button.tooltip"))
        button.setVisible(visible)

    def _open_unavailable_view(self) -> None:
        """Switch to the unavailable buffer view (or refresh it when active)."""
        if self._current_category == UNAVAILABLE_VIEW:
            self._reload_items(preserve_selection=True)
            return
        self._active_smart_collection_id = None
        if self._current_category != UNAVAILABLE_VIEW:
            self._capture_current_layout()
        self._current_category = UNAVAILABLE_VIEW
        self._apply_category_layout(UNAVAILABLE_VIEW)
        self._clear_nav_selection()
        self._retranslate_ui()
        self._persist_view_state()

    def _clear_nav_selection(self) -> None:
        group = getattr(self, "_button_group", None)
        if group is not None:
            was_exclusive = group.exclusive()
            group.setExclusive(False)
            for button in group.buttons():
                button.setChecked(False)
            group.setExclusive(was_exclusive)
        else:  # pragma: no cover - the chrome always builds the button group
            for button in getattr(self, "_nav_buttons", {}).values():
                button.setChecked(False)

    def _on_unavailable_relocate_requested(self) -> None:
        """Relocation / relinking happens in the maintenance dialog."""
        self._open_maintenance_dialog()

    # ------------------------------------------------------------------ polling / recovery
    def _sync_unavailable_timer(self) -> None:
        timer = getattr(self, "_unavailable_timer", None)
        if timer is None:
            return
        offline = any(
            state != ROOT_STATE_ONLINE for state in self._unavailable_root_states.values()
        )
        if offline and self.isVisible():
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()

    def _poll_unavailable_roots(self) -> None:
        """Start a background probe for root / volume state changes."""
        if not self.isVisible():
            self._unavailable_timer.stop()
            return
        if self._unavailable_probe_running:
            return
        service = self._unavailable_service
        spec = JobSpec(
            key=UNAVAILABLE_PROBE_JOB_KEY,
            kind=_UNAVAILABLE_PROBE_JOB_KIND,
            runner=lambda _context: service.root_states(),
            group="unavailable_probe",
            priority=60,
        )
        self._unavailable_probe_running = True
        if not self._task_center.start_job(spec):
            self._unavailable_probe_running = False

    def _on_unavailable_probe_event(self, event: JobEvent) -> bool:
        """Apply a finished background probe; return whether ``event`` was ours."""
        if event.key != UNAVAILABLE_PROBE_JOB_KEY:
            return False
        if event.event == "finished":
            self._unavailable_probe_running = False
            if isinstance(event.result, dict):
                self._apply_unavailable_root_states(dict(event.result))
        elif event.event in ("failed", "cancelled"):
            self._unavailable_probe_running = False
            if event.event == "failed":
                logger.warning("Could not poll root availability: %s", event.error)
        return True

    def _apply_unavailable_root_states(self, current: dict[int, str]) -> None:
        """React to a probed root-state snapshot on the UI thread."""
        previous = self._unavailable_root_states
        if current == previous:
            return
        self._unavailable_root_states = current
        recovered = [
            root_id
            for root_id, state in sorted(previous.items())
            if state != ROOT_STATE_ONLINE and current.get(root_id) == ROOT_STATE_ONLINE
        ]
        if recovered:
            logger.info("Roots back online: %s; requesting a rescan", recovered)
            self._stats_dirty = True
            if self._scanning:
                self._pending_rescan = True
            else:
                self._start_scan()
            return
        # A root changed state without coming back (for example an offline
        # volume turned into a missing path): refresh counts and the view.
        self._stats_dirty = True
        self._refresh_catalog_stats()
        if self._current_category == UNAVAILABLE_VIEW:
            self._reload_items(preserve_selection=True)

    def _refresh_unavailable_after_dialog(self) -> None:
        """Reload counts and the view after a related dialog closes."""
        self._stats_dirty = True
        if self._current_category == UNAVAILABLE_VIEW:
            self._reload_items(preserve_selection=True)
        else:
            self._apply_catalog_stats()
