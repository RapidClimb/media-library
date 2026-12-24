"""Per-series / per-item comic reading memory for the reader (N-03).

Mixed into :class:`ReaderComicViewMixin`.  It loads the effective comic profile
(global settings merged with the series and item overrides), persists manual
preference changes through :class:`ReaderProfileService` using the agreed
write-back rules, and implements the "memory" section of the comic options
menu.  Kept in its own module so ``reader_comic_view.py`` stays under the
project's 1000-line maintainability limit.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from ..comic_layout import (
    COMIC_DIRECTIONS,
    COMIC_FITS,
    COMIC_LAYOUTS,
    DEFAULT_COMIC_DIRECTION,
    DEFAULT_COMIC_FIT,
    DEFAULT_COMIC_LAYOUT,
    normalize_comic_choice,
)
from ..reader_profiles import ReaderProfileService
from .reader_view_base import ReaderViewMixinBase

logger = logging.getLogger(__name__)


class ReaderComicProfileMixin(ReaderViewMixinBase):
    """Effective comic profile, write-back and memory clearing for the dialog."""

    # ------------------------------------------------------------------ helpers

    def _comic_global_defaults(self) -> dict[str, Any]:
        settings = getattr(self._context, "settings", None)
        immersive = getattr(settings, "reader_comic_immersive", True)
        webtoon = getattr(settings, "reader_comic_webtoon", False)
        return {
            "direction": normalize_comic_choice(
                getattr(settings, "reader_comic_direction", DEFAULT_COMIC_DIRECTION),
                COMIC_DIRECTIONS,
                DEFAULT_COMIC_DIRECTION,
            ),
            "layout": normalize_comic_choice(
                getattr(settings, "reader_comic_layout", DEFAULT_COMIC_LAYOUT),
                COMIC_LAYOUTS,
                DEFAULT_COMIC_LAYOUT,
            ),
            "fit": normalize_comic_choice(
                getattr(settings, "reader_comic_fit", DEFAULT_COMIC_FIT),
                COMIC_FITS,
                DEFAULT_COMIC_FIT,
            ),
            "webtoon": webtoon if isinstance(webtoon, bool) else False,
            "immersive": immersive if isinstance(immersive, bool) else True,
        }

    def _merged_comic_profile(self) -> dict[str, Any]:
        defaults = self._comic_global_defaults()
        service = self._reader_profiles
        if service is None:
            return defaults
        try:
            return service.effective_profile(
                defaults, item_id=self._item_id, series_key=self._series_key
            )
        except Exception:
            logger.exception("Could not load the comic reading profile for %s", self._path)
            return defaults

    # ------------------------------------------------------------------ init / apply

    def _init_comic_profile(self) -> None:
        """Resolve the effective comic profile before the dialog UI is built."""
        defaults = self._comic_global_defaults()
        self._comic_direction = defaults["direction"]
        self._comic_layout = defaults["layout"]
        self._comic_fit = defaults["fit"]
        self._comic_webtoon = defaults["webtoon"]
        self._comic_immersive = defaults["immersive"]
        self._reader_profiles: ReaderProfileService | None = None
        database = getattr(self._context, "database", None)
        if database is not None:
            try:
                self._reader_profiles = ReaderProfileService(database)
            except Exception:
                logger.exception("Could not open reader profile storage")
        self._series_key: str | None = None
        self._item_only_scope = False
        if self._reader_profiles is not None and self._item_id is not None:
            try:
                self._series_key = self._reader_profiles.series_key_for_item(self._item_id)
            except Exception:
                logger.exception("Could not resolve the series key for %s", self._path)
                self._series_key = None
        merged = self._merged_comic_profile()
        self._comic_direction = merged["direction"]
        self._comic_layout = merged["layout"]
        self._comic_fit = merged["fit"]
        self._comic_webtoon = merged["webtoon"]
        self._comic_immersive = merged["immersive"]

    def _apply_comic_profile_values(self, values: dict[str, Any]) -> None:
        """Apply profile values restored from an upper layer without writing back."""
        if values["webtoon"] != self._comic_webtoon:
            self._set_comic_webtoon(bool(values["webtoon"]), persist=False)
        if values["direction"] != self._comic_direction:
            self._set_comic_direction(values["direction"], persist=False)
        if values["layout"] != self._comic_layout:
            self._set_comic_layout(values["layout"], persist=False)
        if values["fit"] != self._comic_fit:
            self._set_comic_fit(values["fit"], persist=False)
        if values["immersive"] != self._comic_immersive:
            immersive = bool(values["immersive"])
            button = getattr(self, "_immersive_button", None)
            if button is not None:
                button.blockSignals(True)
                button.setChecked(immersive)
                button.blockSignals(False)
            self._on_comic_immersive_toggled(immersive, persist=False)

    # ------------------------------------------------------------------ persistence

    def _persist_comic_preference(self, field: str, value: object) -> None:
        """Write one manual comic preference change (never interrupts reading)."""
        service = getattr(self, "_reader_profiles", None)
        if service is None:
            return
        try:
            service.write_preference(
                item_id=self._item_id,
                series_key=self._series_key,
                field=field,
                value=value,
                item_only=bool(self._item_only_scope),
            )
        except Exception:
            logger.exception("Could not persist comic reading preference %s", field)

    # ------------------------------------------------------------------ menu actions

    def _set_item_only_scope(self, checked: bool) -> None:
        self._item_only_scope = bool(checked)

    def _has_item_profile_override(self) -> bool:
        service = getattr(self, "_reader_profiles", None)
        if service is None or self._item_id is None:
            return False
        try:
            return bool(service.has_item_profile(self._item_id))
        except Exception:
            logger.exception("Could not inspect the item reading profile for %s", self._path)
            return False

    def _has_series_profile_override(self) -> bool:
        service = getattr(self, "_reader_profiles", None)
        if service is None or not self._series_key:
            return False
        try:
            return bool(service.has_series_profile(self._series_key))
        except Exception:
            logger.exception("Could not inspect the series reading profile for %s", self._path)
            return False

    def _clear_item_reader_profile(self) -> None:
        service = getattr(self, "_reader_profiles", None)
        if service is None or self._item_id is None:
            return
        try:
            service.clear_item_profile(self._item_id)
        except Exception:
            logger.exception("Could not clear the item reading profile for %s", self._path)
            return
        self._apply_comic_profile_values(self._merged_comic_profile())

    def _clear_series_reader_profile(self) -> None:
        service = getattr(self, "_reader_profiles", None)
        if service is None or not self._series_key:
            return
        try:
            service.clear_series_profile(self._series_key)
        except Exception:
            logger.exception("Could not clear the series reading profile for %s", self._path)
            return
        self._apply_comic_profile_values(self._merged_comic_profile())

    def _save_comic_settings_as_global_default(self) -> None:
        """Write the five current comic values into the global settings defaults."""
        context = self._context
        store = getattr(context, "settings_store", None)
        settings = getattr(context, "settings", None)
        if store is None or settings is None:
            return
        try:
            candidate = replace(
                settings,
                reader_comic_immersive=bool(self._comic_immersive),
                reader_comic_direction=self._comic_direction,
                reader_comic_layout=self._comic_layout,
                reader_comic_fit=self._comic_fit,
                reader_comic_webtoon=bool(self._comic_webtoon),
            )
            if candidate == settings:
                return
            store.save(candidate)
            context.settings = candidate
        except Exception:
            logger.exception("Could not save global comic reader defaults")
