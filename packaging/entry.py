"""Frozen executable entry point for the packaged Media Library."""

from __future__ import annotations

import sys

from media_library.app import main

if __name__ == "__main__":
    sys.exit(main())
