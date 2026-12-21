"""Resilient registration of the bundled Pillow image plugins.

``pillow-avif-plugin`` registers its AVIF opener as an import side effect and
``pillow-heif`` exposes ``register_heif_opener()``.  Both packages are shipped
with the app, but a missing or broken binary must never stop the library from
starting: each plugin is registered independently, failures are logged and the
remaining Pillow formats continue to work.
"""

from __future__ import annotations

import importlib
import logging
import threading

logger = logging.getLogger(__name__)

_IMAGE_PLUGIN_FORMATS: tuple[str, ...] = ("avif", "heif")
_LOCK = threading.Lock()
_REGISTERED: dict[str, bool] | None = None


def _register_avif() -> None:
    module = importlib.import_module("pillow_avif")
    plugin = getattr(module, "AvifImagePlugin", None)
    if plugin is None or not getattr(plugin, "SUPPORTED", False):
        raise ImportError("pillow_avif has no working AVIF decoder")


def _register_heif() -> None:
    module = importlib.import_module("pillow_heif")
    register = getattr(module, "register_heif_opener", None)
    if not callable(register):
        raise ImportError("pillow_heif has no register_heif_opener()")
    register()


def register_image_plugins() -> dict[str, bool]:
    """Register AVIF/HEIF openers once and return their real availability.

    The returned mapping is a copy with ``"avif"`` and ``"heif"`` boolean
    entries.  A failed plugin is recorded as ``False`` and logged; it never
    raises to callers so ordinary JPEG/PNG/WebP support is unaffected.
    """
    global _REGISTERED
    with _LOCK:
        if _REGISTERED is not None:
            return dict(_REGISTERED)
        status = dict.fromkeys(_IMAGE_PLUGIN_FORMATS, False)
        loaders = (("avif", _register_avif), ("heif", _register_heif))
        for name, loader in loaders:
            try:
                loader()
                # Verify the opener really landed in Pillow's registry.
                from PIL import Image

                Image.init()
                status[name] = "AVIF" in Image.OPEN if name == "avif" else "HEIF" in Image.OPEN
                if not status[name]:
                    logger.warning("Image plugin %s did not register an opener", name)
            except Exception as exc:  # pragma: no cover - exercised via monkeypatch
                logger.warning("Image plugin %s unavailable: %s", name, exc)
        _REGISTERED = status
        if any(status.values()):
            logger.info("Image plugins registered: %s", status)
        return dict(status)


def _reset_image_plugin_state() -> None:
    """Clear the one-time registration cache (used by tests and self-check)."""
    global _REGISTERED
    with _LOCK:
        _REGISTERED = None


def image_plugin_status() -> dict[str, bool]:
    """Return registered plugin availability without importing them again."""
    with _LOCK:
        return dict(_REGISTERED) if _REGISTERED is not None else {}
