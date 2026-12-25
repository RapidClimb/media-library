"""DLsite metadata through the public read-only dlsite.null-base.com API.

The former direct-DLsite ``fetchProduct`` route was replaced because the local
DLsite connection was refused / timed out. Requests to the public API use a
browser-like User-Agent and no account cookies. The client reads the current
proxy configuration for every HTTP request (system proxy or an explicit
override), and cover images still come from the DLsite image CDN through the
same proxy-aware opener.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.request import getproxies

from ..settings import PROXY_MODES, normalize_proxy_url
from .models import METADATA_FIELD_MAX_LENGTHS, MetadataCandidate
from .providers import dlsite_product_url, extract_rj_codes
from .url_safety import (
    DLSITE_API_HOSTS,
    DLSITE_COVER_HOSTS,
    UrlSafetyError,
    normalize_cover_url,
    open_cover_url,
    open_public_https_url,
    validate_cover_url,
)

logger = logging.getLogger(__name__)

DLSITE_CATEGORIES = frozenset({"games", "anime", "voice"})
DLSITE_LOCALE = "ja_JP"
DLSITE_MIN_INTERVAL_SECONDS = 10.0
DLSITE_PUBLIC_API_BASE = "https://dlsite.null-base.com"
DLSITE_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_JST = timezone(timedelta(hours=9))
_RJ_ONLY_RE = re.compile(r"^RJ\d{6,8}$")


class DlsiteFetchError(RuntimeError):
    """DLsite metadata could not be fetched or parsed."""

    code = "fetch_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class DlsiteUnavailable(DlsiteFetchError):
    """The work is unknown or not available on the public metadata API."""

    code = "unavailable"


class DlsiteRateLimited(DlsiteFetchError):
    """The API answered 403/429; callers should stop the whole queue."""

    code = "rate_limited"


class DlsiteCancelled(DlsiteFetchError):
    """The metadata sync worker was cancelled while waiting."""

    code = "cancelled"


def extract_item_rj_code(title: str, name: str) -> str | None:
    """Return the single RJ code in an item's title/name, or None if ambiguous."""
    codes = extract_rj_codes(f"{title}\n{name}")
    return codes[0] if len(codes) == 1 else None


