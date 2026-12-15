"""Deterministic local file names for downloaded metadata cover images."""

from __future__ import annotations

import re

_SAFE_PART = re.compile(r"[^A-Za-z0-9_-]+")


def cover_filename(provider_id: str, provider_item_id: str) -> str:
    """Return a safe, stable filename for one provider work's cached cover."""
    provider = _SAFE_PART.sub("_", str(provider_id).strip())[:24].strip("_") or "metadata"
    item = _SAFE_PART.sub("_", str(provider_item_id).strip())[:64].strip("_") or "item"
    return f"{provider}_{item}.jpg"
