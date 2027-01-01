"""Fetch a libmpv runtime for CI packaging smoke builds only.

The official mpv ``git-release`` assets are rolling development builds, so a
pinned URL from an older run disappears.  This helper asks the GitHub API for
the current ``x86_64-w64-mingw32-lgpl`` asset, verifies the asset URL host and
SHA-256 digest, extracts only the three files ``packaging/build.ps1`` copies,
and prints the archive SHA-256.  Downloads use the shared HTTPS/host-allowlist
guarded transport with bounded reads and member extraction.  CI builds use
``-SkipLibmpvHashCheck`` because this is a smoke build, never a release.

Locally the reviewed runtime in ``.local/libmpv`` stays authoritative; this
script exists for clean CI runners.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from media_library.metadata.url_safety import (  # noqa: E402
    GITHUB_API_HOSTS,
    GITHUB_DOWNLOAD_HOSTS,
    UrlSafetyError,
    open_public_https_url,
    validate_https_url,
)

API_URL = "https://api.github.com/repos/mpv-player/mpv/releases/tags/git-release"
USER_AGENT = "media-library-ci"
REQUIRED = ("libmpv-2.dll", "LICENSE.LGPL", "build-details.md")
MAX_RELEASE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4096
# The rolling x86_64-w64-mingw32-lgpl dev asset can grow between CI runs.
# On 2027-01-01 its libmpv-2.dll member was 134,719,488 bytes (about 128.5 MiB),
# which exceeded the previous 128 MiB budget. Keep bounded headroom above the
# observed runtime; only the three required files are extracted.
MAX_MEMBER_BYTES = 192 * 1024 * 1024
MAX_TOTAL_EXTRACTED_BYTES = 192 * 1024 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _normalize_sha256(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RuntimeError(f"{field} must be a SHA-256 string")
    digest = value.strip().lower()
    if digest.startswith("sha256:"):
        digest = digest[7:]
    if not _SHA256_RE.fullmatch(digest):
        raise RuntimeError(f"{field} is not a valid SHA-256 digest")
    return digest


def _expected_digest(asset: dict, override: str | None) -> str:
    raw_digest = asset.get("digest")
    if raw_digest is not None and (
        not isinstance(raw_digest, str) or not raw_digest.strip().lower().startswith("sha256:")
    ):
        raise RuntimeError("libmpv asset digest is not a sha256 digest")
    asset_digest = _normalize_sha256(raw_digest, field="libmpv asset digest")
    override_digest = _normalize_sha256(override, field="expected_sha256")
    if override_digest and asset_digest and override_digest != asset_digest:
        raise RuntimeError("libmpv asset digest does not match expected SHA-256")
    digest = override_digest or asset_digest
    if digest is None:
        raise RuntimeError("libmpv asset has no SHA-256 digest; pass --sha256")
    return digest


def _fetch_bytes(
    url: str,
    *,
    allowed_hosts: tuple[str, ...],
    max_bytes: int,
    timeout: float,
    accept: str | None = None,
) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    try:
        status, payload = open_public_https_url(
            url=url,
            headers=headers,
            timeout=timeout,
            proxy_map={},
            max_bytes=max_bytes,
            allowed_hosts=allowed_hosts,
            method="GET",
        )
    except UrlSafetyError as exc:
        raise RuntimeError(f"Refused libmpv download URL: {exc}") from exc
    if status != 200:
        raise RuntimeError(f"libmpv download failed with HTTP {status}")
    if len(payload) > max_bytes:
        raise RuntimeError("libmpv download exceeded the byte limit")
    return payload


def _extract_required(payload: bytes) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_MEMBERS:
                raise RuntimeError("libmpv archive exceeds the member limit")
            extracted: dict[str, bytes] = {}
            total = 0
            for info in infos:
                if info.is_dir():
                    continue
                base = info.filename.rsplit("/", 1)[-1]
                if base not in REQUIRED or base in extracted:
                    continue
                if info.file_size > MAX_MEMBER_BYTES:
                    raise RuntimeError("libmpv archive member exceeds the size limit")
                with archive.open(info) as handle:
                    data = handle.read(MAX_MEMBER_BYTES + 1)
                if len(data) > MAX_MEMBER_BYTES:
                    raise RuntimeError("libmpv archive member exceeds the size limit")
                total += len(data)
                if total > MAX_TOTAL_EXTRACTED_BYTES:
                    raise RuntimeError("libmpv archive extracted size exceeds the limit")
                extracted[base] = data
    except zipfile.BadZipFile as exc:
        raise RuntimeError("libmpv archive is not a valid ZIP file") from exc
    missing = [name for name in REQUIRED if name not in extracted]
    if missing:
        raise RuntimeError(f"libmpv archive is missing: {', '.join(missing)}")
    return extracted


def fetch(
    destination: Path,
    *,
    timeout: float = 120.0,
    expected_sha256: str | None = None,
) -> Path:
    api_payload = _fetch_bytes(
        API_URL,
        allowed_hosts=GITHUB_API_HOSTS,
        max_bytes=MAX_RELEASE_BYTES,
        timeout=timeout,
        accept="application/vnd.github+json",
    )
    try:
        release = json.loads(api_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("GitHub release payload is not valid JSON") from exc
    if not isinstance(release, dict):
        raise RuntimeError("GitHub release payload is not an object")
    asset = pick_asset(release)

    raw_url = str(asset.get("browser_download_url", "")).strip()
    if not raw_url:
        raise RuntimeError("libmpv asset has no browser_download_url")
    try:
        safe_url = validate_https_url(raw_url, allowed_hosts=("github.com",))
    except UrlSafetyError as exc:
        raise RuntimeError(f"Refused libmpv asset URL: {exc}") from exc
    expected_digest = _expected_digest(asset, expected_sha256)

    print(f"Downloading {asset.get('name')} ({asset.get('size', 0)} B)")
    payload = _fetch_bytes(
        safe_url,
        allowed_hosts=GITHUB_DOWNLOAD_HOSTS,
        max_bytes=MAX_ARCHIVE_BYTES,
        timeout=timeout,
    )
    actual_digest = hashlib.sha256(payload).hexdigest()
    if actual_digest != expected_digest:
        raise RuntimeError(
            f"libmpv archive SHA-256 mismatch: {actual_digest} (expected {expected_digest})"
        )
    print(f"libmpv archive SHA-256: {actual_digest}")

    extracted = _extract_required(payload)
    destination.mkdir(parents=True, exist_ok=True)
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
    parser.add_argument(
        "--sha256",
        default=None,
        help="expected archive SHA-256 when the release API has no digest",
    )
    args = parser.parse_args(argv)
    try:
        fetch(args.destination, expected_sha256=args.sha256)
    except Exception as exc:  # network and archive errors should fail clearly
        print(f"Could not fetch libmpv: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
