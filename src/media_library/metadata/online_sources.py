"""Keyless public metadata sources: Steam, Bangumi and VNDB (TMDB optional).

All providers return candidates only. They never bind, write the database,
or touch media files. Network access happens only when the metadata dialog's
explicit source search runs in a background thread; the provider never calls
out during application start or during automatic scan/online DLsite fetch.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping
from difflib import SequenceMatcher
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import ProxyHandler, Request, build_opener, getproxies

from .. import __version__
from ..settings import PROXY_MODES, normalize_proxy_url
from .models import METADATA_FIELD_MAX_LENGTHS, MetadataCandidate, MetadataQuery

logger = logging.getLogger(__name__)

USER_AGENT = (
    f"MediaLibrary/{__version__} metadata matcher (+https://github.com/RapidClimb/media-library)"
)
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 12.0
DEFAULT_CACHE_TTL_SECONDS = 900.0

HttpRequest = Callable[[str, str, Mapping[str, str], bytes | None], tuple[int, bytes]]


class SourceFetchError(RuntimeError):
    """A public metadata source could not be reached or returned bad data."""


def _normalize(text: str) -> str:
    value = unicodedata.normalize("NFKC", text or "").casefold()
    return re.sub(r"[^\w\u3040-\u30ff\u4e00-\u9fff]", "", value)


def name_confidence(query_title: str, candidate_title: str) -> int:
    """Return a transparent 0–100 name match score used for candidate ordering."""
    left, right = _normalize(query_title), _normalize(candidate_title)
    if not left or not right:
        return 40
    if left == right:
        return 92
    if left in right or right in left:
        return 80
    ratio = SequenceMatcher(None, left, right).ratio()
    return max(20, min(75, int(25 + ratio * 55)))


def _clean_text(value: object, *, maximum: int = 6000) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:maximum] if text else None


def _strip_html(value: object) -> str | None:
    if value is None:
        return None
    raw = html.unescape(str(value))
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</p\s*>", "\n\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"[ \t]+", " ", raw)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text or None


def _field_value(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        inner = value.get("v") or value.get("value") or value.get("name")
        return str(inner).strip() if inner is not None else ""
    if isinstance(value, list):
        return " / ".join(filter(None, (_field_value(item) for item in value)))
    return ""


def _first(value: object) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    return str(value) if value is not None else ""


class OnlineMetadataProvider:
    """Shared rate-limited, proxy-aware, per-session-cached HTTP behaviour."""

    provider_id = ""
    display_name = ""
    configured = True
    online_lookup_enabled = True
    identify_only = False
    min_interval_seconds = 0.9

    def __init__(
        self,
        *,
        settings_supplier: Callable[[], Any] | None = None,
        http_request: HttpRequest | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        min_interval: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        self._settings_supplier = settings_supplier
        self._http_request = http_request or self._default_http_request
        self._timeout = max(1.0, float(timeout))
        self._min_interval = (
            self.min_interval_seconds if min_interval is None else max(0.0, float(min_interval))
        )
        self._clock = clock
        self._sleep = sleep
        self._cache_ttl = max(0.0, float(cache_ttl_seconds))
        self._last_request_at: float | None = None
        self._cache: dict[str, tuple[float, tuple[MetadataCandidate, ...]]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ HTTP
    def _proxy_map(self) -> dict[str, str]:
        mode, url = "system", ""
        supplier = self._settings_supplier
        if supplier is not None:
            try:
                settings = supplier()
                mode = str(getattr(settings, "proxy_mode", "system"))
                url = str(getattr(settings, "proxy_url", "") or "")
            except Exception:
                logger.debug("Could not read proxy settings for %s", self.provider_id)
        env_proxy = os.environ.get("MEDIA_LIBRARY_METADATA_PROXY", "").strip()
        if env_proxy:
            if env_proxy.casefold() in {"none", "direct", "off"}:
                return {}
            try:
                proxy = normalize_proxy_url(env_proxy)
            except ValueError:
                proxy = env_proxy
            return {"http": proxy, "https": proxy}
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
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        opener = build_opener(ProxyHandler(self._proxy_map()))
        request = Request(url, data=body, headers=dict(headers), method=method)
        try:
            with opener.open(request, timeout=self._timeout) as response:
                return int(response.status), response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            try:
                payload = exc.read(MAX_RESPONSE_BYTES + 1)
            except Exception:
                payload = b""
            return int(exc.code), payload

    def _wait_turn(self) -> None:
        if self._min_interval <= 0:
            return
        now = self._clock()
        if self._last_request_at is not None:
            remaining = self._min_interval - (now - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at = self._clock()

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
    ) -> Any:
        if params:
            separator = "&" if "?" in url else "?"
            url = url + separator + urlencode(params)
        request_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        if headers:
            request_headers.update(headers)
        payload: bytes | None = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        with self._lock:
            self._wait_turn()
            try:
                status, raw = self._http_request(method, url, request_headers, payload)
            except SourceFetchError:
                raise
            except Exception as exc:
                raise SourceFetchError(f"{self.display_name}: network error: {exc}") from exc
        if status == 429:
            raise SourceFetchError(f"{self.display_name}: HTTP 429 rate limited")
        if status < 200 or status >= 300:
            raise SourceFetchError(f"{self.display_name}: HTTP {status}")
        if len(raw) > MAX_RESPONSE_BYTES:
            raise SourceFetchError(f"{self.display_name}: response is too large")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SourceFetchError(f"{self.display_name}: invalid JSON response") from exc

    # ------------------------------------------------------------------ cache + candidates
    def _cached_search(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        key = f"{_normalize(term)}|{query.category}|{query.language}"
        now = self._clock()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and cached[0] > now:
                return list(cached[1])
        results = self._search_source(term, query)
        with self._lock:
            if len(self._cache) >= 128:
                self._cache.clear()
            self._cache[key] = (now + self._cache_ttl, tuple(results))
        return results

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        raise NotImplementedError

    def _query_term(self, query: MetadataQuery) -> str:
        return query.text.strip() or query.item_title.strip() or query.item_name.strip()

    def find_candidates(self, query: MetadataQuery) -> list[MetadataCandidate]:
        term = self._query_term(query)
        if not term or not self.configured:
            return []
        return self._cached_search(term, query)

    def _candidate(
        self,
        *,
        item_id: str,
        confidence: int,
        reason: str,
        source_url: str,
        title: str | None,
        original_title: str | None = None,
        creator: str | None = None,
        release_date: str | None = None,
        description: str | None = None,
    ) -> MetadataCandidate:
        return MetadataCandidate(
            provider_id=self.provider_id,
            provider_item_id=str(item_id),
            confidence=max(0, min(100, int(confidence))),
            reason=reason,
            source_url=source_url,
            title=_clean_text(title, maximum=METADATA_FIELD_MAX_LENGTHS["title"]),
            original_title=_clean_text(
                original_title, maximum=METADATA_FIELD_MAX_LENGTHS["original_title"]
            ),
            creator=_clean_text(creator, maximum=METADATA_FIELD_MAX_LENGTHS["creator"]),
            release_date=_clean_text(
                release_date, maximum=METADATA_FIELD_MAX_LENGTHS["release_date"]
            ),
            description=_clean_text(description, maximum=METADATA_FIELD_MAX_LENGTHS["description"]),
        )


class SteamProvider(OnlineMetadataProvider):
    provider_id = "steam"
    display_name = "Steam"
    min_interval_seconds = 0.8

    @staticmethod
    def _locale(query: MetadataQuery) -> str:
        return "english" if query.language.casefold().startswith("en") else "schinese"

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        locale = self._locale(query)
        search = self._request_json(
            "GET",
            "https://store.steampowered.com/api/storesearch/",
            params={"term": term, "l": locale, "cc": "CN"},
        )
        if not isinstance(search, Mapping):
            return []
        items = search.get("items") or []
        results: list[MetadataCandidate] = []
        if not isinstance(items, list):
            return []
        for raw_item in items[:4]:
            if not isinstance(raw_item, Mapping):
                continue
            app_id = raw_item.get("id")
            if app_id is None:
                continue
            details = self._request_json(
                "GET",
                "https://store.steampowered.com/api/appdetails",
                params={"appids": str(app_id), "l": locale, "cc": "CN"},
            )
            block = details.get(str(app_id)) if isinstance(details, Mapping) else None
            if not isinstance(block, Mapping) or not block.get("success"):
                continue
            data = block.get("data")
            if not isinstance(data, Mapping) or not data.get("name"):
                continue
            developers = [str(value) for value in (data.get("developers") or []) if value]
            publishers = [str(value) for value in (data.get("publishers") or []) if value]
            creator = " / ".join(dict.fromkeys(developers or publishers)) or None
            release = (
                data.get("release_date") if isinstance(data.get("release_date"), Mapping) else {}
            )
            description = _strip_html(data.get("about_the_game")) or _strip_html(
                data.get("short_description")
            )
            query_title = query.text.strip() or query.item_title or query.item_name
            results.append(
                self._candidate(
                    item_id=str(app_id),
                    confidence=name_confidence(query_title, str(data["name"])),
                    reason="steam_name_match",
                    source_url=f"https://store.steampowered.com/app/{app_id}/",
                    title=str(data["name"]),
                    creator=creator,
                    release_date=str(release.get("date") or "") or None,
                    description=description,
                )
            )
        return results


class BangumiProvider(OnlineMetadataProvider):
    provider_id = "bangumi"
    display_name = "Bangumi"
    min_interval_seconds = 0.9

    @staticmethod
    def _subject_type(category: str) -> int:
        return {"anime": 2, "videos": 6, "video": 6, "voice": 3, "games": 4, "game": 4}.get(
            category.casefold(), 4
        )

    @staticmethod
    def _creator(infobox: object) -> str | None:
        if not isinstance(infobox, list):
            return None
        values: dict[str, str] = {}
        for entry in infobox:
            if not isinstance(entry, Mapping):
                continue
            key = str(entry.get("key", "")).strip()
            value = _field_value(entry.get("value"))
            if key and value:
                values[key] = value
        priority = (
            "开发",
            "开发商",
            "游戏开发商",
            "动画制作",
            "制作",
            "原作",
            "作者",
            "社团",
            "出版社",
        )
        found = [values[key] for key in priority if key in values]
        if not found:
            for key, value in values.items():
                if key.casefold() in {"developer", "developer(s)", "studio", "author", "brand"}:
                    found.append(value)
        return " / ".join(dict.fromkeys(found))[:300] or None

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        search = self._request_json(
            "GET",
            "https://api.bgm.tv/search/subject/"
            + quote(term, safe="")
            + "?"
            + urlencode(
                {
                    "type": self._subject_type(query.category),
                    "responseGroup": "large",
                    "max_results": 4,
                }
            ),
        )
        if not isinstance(search, Mapping):
            return []
        entries = search.get("list") or search.get("results") or []
        if not isinstance(entries, list):
            return []
        results: list[MetadataCandidate] = []
        for entry in entries[:4]:
            if not isinstance(entry, Mapping) or entry.get("id") is None:
                continue
            subject_id = str(entry["id"])
            detail: Mapping[str, Any] = entry
            try:
                fetched = self._request_json("GET", f"https://api.bgm.tv/v0/subjects/{subject_id}")
                if isinstance(fetched, Mapping):
                    detail = {**entry, **fetched}
            except SourceFetchError:
                logger.info("Bangumi detail fetch failed; using search result %s", subject_id)
            name = str(detail.get("name") or entry.get("name") or "")
            name_cn = str(detail.get("name_cn") or entry.get("name_cn") or "")
            title = name_cn or name
            if not title:
                continue
            query_title = query.text.strip() or query.item_title or query.item_name
            original_title = name if name_cn and name != name_cn else None
            confidence = name_confidence(query_title, title)
            if original_title:
                confidence = max(confidence, name_confidence(query_title, original_title))
            results.append(
                self._candidate(
                    item_id=subject_id,
                    confidence=confidence,
                    reason="bangumi_name_match",
                    source_url=f"https://bgm.tv/subject/{subject_id}",
                    title=title,
                    original_title=original_title,
                    creator=self._creator(detail.get("infobox")),
                    release_date=str(detail.get("date") or entry.get("air_date") or "") or None,
                    description=str(detail.get("summary") or entry.get("summary") or "") or None,
                )
            )
        return results


class VndbProvider(OnlineMetadataProvider):
    provider_id = "vndb"
    display_name = "VNDB"
    min_interval_seconds = 0.9

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        payload = self._request_json(
            "POST",
            "https://api.vndb.org/kana/vn",
            body={
                "filters": ["search", "=", term],
                "fields": (
                    "id,title,alttitle,released,description,developers.name,developers.original"
                ),
                "results": 4,
                "sort": "searchrank",
            },
        )
        if not isinstance(payload, Mapping):
            return []
        entries = payload.get("results") or []
        if not isinstance(entries, list):
            return []
        results: list[MetadataCandidate] = []
        for entry in entries[:4]:
            if not isinstance(entry, Mapping) or not entry.get("id"):
                continue
            title = str(entry.get("title") or "")
            if not title:
                continue
            developers = entry.get("developers") or []
            creator = " / ".join(
                str(item.get("name") or item.get("original") or "")
                for item in developers
                if isinstance(item, Mapping) and (item.get("name") or item.get("original"))
            )
            query_title = query.text.strip() or query.item_title or query.item_name
            vid = str(entry["id"])
            original_title = str(entry.get("alttitle") or "") or None
            confidence = name_confidence(query_title, title)
            if original_title:
                confidence = max(confidence, name_confidence(query_title, original_title))
            results.append(
                self._candidate(
                    item_id=vid,
                    confidence=confidence,
                    reason="vndb_name_match",
                    source_url=f"https://vndb.org/{vid}",
                    title=title,
                    original_title=original_title,
                    creator=creator or None,
                    release_date=str(entry.get("released") or "") or None,
                    description=str(entry.get("description") or "") or None,
                )
            )
        return results


class TmdbProvider(OnlineMetadataProvider):
    provider_id = "tmdb"
    display_name = "TMDB"
    min_interval_seconds = 0.8

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._api_key = os.environ.get("MEDIA_LIBRARY_TMDB_API_KEY", "").strip()
        self._access_token = os.environ.get("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", "").strip()

    @property
    def configured(self) -> bool:  # type: ignore[override]
        return bool(self._api_key or self._access_token)

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        if not self.configured:
            return []
        language = "en-US" if query.language.casefold().startswith("en") else "zh-CN"
        params: dict[str, object] = {
            "query": term,
            "include_adult": "false",
            "language": language,
            "page": 1,
        }
        headers: dict[str, str] = {}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        else:
            params["api_key"] = self._api_key
        payload = self._request_json(
            "GET", "https://api.themoviedb.org/3/search/multi", params=params, headers=headers
        )
        if not isinstance(payload, Mapping):
            return []
        entries = payload.get("results") or []
        if not isinstance(entries, list):
            return []
        results: list[MetadataCandidate] = []
        for entry in entries:
            if not isinstance(entry, Mapping) or entry.get("media_type") not in {"movie", "tv"}:
                continue
            if len(results) >= 4:
                break
            title = str(entry.get("title") or entry.get("name") or "")
            if not title:
                continue
            media_type = str(entry["media_type"])
            query_title = query.text.strip() or query.item_title or query.item_name
            original_title = (
                str(entry.get("original_title") or entry.get("original_name") or "") or None
            )
            confidence = name_confidence(query_title, title)
            if original_title:
                confidence = max(confidence, name_confidence(query_title, original_title))
            results.append(
                self._candidate(
                    item_id=f"{media_type}-{entry.get('id')}",
                    confidence=confidence,
                    reason="tmdb_name_match",
                    source_url=f"https://www.themoviedb.org/{media_type}/{entry.get('id')}",
                    title=title,
                    original_title=original_title,
                    release_date=str(entry.get("release_date") or entry.get("first_air_date") or "")
                    or None,
                    description=str(entry.get("overview") or "") or None,
                )
            )
        return results


def online_registry(
    *,
    settings_supplier: Callable[[], Any] | None = None,
    http_request: HttpRequest | None = None,
) -> Any:
    """Registry used by the application: local DLsite id + opt-in online search."""
    from .providers import DlsiteProvider, MetadataProviderRegistry, PlaceholderProvider

    common = {"settings_supplier": settings_supplier, "http_request": http_request}
    return MetadataProviderRegistry(
        [
            DlsiteProvider(),
            SteamProvider(**common),
            BangumiProvider(**common),
            VndbProvider(**common),
            TmdbProvider(**common),
            PlaceholderProvider("igdb", "IGDB"),
        ]
    )
