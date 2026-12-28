"""Manual update check against GitHub Releases.

Nothing in this module runs at application start.  ``UpdateChecker.check()``
performs the only network requests and is called exclusively from the explicit
"Check for updates" action.  Release API digests are preferred; the published
``SHA256SUMS.txt`` asset fills in older releases.  Missing checksums remain
``None`` so the UI never invents a hash.
"""

from __future__ import annotations

import json
import logging
import re
import socket
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .errors import AppError
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import getproxies

from . import __version__
from .metadata.url_safety import (
    GITHUB_API_HOSTS,
    GITHUB_DOWNLOAD_HOSTS,
    GITHUB_RELEASE_HOSTS,
    UrlSafetyError,
    open_public_https_url,
    validate_https_url,
)
from .settings import PROXY_MODES, effective_proxy_url, normalize_proxy_url

logger = logging.getLogger(__name__)

REPOSITORY = "RapidClimb/media-library"
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{REPOSITORY}/releases"
USER_AGENT = f"MediaLibrary/{__version__} update-check (+https://github.com/{REPOSITORY})"
MAX_RELEASE_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_CHECKSUM_RESPONSE_BYTES = 256 * 1024
MAX_NOTES_CHARS = 12_000
DEFAULT_TIMEOUT_SECONDS = 10.0

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
_VERSION_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")
_HTTP_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

HttpRequest = Callable[[str, str, Mapping[str, str]], tuple[int, bytes]]


class UpdateCheckError(RuntimeError):
    """A manual update check failed with a stable, localizable reason code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        message = f"{code}: {detail}" if detail else code
        super().__init__(message)

    def to_app_error(self) -> AppError:
        """Adapt this legacy failure into the unified typed error contract."""
        from .errors import to_app_error

        return to_app_error(self)


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    name: str
    size_bytes: int
    download_url: str
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ReleaseInfo:
    current_version: str
    version: str
    tag_name: str
    title: str
    html_url: str
    published_at: str
    notes: str
    assets: tuple[ReleaseAsset, ...]
    checked_at: str
    update_available: bool


def normalize_version_tag(tag_name: str) -> str:
    """Return a bare ``X.Y.Z`` version from a release tag or raise."""
    match = _VERSION_RE.match(str(tag_name or "").strip())
    if match is None:
        raise UpdateCheckError("unsupported_version", str(tag_name or ""))
    return ".".join(match.groups())


def _version_tuple(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(part) for part in normalize_version_tag(version).split("."))
    return major, minor, patch


def _valid_sha256(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    digest = value.strip().lower()
    if digest.startswith("sha256:"):
        digest = digest[7:]
    return digest if _SHA256_RE.match(digest) else None


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse release ``SHA256SUMS.txt`` lines into ``{filename: sha256}``."""
    sums: dict[str, str] = {}
    for line in text.splitlines():
        match = _SUM_LINE_RE.match(line.strip())
        if match is None:
            continue
        filename = match.group(2).replace("\\", "/").rsplit("/", 1)[-1]
        if filename:
            sums[filename] = match.group(1).lower()
    return sums


_RELEASE_URL_HOSTS = GITHUB_RELEASE_HOSTS
_DOWNLOAD_URL_HOSTS = ("github.com",)


def _safe_https_url(
    value: object, fallback: str | None, allowed_hosts: tuple[str, ...]
) -> str | None:
    if not isinstance(value, str):
        return fallback
    try:
        return validate_https_url(value.strip(), allowed_hosts=allowed_hosts)
    except UrlSafetyError:
        return fallback


def _safe_release_url(value: object, fallback: str) -> str:
    return _safe_https_url(value, fallback, _RELEASE_URL_HOSTS) or fallback


def _is_safe_download_url(value: object) -> str | None:
    """Return a GitHub HTTPS asset URL, or None for any other host/scheme."""
    return _safe_https_url(value, None, _DOWNLOAD_URL_HOSTS)


