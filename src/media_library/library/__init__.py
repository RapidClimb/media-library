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
)
from .service import LibraryService
from .volumes import VolumeResolver, WindowsVolumeResolver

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
    "is_ignored_name",
]
