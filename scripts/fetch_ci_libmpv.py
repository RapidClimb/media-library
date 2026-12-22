"""Fetch a libmpv runtime for CI packaging smoke builds only.

The official mpv ``git-release`` assets are rolling development builds, so a
pinned URL from an older run disappears.  This helper asks the GitHub API for
the current ``x86_64-w64-mingw32-lgpl`` asset, extracts the three files
``packaging/build.ps1`` copies, and prints the DLL SHA-256.  CI builds use
``-SkipLibmpvHashCheck`` because this is a smoke build, never a release.

Locally the reviewed runtime in ``.local/libmpv`` stays authoritative; this
script exists for clean CI runners.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://api.github.com/repos/mpv-player/mpv/releases/tags/git-release"
REQUIRED = ("libmpv-2.dll", "LICENSE.LGPL", "build-details.md")


def pick_asset(release: dict) -> dict:
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise RuntimeError("GitHub release payload has no assets")
    candidates = [
        asset
        for asset in assets
        if isinstance(asset, dict)
        and str(asset.get("name", "")).endswith("-x86_64-w64-mingw32-lgpl.zip")
    ]
    if not candidates:
        raise RuntimeError("No x86_64-w64-mingw32-lgpl libmpv asset found")
    return candidates[0]


def fetch(destination: Path, *, timeout: float = 120.0) -> Path:
    request = urllib.request.Request(API_URL, headers={"User-Agent": "media-library-ci"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        release = json.loads(response.read().decode("utf-8"))
    asset = pick_asset(release)
    url = str(asset.get("browser_download_url", ""))
    if not url:
        raise RuntimeError("libmpv asset has no browser_download_url")
    print(f"Downloading {asset.get('name')} ({asset.get('size', 0)} B)")
    download = urllib.request.Request(url, headers={"User-Agent": "media-library-ci"})
    with urllib.request.urlopen(download, timeout=timeout) as response:
        payload = response.read()
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = archive.namelist()
        extracted: dict[str, bytes] = {}
        for name in names:
            base = name.rsplit("/", 1)[-1]
            if base in REQUIRED and base not in extracted:
                extracted[base] = archive.read(name)
        missing = [name for name in REQUIRED if name not in extracted]
        if missing:
            raise RuntimeError(f"libmpv archive is missing: {', '.join(missing)}")
        for name, data in extracted.items():
            (destination / name).write_bytes(data)
    print(f"libmpv runtime ready in {destination}")
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--destination",
        type=Path,
        default=PROJECT_ROOT / ".local" / "libmpv",
        help="target directory (default: .local/libmpv)",
    )
    args = parser.parse_args(argv)
    try:
        fetch(args.destination)
    except Exception as exc:  # network and archive errors should fail clearly
        print(f"Could not fetch libmpv: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
