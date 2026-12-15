"""DLsite's own product API client and mapping used for new library items.

The request shape mirrors Mysterken/DLsiteMetadata v1.17 (MIT): the JSON
endpoint DLsite's frontend calls at ``/api/product/{site}/fetchProduct/{id}``.
Only public product metadata is read. No account credentials are accepted or
sent; the short-lived ``locale`` / ``loginchecked`` cookies only carry the
requested locale and the site's age-acknowledgement flag.
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .models import METADATA_FIELD_MAX_LENGTHS, MetadataCandidate
from .providers import dlsite_product_url, extract_rj_codes

logger = logging.getLogger(__name__)

DLSITE_CATEGORIES = frozenset({"games", "anime", "voice"})
DLSITE_LOCALE = "ja_JP"
DLSITE_MIN_INTERVAL_SECONDS = 10.0
DLSITE_API_BASE = "https://www.dlsite.com/"
DLSITE_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_JST = timezone(timedelta(hours=9))
_RJ_ONLY_RE = re.compile(r"^RJ\d{6,8}$")
_SITE_RE = re.compile(r"^[a-z][a-z0-9-]*$")


class DlsiteFetchError(RuntimeError):
    """A DLsite product could not be fetched or parsed."""

    code = "fetch_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class DlsiteUnavailable(DlsiteFetchError):
    """The product is removed, unknown, or region-restricted."""

    code = "unavailable"


class DlsiteRateLimited(DlsiteFetchError):
    """DLsite answered 403/429; callers should stop the whole queue."""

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
    """The subset of a DLsite product response stored by this application."""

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


# --------------------------------------------------------------------------- HTML/text helpers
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


def _dict_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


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
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=_JST).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _creator_names(data: Mapping[str, Any], role: str) -> list[str]:
    names: list[str] = []
    for group in _dict_items(data.get("creators")):
        if _text(_child(group, "role")) != role:
            continue
        for creator in _dict_items(_child(group, "creators")):
            name = _text(_child(creator, "name"))
            if name and name not in names:
                names.append(name)
    return names


def _genre_names(data: Mapping[str, Any]) -> tuple[str, ...]:
    names: list[str] = []
    for genre in _dict_items(data.get("genres")):
        name = _text(_child(genre, "genre_name"))
        if name and name not in names:
            names.append(name)
    return tuple(names)


def _build_description(data: Mapping[str, Any]) -> str | None:
    parts: list[str] = []
    for block in _dict_items(data.get("introductions")):
        title = _text(_child(block, "title"))
        block_type = _text(_child(block, "type"))
        body = _dict_items(_child(block, "body"))
        block_lines: list[str] = []
        if title:
            block_lines.append(title)
        if block_type == "track_list":
            for track in body:
                name = _text(_child(track, "name"))
                if not name:
                    continue
                duration = _text(_child(track, "duration"))
                block_lines.append(f"- {name} ({duration})" if duration else f"- {name}")
        else:
            for item in body:
                raw_intro = _string(_child(item, "intro"))
                if not raw_intro:
                    continue
                text = _normalize_plain_text(_html_to_text(raw_intro))
                if text:
                    block_lines.extend(text.split("\n"))
        if block_lines:
            parts.append("\n".join(block_lines).strip())
    description = _normalize_plain_text("\n\n".join(parts))
    if not description:
        for key in ("description", "short_introduction"):
            raw = _string(data.get(key))
            if raw:
                description = _normalize_plain_text(_html_to_text(raw))
                if description:
                    break
    return _clamp(description or None, METADATA_FIELD_MAX_LENGTHS["description"])


def map_product(data: Mapping[str, Any], *, requested_id: str) -> DlsiteWork:
    """Map one DLsite ``data`` object, rejecting a mismatched product id."""
    product_id = (_text(data.get("product_id")) or "").upper()
    requested = requested_id.strip().upper()
    if not product_id or product_id != requested:
        raise DlsiteFetchError(
            f"DLsite returned product {product_id or '?'} for requested {requested}"
        )
    title = _text(data.get("work_name")) or _text(data.get("title"))
    if not title:
        raise DlsiteFetchError("DLsite product has no title")
    maker = _child(data, "maker")
    creator = _text(_child(maker, "maker_name"))
    if creator is None:
        authors = _creator_names(data, "created_by")
        creator = " / ".join(authors) if authors else None
    work_type = _text(_child(_child(data, "work_type"), "work_type_name"))
    source_url = _absolute_url(_text(data.get("url"))) or dlsite_product_url(product_id)
    image_main = _child(data, "image_main")
    cover_url = _absolute_url(
        _text(_child(image_main, "original_url")) or _text(_child(image_main, "resized_url"))
    )
    return DlsiteWork(
        product_id=product_id,
        title=_clamp(title, METADATA_FIELD_MAX_LENGTHS["title"]) or title,
        creator=_clamp(creator, METADATA_FIELD_MAX_LENGTHS["creator"]),
        release_date=_format_release_date(data.get("release_date")),
        description=_build_description(data),
        genres=_genre_names(data),
        cover_url=cover_url,
        source_url=source_url,
        work_type=work_type,
        site_id=_text(data.get("site_id")),
    )


# --------------------------------------------------------------------------- HTTP client
HttpGet = Callable[[str, Mapping[str, str]], tuple[int, bytes]]


class DlsiteOnlineClient:
    """Small synchronous client for DLsite's product API (one request at a time)."""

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
    ) -> None:
        self._locale = locale
        self._min_interval = max(0.0, float(min_interval))
        self._timeout = max(1.0, float(timeout))
        self._user_agent = user_agent
        self._http_get = http_get or self._default_http_get
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    @property
    def locale(self) -> str:
        return self._locale

    def _headers(self, *, accept: str) -> dict[str, str]:
        return {
            "User-Agent": self._user_agent,
            "Accept": accept,
            # Same two non-account flags the Playnite plugin uses. No login/session cookies.
            "Cookie": f"locale={self._locale}; loginchecked=1",
        }

    def _default_http_get(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        request = Request(url, headers=dict(headers), method="GET")
        try:
            with urlopen(request, timeout=self._timeout) as response:
                return int(response.status), response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            try:
                body = exc.read(MAX_RESPONSE_BYTES + 1)
            except Exception:
                body = b""
            return int(exc.code), body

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

    def _get(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        try:
            return self._http_get(url, headers)
        except DlsiteFetchError:
            raise
        except Exception as exc:
            raise DlsiteFetchError(f"DLsite request failed: {exc}") from exc

    @staticmethod
    def _parse_json(body: bytes) -> dict[str, Any] | None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def fetch_work(
        self, product_id: str, *, cancel_event: threading.Event | None = None
    ) -> DlsiteWork:
        code = product_id.strip().upper()
        if not _RJ_ONLY_RE.fullmatch(code):
            raise DlsiteFetchError(f"Not an RJ product id: {product_id}")
        site = "maniax"
        headers = self._headers(accept="application/json, text/plain, */*")
        for attempt in range(2):
            self._wait_turn(cancel_event)
            query = urlencode({"product_id": code, "product_type": "work", "locale": self._locale})
            url = f"{DLSITE_API_BASE}api/product/{site}/fetchProduct/{code}?{query}"
            status, body = self._get(url, headers)
            if status in (403, 429):
                raise DlsiteRateLimited(
                    f"DLsite answered HTTP {status}",
                    code="blocked" if status == 403 else "rate_limited",
                )
            if len(body) > MAX_RESPONSE_BYTES:
                raise DlsiteFetchError("DLsite response is too large")
            payload = self._parse_json(body)
            if payload is None:
                if status == 404:
                    raise DlsiteUnavailable("DLsite product was not found")
                raise DlsiteFetchError(f"DLsite answered HTTP {status} without JSON")
            if status not in (200, 404):
                raise DlsiteFetchError(f"DLsite answered HTTP {status}")
            meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
            try:
                meta_code = int(meta.get("code") or 0)
            except (TypeError, ValueError):
                meta_code = 0
            restriction = meta.get("restriction")
            if isinstance(restriction, dict) and restriction.get("hiddenByCountry") is True:
                raise DlsiteUnavailable("DLsite product is restricted in this region")
            if meta_code == 404:
                detail = _text(meta.get("errorDetail")) or _text(meta.get("errorType"))
                raise DlsiteUnavailable(detail or "DLsite product was not found")
            if meta_code == 400:
                correct = meta.get("correct")
                correct_site = _text(_child(correct, "site_id"))
                if (
                    attempt == 0
                    and correct_site
                    and correct_site != site
                    and _SITE_RE.fullmatch(correct_site)
                ):
                    logger.info("%s belongs to DLsite site %s, not %s", code, correct_site, site)
                    site = correct_site
                    continue
                raise DlsiteFetchError("DLsite rejected the product site")
            if meta_code != 200:
                detail = _text(meta.get("errorType")) or _text(meta.get("errorDetail")) or ""
                raise DlsiteFetchError(f"DLsite answered code {meta_code}: {detail}".strip())
            data = payload.get("data")
            if not isinstance(data, dict):
                raise DlsiteFetchError("DLsite product API returned no data")
            return map_product(data, requested_id=code)
        raise DlsiteFetchError("DLsite kept redirecting to another site")

    def download_cover(self, url: str, *, cancel_event: threading.Event | None = None) -> bytes:
        if cancel_event is not None and cancel_event.is_set():
            raise DlsiteCancelled("metadata lookup cancelled")
        cover_url = _absolute_url(url)
        if cover_url is None:
            raise DlsiteFetchError("Invalid DLsite cover URL")
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "image/*,*/*;q=0.8",
            "Referer": "https://www.dlsite.com/",
        }
        status, body = self._get(cover_url, headers)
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