@dataclass
class UpdateChecker:
    """Query the latest stable GitHub release when the user asks."""

    current_version: str = __version__
    settings_supplier: Callable[[], Any] | None = None
    http_request: HttpRequest | None = None
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    _last_request_at: float = field(default=0.0, init=False, repr=False)

    def __post_init__(self) -> None:
        self.timeout = max(1.0, float(self.timeout))
        if self.http_request is None:
            self.http_request = self._default_http_request

    def _proxy_map(self) -> dict[str, str]:
        mode, url = "system", ""
        supplier = self.settings_supplier
        if supplier is not None:
            try:
                settings = supplier()
                mode = str(getattr(settings, "proxy_mode", "system"))
                url = effective_proxy_url(settings)
            except Exception:
                logger.debug("Could not read proxy settings for update check")
        if mode not in PROXY_MODES:
            mode = "system"
        if mode == "none":
            return {}
        if mode == "custom" and url:
            try:
                proxy = normalize_proxy_url(url)
            except ValueError:
                return {}
            return {"http": proxy, "https": proxy}
        return {
            key: str(value)
            for key, value in getproxies().items()
            if key in {"http", "https"} and value
        }

    def _default_http_request(
        self, method: str, url: str, headers: Mapping[str, str]
    ) -> tuple[int, bytes]:
        host_allowlist = (
            GITHUB_API_HOSTS if url == LATEST_RELEASE_API_URL else GITHUB_DOWNLOAD_HOSTS
        )
        return open_public_https_url(
            url=url,
            headers=headers,
            timeout=self.timeout,
            proxy_map=self._proxy_map(),
            max_bytes=MAX_RELEASE_RESPONSE_BYTES,
            allowed_hosts=host_allowlist,
            method=method,
        )

    def _request(
        self, url: str, *, max_bytes: int, headers: Mapping[str, str] | None = None
    ) -> bytes:
        request_headers = {"User-Agent": USER_AGENT, **_HTTP_HEADERS}
        if headers:
            request_headers.update(headers)
        http_request = self.http_request
        if http_request is None:
            raise UpdateCheckError("network", "http_client_unavailable")
        try:
            status, raw = http_request("GET", url, request_headers)
        except TimeoutError:
            raise UpdateCheckError("timeout", "") from None
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise UpdateCheckError("timeout", "") from None
            raise UpdateCheckError("network", type(exc.reason).__name__) from None
        except Exception as exc:
            raise UpdateCheckError("network", type(exc).__name__) from None
        if status != 200:
            raise UpdateCheckError("http", str(status))
        if len(raw) > max_bytes:
            raise UpdateCheckError("invalid_response", "response_too_large")
        return raw

    def _fetch_checksums(self, url: str) -> dict[str, str]:
        safe_url = _is_safe_download_url(url)
        if safe_url is None:
            return {}
        try:
            raw = self._request(
                safe_url,
                max_bytes=MAX_CHECKSUM_RESPONSE_BYTES,
                headers={"Accept": "text/plain"},
            )
            return parse_sha256sums(raw.decode("utf-8", errors="replace"))
        except UpdateCheckError as exc:
            logger.info("Could not fetch release checksums: %s", exc)
            return {}
        except Exception:
            logger.info("Could not decode release checksums", exc_info=True)
            return {}

    def check(self) -> ReleaseInfo:
        """Fetch and parse the latest stable release.  Never called automatically."""
        raw = self._request(LATEST_RELEASE_API_URL, max_bytes=MAX_RELEASE_RESPONSE_BYTES)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError, json.JSONDecodeError:
            raise UpdateCheckError("invalid_response", "json") from None
        if not isinstance(payload, dict):
            raise UpdateCheckError("invalid_response", "json")
        tag_name = str(payload.get("tag_name") or "").strip()
        version = normalize_version_tag(tag_name)
        title = " ".join(str(payload.get("name") or version).split()) or version
        fallback_url = (
            f"{RELEASES_PAGE_URL}/tag/{quote(tag_name, safe='')}" if tag_name else RELEASES_PAGE_URL
        )
        html_url = _safe_release_url(payload.get("html_url"), fallback_url)
        published_at = str(payload.get("published_at") or "").strip()
        notes = str(payload.get("body") or "").strip()
        if len(notes) > MAX_NOTES_CHARS:
            notes = notes[:MAX_NOTES_CHARS].rstrip() + "…"

        raw_assets = payload.get("assets")
        asset_maps = (
            [entry for entry in raw_assets if isinstance(entry, dict)]
            if isinstance(raw_assets, list)
            else []
        )
        checksum_url = ""
        for entry in asset_maps:
            name = entry.get("name")
            if not isinstance(name, str) or name.strip().casefold() != "sha256sums.txt":
                continue
            safe_url = _is_safe_download_url(entry.get("browser_download_url"))
            if safe_url is not None:
                checksum_url = safe_url
                break
        checksum_map = self._fetch_checksums(checksum_url) if checksum_url else {}

        assets: list[ReleaseAsset] = []
        for entry in asset_maps:
            name = entry.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            safe_url = _is_safe_download_url(entry.get("browser_download_url"))
            if safe_url is None:
                continue
            try:
                size_bytes = max(0, int(entry.get("size") or 0))
            except TypeError, ValueError:
                size_bytes = 0
            digest = _valid_sha256(entry.get("digest")) or checksum_map.get(name.strip())
            assets.append(
                ReleaseAsset(
                    name=name.strip(),
                    size_bytes=size_bytes,
                    download_url=safe_url,
                    sha256=digest,
                )
            )
        assets.sort(key=lambda asset: asset.name.casefold())
        try:
            update_available = _version_tuple(version) > _version_tuple(self.current_version)
        except UpdateCheckError:
            update_available = False
        return ReleaseInfo(
            current_version=self.current_version,
            version=version,
            tag_name=tag_name,
            title=title,
            html_url=html_url,
            published_at=published_at,
            notes=notes,
            assets=tuple(assets),
            checked_at=datetime.now(UTC).isoformat(timespec="seconds"),
            update_available=update_available,
        )
