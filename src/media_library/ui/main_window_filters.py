"""Search, category/view filters, saved filters, tags, bookmarks and ratings."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .main_window_base import MainWindowMixinBase
from .main_window_filter_state import MainWindowFilterStateMixin
from .main_window_selection import MainWindowSelectionMixin
from .main_window_tag_filter import MainWindowTagFilterMixin

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class FilterMixin(
    MainWindowFilterStateMixin,
    MainWindowSelectionMixin,
    MainWindowTagFilterMixin,
    MainWindowMixinBase,
):
    """Search, category/view filters, saved filters, tags, bookmarks and ratings."""
