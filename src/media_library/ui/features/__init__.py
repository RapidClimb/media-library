"""Feature-owned widgets and the U9 feature-slice manifest.

Each directory under ``ui/features/`` is a self-contained UI feature slice:
pages/dialogs and their local state, descriptors and helpers live inside the
slice; the package ``__init__`` exposes only the stable entry modules listed
in ``FEATURE_SLICES``.  New UI pages or dialogs never return to flat
``ui/*.py`` modules, and slices never import ``main_window*`` internals.
"""

from __future__ import annotations

FEATURE_SLICES: dict[str, tuple[str, ...]] = {
    "common": ("card_page", "decode_runtime", "error_presenter"),
    "images": ("image_page",),
    "mixed": ("mixed_manager_dialog", "mixed_page"),
    "shell": ("app_shell", "chrome_model", "surfaces", "view_state"),
    "storage": (
        "cleanup_list_dialog",
        "decision_flow",
        "disk_usage_panel",
        "duplicate_pages_dialog",
        "duplicates_dialog",
        "similar_images_dialog",
    ),
    "theme": ("manager", "spec"),
}
