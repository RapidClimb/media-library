"""Library folder configuration, top-level scanning, and catalog queries."""

from .models import (
    CATEGORY_FOLDER_NAMES,
    FOLDER_CATEGORIES,
    LibraryError,
    LibraryItem,
    LibraryStats,
    RootRecord,
    RootScanResult,
    ScanReport,
    VolumeIdentity,
    is_ignored_name,
    item_is_missing,
    missing_item_predicate,
)
from .service import LibraryService
from .volumes import (
    RootFolderResolution,
    VolumeResolver,
    WindowsVolumeResolver,
    resolve_root_folder,
)

__all__ = [
    "CATEGORY_FOLDER_NAMES",
    "FOLDER_CATEGORIES",
    "LibraryError",
    "LibraryItem",
    "LibraryStats",
    "LibraryService",
    "RootRecord",
    "RootScanResult",
    "ScanReport",
    "VolumeIdentity",
    "VolumeResolver",
    "WindowsVolumeResolver",
    "RootFolderResolution",
    "item_is_missing",
    "is_ignored_name",
    "missing_item_predicate",
    "resolve_root_folder",
]