@dataclass(frozen=True, slots=True)
class DlsiteWork:
    """The subset of a public DLsite work response stored by this application."""

    product_id: str
    title: str
    creator: str | None
    release_date: str | None
    description: str | None
    genres: tuple[str, ...]
    cover_url: str | None
    source_url: str | None
    work_type: str | None = None
    site_id: str | None = None

    def to_candidate(self) -> MetadataCandidate:
        return MetadataCandidate(
            provider_id="dlsite",
            provider_item_id=self.product_id,
            confidence=100,
            reason="dlsite_product_api",
            title=self.title,
            creator=self.creator,
            release_date=self.release_date,
            description=self.description,
            source_url=self.source_url,
        )

    def to_payload(self) -> dict[str, Any]:
        """Store a normalized work in the metadata cache."""
        return {
            "product_id": self.product_id,
            "title": self.title,
            "creator": self.creator,
            "release_date": self.release_date,
            "description": self.description,
            "genres": list(self.genres),
            "cover_url": self.cover_url,
            "source_url": self.source_url,
            "work_type": self.work_type,
            "site_id": self.site_id,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> DlsiteWork:
        """Restore a normalized work previously written by ``to_payload``."""
        product_id = (_text(payload.get("product_id")) or "").upper()
        title = _text(payload.get("title"))
        if not product_id or not title:
            raise DlsiteFetchError("Cached DLsite work has no product id or title")
        return cls(
            product_id=product_id,
            title=title,
            creator=_text(payload.get("creator")),
            release_date=_text(payload.get("release_date")),
            description=_text(payload.get("description")),
            genres=_genre_names(payload.get("genres")),
            cover_url=normalize_cover_url("dlsite", payload.get("cover_url")),
            source_url=_text(payload.get("source_url")),
            work_type=_text(payload.get("work_type")),
            site_id=_text(payload.get("site_id")),
        )


# --------------------------------------------------------------------------- text helpers
class _HtmlTextExtractor(HTMLParser):
    _BLOCK_TAGS = frozenset(
        {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "ul", "ol"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        del attrs
        if tag == "br":
            self._parts.append("\n")
        elif tag == "li":
            self._parts.append("\n- ")
        elif tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def _html_to_text(fragment: str) -> str:
    parser = _HtmlTextExtractor()
    try:
        parser.feed(fragment)
        parser.close()
    except Exception:  # pragma: no cover - malformed descriptions are rare
        return fragment
    return parser.text()


def _normalize_plain_text(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    result: list[str] = []
    previous_blank = False
    for line in lines:
        if line:
            result.append(line)
            previous_blank = False
        elif result and not previous_blank:
            result.append("")
            previous_blank = True
    return "\n".join(result).strip()


def _clamp(text: str | None, maximum: int) -> str | None:
    if not text:
        return None
    if len(text) <= maximum:
        return text
    return text[:maximum].rstrip()


def _string(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value
    elif isinstance(value, (int, float)):
        text = str(value)
    else:
        return None
    return text.strip() or None


def _text(value: Any) -> str | None:
    text = _string(value)
    if text is None:
        return None
    return html.unescape(text).strip() or None


def _child(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, Mapping) else None


def _absolute_url(value: str | None) -> str | None:
    if not value:
        return None
    url = value.strip()
    if url.startswith("//"):
        return f"https:{url}"
    if url.casefold().startswith(("http://", "https://")):
        return url
    return None


# --------------------------------------------------------------------------- mapping
def _format_release_date(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(int(value), tz=_JST).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        return text


def _genre_names(value: Any) -> tuple[str, ...]:
    names: list[str] = []
    if not isinstance(value, list):
        return ()
    for entry in value:
        name = _text(entry)
        if name and name not in names:
            names.append(name)
    return tuple(names)


def _description(value: Any) -> str | None:
    raw = _string(value)
    if raw is None:
        return None
    text = _normalize_plain_text(_html_to_text(raw))
    return _clamp(text or None, METADATA_FIELD_MAX_LENGTHS["description"])


def map_product(data: Mapping[str, Any], *, requested_id: str) -> DlsiteWork:
    """Map one public-API work object, rejecting a mismatched product id."""
    product_id = (_text(data.get("id")) or "").upper()
    requested = requested_id.strip().upper()
    if not product_id or product_id != requested:
        raise DlsiteFetchError(
            f"DLsite returned product {product_id or '?'} for requested {requested}"
        )
    title = _text(data.get("title"))
    if not title:
        raise DlsiteFetchError("DLsite work has no title")
    circle = _child(data, "circle")
    images = _child(data, "images")
    return DlsiteWork(
        product_id=product_id,
        title=_clamp(title, METADATA_FIELD_MAX_LENGTHS["title"]) or title,
        creator=_clamp(_text(_child(circle, "name")), METADATA_FIELD_MAX_LENGTHS["creator"]),
        release_date=_format_release_date(data.get("releaseDate")),
        description=_description(data.get("description")),
        genres=_genre_names(data.get("genres")),
        cover_url=normalize_cover_url("dlsite", _child(images, "main")),
        source_url=_absolute_url(_text(data.get("url"))) or dlsite_product_url(product_id),
        work_type=_text(data.get("workType")),
    )


# --------------------------------------------------------------------------- HTTP client
HttpGet = Callable[[str, Mapping[str, str]], tuple[int, bytes]]


class DlsiteOnlineClient:
    """Synchronous public-metadata client with proxy-aware HTTP requests."""

    def __init__(
        self,
        *,
        locale: str = DLSITE_LOCALE,
        min_interval: float = DLSITE_MIN_INTERVAL_SECONDS,
        timeout: float = 20.0,
        user_agent: str = DLSITE_USER_AGENT,
        http_get: HttpGet | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        proxy: str | None = None,
        proxy_mode: str = "system",
        proxy_url: str = "",
    ) -> None:
        self._locale = locale
        self._min_interval = max(0.0, float(min_interval))
        self._timeout = max(1.0, float(timeout))
        self._user_agent = user_agent
        self._http_get = http_get or self._default_http_get
        self._cover_http_get = self._default_cover_get if http_get is None else http_get
        self._sleep = sleep
        self._clock = clock
        self._proxy = proxy
        self._proxy_mode = proxy_mode if proxy_mode in PROXY_MODES else "system"
        self._proxy_url = proxy_url.strip()
        if self._proxy_mode == "custom" and self._proxy_url:
            try:
                self._proxy_url = normalize_proxy_url(self._proxy_url)
            except ValueError:
                self._proxy_mode = "system"
                self._proxy_url = ""
        elif self._proxy_mode == "custom":
            self._proxy_mode = "system"
        self._last_request_at: float | None = None

    @property
    def locale(self) -> str:
        return self._locale

    def set_proxy(self, proxy_mode: str, proxy_url: str = "") -> None:
        """Apply a saved proxy mode without rebuilding the client."""
        if proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {proxy_mode}")
        raw_url = proxy_url.strip()
        if proxy_mode == "custom":
            if not raw_url:
                raise ValueError("Custom proxy mode needs a proxy URL")
            normalized = normalize_proxy_url(raw_url)
        else:
            normalized = normalize_proxy_url(raw_url) if raw_url else ""
        self._proxy = None
        self._proxy_mode = proxy_mode
        self._proxy_url = normalized

    def _proxy_map(self) -> dict[str, str]:
        """Resolve proxies for each request so freshly enabled system proxies work."""
        if self._proxy is not None:
            configured = self._proxy.strip()
            if configured and configured.casefold() not in {"system", "none", "direct", "off"}:
                try:
                    url = normalize_proxy_url(configured)
                except ValueError:
                    return {}
                return {"http": url, "https": url}
            if configured.casefold() in {"none", "direct", "off"}:
                return {}
        env_proxy = os.environ.get("MEDIA_LIBRARY_METADATA_PROXY", "").strip()
        if env_proxy:
            if env_proxy.casefold() in {"none", "direct", "off"}:
                return {}
            try:
                url = normalize_proxy_url(env_proxy)
            except ValueError:
                return {}
            return {"http": url, "https": url}
        if self._proxy_mode == "none":
            return {}
        if self._proxy_mode == "custom":
            try:
                url = normalize_proxy_url(self._proxy_url)
            except ValueError:
                return {}
            return {"http": url, "https": url}
        raw = getproxies()
        return {key: str(value) for key, value in raw.items() if key in {"http", "https"} and value}

    def _headers(self, *, accept: str) -> dict[str, str]:
        return {
            "User-Agent": self._user_agent,
            "Accept": accept,
            "Accept-Language": "ja-JP,ja;q=0.9",
        }

    def _default_http_get(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        return open_public_https_url(
            url=url,
            headers=headers,
            timeout=self._timeout,
            proxy_map=self._proxy_map(),
            max_bytes=MAX_RESPONSE_BYTES,
            allowed_hosts=DLSITE_API_HOSTS,
        )

    def _default_cover_get(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        return open_cover_url(
            provider_id="dlsite",
            url=url,
            headers=headers,
            timeout=self._timeout,
            proxy_map=self._proxy_map(),
            max_bytes=MAX_RESPONSE_BYTES,
            allowed_hosts=DLSITE_COVER_HOSTS,
        )

    def _wait_turn(self, cancel_event: threading.Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DlsiteCancelled("metadata lookup cancelled")
        if self._min_interval > 0 and self._last_request_at is not None:
            remaining = self._min_interval - (self._clock() - self._last_request_at)
            if remaining > 0:
                if cancel_event is not None:
                    if cancel_event.wait(remaining):
                        raise DlsiteCancelled("metadata lookup cancelled")
                else:
                    self._sleep(remaining)
        self._last_request_at = self._clock()

    def _get(
        self,
        url: str,
        headers: Mapping[str, str],
        *,
        getter: HttpGet | None = None,
    ) -> tuple[int, bytes]:
        try:
            return (getter or self._http_get)(url, headers)
        except DlsiteFetchError:
            raise
        except UrlSafetyError as exc:
            raise DlsiteFetchError(f"DLsite request blocked: {exc}") from None
        except Exception as exc:
            raise DlsiteFetchError(f"DLsite request failed: {exc}") from exc

    @staticmethod
    def _parse_json(body: bytes) -> dict[str, Any] | None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def check_connection(self) -> tuple[bool, str]:
        """Probe the metadata API once with the current proxy settings."""
        url = f"{DLSITE_PUBLIC_API_BASE}/v1/works/RJ01123467"
        headers = self._headers(accept="application/json")
        try:
            status, body = self._get(url, headers)
        except DlsiteFetchError as exc:
            return False, str(exc)
        del body
        if status in (200, 404):
            return True, f"HTTP {status}"
        if status == 429:
            return False, "HTTP 429 (rate limited)"
        return False, f"HTTP {status}"

    def fetch_work(
        self, product_id: str, *, cancel_event: threading.Event | None = None
    ) -> DlsiteWork:
        code = product_id.strip().upper()
        if not _RJ_ONLY_RE.fullmatch(code):
            raise DlsiteFetchError(f"Not an RJ product id: {product_id}")
        headers = self._headers(accept="application/json")
        last_status = 404
        # Default RJ lookup is the maniax site; all-ages works may live under home.
        for site in (None, "home"):
            self._wait_turn(cancel_event)
            url = f"{DLSITE_PUBLIC_API_BASE}/v1/works/{code}"
            if site is not None:
                url += f"?site={site}"
            status, body = self._get(url, headers)
            last_status = status
            if status == 404:
                continue
            if status in (403, 429):
                raise DlsiteRateLimited(
                    f"DLsite metadata API answered HTTP {status}",
                    code="blocked" if status == 403 else "rate_limited",
                )
            if status != 200:
                raise DlsiteFetchError(f"DLsite metadata API answered HTTP {status}")
            if len(body) > MAX_RESPONSE_BYTES:
                raise DlsiteFetchError("DLsite metadata response is too large")
            payload = self._parse_json(body)
            if payload is None:
                raise DlsiteFetchError("DLsite metadata API returned invalid JSON")
            return map_product(payload, requested_id=code)
        if last_status == 404:
            raise DlsiteUnavailable("DLsite work was not found")
        raise DlsiteFetchError(f"DLsite metadata API answered HTTP {last_status}")

    def download_cover(self, url: str, *, cancel_event: threading.Event | None = None) -> bytes:
        if cancel_event is not None and cancel_event.is_set():
            raise DlsiteCancelled("metadata lookup cancelled")
        try:
            cover_url = validate_cover_url(
                "dlsite",
                url,
                allowed_hosts=DLSITE_COVER_HOSTS,
                allow_protocol_relative=True,
            )
        except UrlSafetyError:
            raise DlsiteFetchError("Invalid DLsite cover URL") from None
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "image/*,*/*;q=0.8",
            "Referer": "https://www.dlsite.com/",
        }
        status, body = self._get(cover_url, headers, getter=self._cover_http_get)
        if status == 404:
            raise DlsiteUnavailable("DLsite cover was not found")
        if status in (403, 429):
            raise DlsiteRateLimited(
                f"DLsite image CDN answered HTTP {status}",
                code="blocked" if status == 403 else "rate_limited",
            )
        if status != 200:
            raise DlsiteFetchError(f"DLsite image CDN answered HTTP {status}")
        if not body or len(body) > MAX_RESPONSE_BYTES:
            raise DlsiteFetchError("DLsite cover is missing or too large")
        return body
