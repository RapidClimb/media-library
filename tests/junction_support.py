"""Windows directory-junction helper shared by filesystem boundary tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def create_junction(target: Path, link: Path) -> None:
    """Create ``link`` pointing at ``target`` or skip on unsupported platforms."""
    if os.name != "nt":
        pytest.skip("directory junctions are Windows-only")
    winapi = pytest.importorskip("_winapi")
    create = getattr(winapi, "CreateJunction", None)
    if create is None:
        pytest.skip("this Python build cannot create junctions")
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    create(str(target), str(link))
