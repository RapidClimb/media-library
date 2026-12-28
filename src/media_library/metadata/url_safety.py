"""Strict URL policy and guarded HTTPS transport.

URLs fetched by the app (provider covers, metadata APIs, update checks) are
untrusted input.  The shared policy below:

* requires HTTPS (protocol-relative ``//`` input can be upgraded at parse
  boundaries, never by the transport itself);
* rejects userinfo, non-443 ports, IP literals, fragments, control characters,
  whitespace, backslashes and non-ASCII input;
* optionally enforces a per-provider host allowlist (exact host or ``.domain``
  subdomain suffix);
* for direct connections (including hosts bypassing the proxy), requires every
  locally resolved address to be public, blocking loopback / private /
  link-local targets; when an HTTPS proxy actually handles the request,
  target DNS resolution is delegated to that proxy;
* re-validates every redirect target instead of following ``urllib`` redirects
  blindly.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any
from urllib.error import HTTPError
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit
from urllib.request import (
    HTTPRedirectHandler,
    OpenerDirector,
    ProxyHandler,
    Request,
    build_opener,
    proxy_bypass,
)

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 10

# Exact hostnames, or a leading dot for a subdomain suffix (".steamstatic.com").
STEAM_COVER_HOSTS: tuple[str, ...] = (".steamstatic.com", "steamcdn-a.akamaihd.net")
BANGUMI_COVER_HOSTS: tuple[str, ...] = ("lain.bgm.tv",)
VNDB_COVER_HOSTS: tuple[str, ...] = ("t.vndb.org", "s.vndb.org")
TMDB_COVER_HOSTS: tuple[str, ...] = ("image.tmdb.org",)
DLSITE_COVER_HOSTS: tuple[str, ...] = ("img.dlsite.jp",)

COVER_HOST_RULES: dict[str, tuple[str, ...]] = {
    "dlsite": DLSITE_COVER_HOSTS,
    "steam": STEAM_COVER_HOSTS,
    "bangumi": BANGUMI_COVER_HOSTS,
    "vndb": VNDB_COVER_HOSTS,
    "tmdb": TMDB_COVER_HOSTS,
}

STEAM_API_HOSTS: tuple[str, ...] = ("store.steampowered.com",)
BANGUMI_API_HOSTS: tuple[str, ...] = ("api.bgm.tv",)
VNDB_API_HOSTS: tuple[str, ...] = ("api.vndb.org",)
TMDB_API_HOSTS: tuple[str, ...] = ("api.themoviedb.org",)
DLSITE_API_HOSTS: tuple[str, ...] = ("dlsite.null-base.com",)

GITHUB_API_HOSTS: tuple[str, ...] = ("api.github.com",)
GITHUB_RELEASE_HOSTS: tuple[str, ...] = ("github.com", "api.github.com")
GITHUB_RELEASE_CDN_HOSTS: tuple[str, ...] = (
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
)
GITHUB_DOWNLOAD_HOSTS: tuple[str, ...] = ("github.com", *GITHUB_RELEASE_CDN_HOSTS)

_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_FORBIDDEN_URL_CHARS = frozenset("\\")


class UrlSafetyError(ValueError):
    """A URL violates the network safety policy."""


def host_matches(host: str, patterns: Sequence[str]) -> bool:
    """True when ``host`` equals an exact pattern or ends with a ``.suffix``."""
    for pattern in patterns:
        if pattern.startswith("."):
            if host.endswith(pattern) and len(host) > len(pattern):
                return True
        elif host == pattern:
            return True
    return False


def _validate_host(host: str) -> str:
    if not host or len(host) > 253 or host != host.strip(".") or not host.isascii():
        raise UrlSafetyError("URL host is invalid")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise UrlSafetyError("URL host must be a DNS name")
    labels = host.split(".")
    if len(labels) < 2 or any(not _HOST_LABEL_RE.fullmatch(label) for label in labels):
        raise UrlSafetyError("URL host is invalid")
    return host


def _parse_https_url(raw_url: object, *, allow_protocol_relative: bool) -> SplitResult:
    if not isinstance(raw_url, str):
        raise UrlSafetyError("URL must be a string")
    url = raw_url.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        raise UrlSafetyError("URL is empty or too long")
    if any(
        ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F or ch in _FORBIDDEN_URL_CHARS
        for ch in url
    ):
        raise UrlSafetyError("URL contains forbidden characters")
    if not url.isascii():
        raise UrlSafetyError("URL must be ASCII")
    if url.startswith("//"):
        if not allow_protocol_relative:
            raise UrlSafetyError("URL must include an explicit https:// scheme")
        url = f"https:{url}"
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise UrlSafetyError("URL is malformed") from exc
    if parts.scheme.lower() != "https":
        raise UrlSafetyError("URL must use https")
    if not parts.netloc or "@" in parts.netloc or parts.username or parts.password:
        raise UrlSafetyError("URL must not contain credentials")
    try:
        port = parts.port
    except ValueError as exc:
        raise UrlSafetyError("URL port is invalid") from exc
    if port not in (None, 443):
        raise UrlSafetyError("URL must use the default HTTPS port")
    if parts.fragment:
        raise UrlSafetyError("URL must not contain a fragment")
    host = _validate_host(parts.hostname or "")
    return SplitResult("https", host, parts.path or "/", parts.query, "")


def validate_https_url(
    raw_url: object,
    *,
    allowed_hosts: Iterable[str] | None = None,
    allow_protocol_relative: bool = False,
) -> str:
    """Return a canonical safe HTTPS URL, optionally restricted to a host allowlist."""
    canonical = urlunsplit(
        _parse_https_url(raw_url, allow_protocol_relative=allow_protocol_relative)
    )
    if allowed_hosts is not None:
        patterns = tuple(allowed_hosts)
        host = urlsplit(canonical).hostname or ""
        if not patterns or not host_matches(host, patterns):
            raise UrlSafetyError("URL host is not allowed")
    return canonical


def validate_cover_url(
    provider_id: str,
    raw_url: object,
    *,
    allowed_hosts: Iterable[str] | None = None,
    allow_protocol_relative: bool = True,
) -> str:
    """Return a canonical cover URL allowed for ``provider_id`` or raise."""
    patterns = (
        tuple(allowed_hosts) if allowed_hosts is not None else COVER_HOST_RULES.get(provider_id, ())
    )
    if not patterns:
        raise UrlSafetyError(f"Provider {provider_id!r} has no cover host allowlist")
    return validate_https_url(
        raw_url,
        allowed_hosts=patterns,
        allow_protocol_relative=allow_protocol_relative,
    )


def normalize_cover_url(
    provider_id: str,
    raw_url: object,
    *,
    allowed_hosts: Iterable[str] | None = None,
) -> str | None:
    """Best-effort cover URL sanitizer for provider responses and caches."""
    try:
        return validate_cover_url(provider_id, raw_url, allowed_hosts=allowed_hosts)
    except UrlSafetyError:
        return None


def validate_candidate_cover_url(provider_id: str, raw_url: object) -> str:
    """Validate a ``MetadataCandidate.cover_url`` (never protocol-relative)."""
    patterns = COVER_HOST_RULES.get(str(provider_id))
    return validate_https_url(
        raw_url,
        allowed_hosts=patterns,
        allow_protocol_relative=False,
    )


def ensure_public_host(host: str) -> None:
    """Reject hosts that resolve to loopback, private, link-local or reserved IPs."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UrlSafetyError("Could not resolve host") from exc
    if not infos:
        raise UrlSafetyError("Could not resolve host")
    for info in infos:
        address = str(info[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise UrlSafetyError("Host resolved to an invalid address") from exc
        if not ip.is_global or ip.is_multicast:
            raise UrlSafetyError("Host resolved to a non-public address")


def _needs_local_dns_check(safe_url: str, proxy_map: Mapping[str, str]) -> bool:
    """Whether urllib will connect directly instead of using a configured proxy.

    ``ProxyHandler`` still honours the platform / environment proxy-bypass
    list for an explicit proxy mapping.  Mirror that decision here so bypassed
    requests keep the public-DNS guard.  When an HTTPS proxy handles the
    request, the proxy resolves the target hostname instead of this process.
    """
    if not proxy_map:
        return True
    parts = urlsplit(safe_url)
    if not proxy_map.get(parts.scheme.lower(), ""):
        return True
    return bool(proxy_bypass(parts.hostname or ""))


def public_https_url_validator(
    *,
    allowed_hosts: Iterable[str] | None = None,
    resolve_host: Callable[[str], None] = ensure_public_host,
    proxy_map: Mapping[str, str] | None = None,
) -> Callable[[str], str]:
    """Build a validator for an initial HTTPS URL and every redirect target.

    Requests that will use a configured HTTPS proxy delegate target DNS
    resolution to that proxy.  Direct requests, requests for a scheme without
    a proxy, and hosts on the platform / environment proxy-bypass list still
    require locally resolved public addresses.
    """
    patterns = tuple(allowed_hosts) if allowed_hosts is not None else None
    proxies = {
        str(key).lower(): str(value)
        for key, value in (proxy_map or {}).items()
        if str(value).strip()
    }

    def validate(candidate: str) -> str:
        safe = validate_https_url(
            candidate,
            allowed_hosts=patterns,
            allow_protocol_relative=True,
        )
        if _needs_local_dns_check(safe, proxies):
            resolve_host(urlsplit(safe).hostname or "")
        return safe

    return validate


def cover_url_validator(
    provider_id: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
    resolve_host: Callable[[str], None] = ensure_public_host,
    proxy_map: Mapping[str, str] | None = None,
) -> Callable[[str], str]:
    """Build the validator used for cover downloads and redirects."""
    patterns = (
        tuple(allowed_hosts) if allowed_hosts is not None else COVER_HOST_RULES.get(provider_id, ())
    )
    if not patterns:
        raise UrlSafetyError(f"Provider {provider_id!r} has no cover host allowlist")
    return public_https_url_validator(
        allowed_hosts=patterns, resolve_host=resolve_host, proxy_map=proxy_map
    )


class _GuardedRedirectHandler(HTTPRedirectHandler):
    """Re-validate every redirect target instead of following it blindly."""

    max_redirections = MAX_REDIRECTS

    def __init__(self, validate: Callable[[str], str]) -> None:
        super().__init__()
        self._validate = validate

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        target = urljoin(req.full_url, str(newurl))
        try:
            safe = self._validate(target)
        except UrlSafetyError as exc:
            raise UrlSafetyError(f"Redirect rejected: {exc}") from None
        return super().redirect_request(req, fp, code, msg, headers, safe)


def guarded_opener(
    proxy_map: Mapping[str, str], *, validate: Callable[[str], str]
) -> OpenerDirector:
    """Build a proxy-aware opener whose redirect handler enforces ``validate``."""
    return build_opener(ProxyHandler(dict(proxy_map)), _GuardedRedirectHandler(validate))


def _open_guarded(
    validate: Callable[[str], str],
    *,
    url: str,
    headers: Mapping[str, str],
    timeout: float,
    proxy_map: Mapping[str, str],
    max_bytes: int,
    method: str,
    body: bytes | None,
) -> tuple[int, bytes]:
    safe_url = validate(url)
    opener = guarded_opener(proxy_map, validate=validate)
    request = Request(safe_url, data=body, headers=dict(headers), method=method)
    try:
        with opener.open(request, timeout=max(1.0, float(timeout))) as response:
            return int(response.status), response.read(max_bytes + 1)
    except HTTPError as exc:
        try:
            payload = exc.read(max_bytes + 1)
        except Exception:
            payload = b""
        finally:
            exc.close()
        return int(exc.code), payload


def open_public_https_url(
    *,
    url: str,
    headers: Mapping[str, str],
    timeout: float,
    proxy_map: Mapping[str, str],
    max_bytes: int,
    allowed_hosts: Iterable[str] | None = None,
    method: str = "GET",
    body: bytes | None = None,
) -> tuple[int, bytes]:
    """Fetch a public HTTPS URL, guarding direct DNS and every redirect."""
    validate = public_https_url_validator(allowed_hosts=allowed_hosts, proxy_map=proxy_map)
    return _open_guarded(
        validate,
        url=url,
        headers=headers,
        timeout=timeout,
        proxy_map=proxy_map,
        max_bytes=max_bytes,
        method=method,
        body=body,
    )


def open_cover_url(
    *,
    provider_id: str,
    url: str,
    headers: Mapping[str, str],
    timeout: float,
    proxy_map: Mapping[str, str],
    max_bytes: int,
    allowed_hosts: Iterable[str] | None = None,
) -> tuple[int, bytes]:
    """GET an allowlisted HTTPS cover URL, guarding direct DNS and every redirect."""
    validate = cover_url_validator(provider_id, allowed_hosts=allowed_hosts, proxy_map=proxy_map)
    return _open_guarded(
        validate,
        url=url,
        headers=headers,
        timeout=timeout,
        proxy_map=proxy_map,
        max_bytes=max_bytes,
        method="GET",
        body=None,
    )
