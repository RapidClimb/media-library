"""Keyless public metadata sources: Steam, Bangumi and VNDB (TMDB optional).

All providers return candidates only: they never bind or touch media files.
The optional cache store persists search results, but only an explicit search
or the user's confirmed binding triggers network access; nothing runs during
application start, scanning or automatic DLsite fetch.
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
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import getproxies

from .. import __version__
from ..cache_contract import ONLINE_SESSION_CACHE_VERSION
from ..settings import PROXY_MODES, effective_proxy_url, normalize_proxy_url
from .covers import MAX_COVER_BYTES, cover_filename, save_cover_jpeg
from .models import METADATA_FIELD_MAX_LENGTHS, MetadataCandidate, MetadataQuery
from .url_safety import (
    BANGUMI_API_HOSTS,
    BANGUMI_COVER_HOSTS,
    STEAM_API_HOSTS,
    STEAM_COVER_HOSTS,
    TMDB_API_HOSTS,
    TMDB_COVER_HOSTS,
    VNDB_API_HOSTS,
    VNDB_COVER_HOSTS,
    UrlSafetyError,
    normalize_cover_url,
    open_cover_url,
    open_public_https_url,
    validate_cover_url,
)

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


class OnlineMetadataProvider:
    """Shared rate-limited, proxy-aware, per-session-cached HTTP behaviour."""

    provider_id = ""
    display_name = ""
    online_lookup_enabled = True
    identify_only = False
    min_interval_seconds = 0.9
    cover_hosts: tuple[str, ...] = ()
    api_hosts: tuple[str, ...] = ()

    @property
    def configured(self) -> bool:
        """Providers without credentials are configured unless they say otherwise."""
        return True

    def __init__(
        self,
        *,
        settings_supplier: Callable[[], Any] | None = None,
        http_request: HttpRequest | None = None,
        cache_store: Any | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        min_interval: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        self._settings_supplier = settings_supplier
        self._http_request = http_request or self._default_http_request
        self._cover_http_request = (
            self._default_cover_request if http_request is None else self._injected_cover_request
        )
        self._timeout = max(1.0, float(timeout))
        self._min_interval = (
            self.min_interval_seconds if min_interval is None else max(0.0, float(min_interval))
        )
        self._clock = clock
        self._sleep = sleep
        self._cache_ttl = max(0.0, float(cache_ttl_seconds))
        self._cache_store = cache_store
        self._last_request_at: float | None = None
        self._cache: dict[str, tuple[float, tuple[MetadataCandidate, ...]]] = {}
        self._lock = threading.Lock()

    @property
    def source_enabled(self) -> bool:
        """Whether the user left this source switched on in settings."""
        supplier = self._settings_supplier
        if supplier is None:
            return True
        try:
            settings = supplier()
            enabled = getattr(settings, "online_metadata_sources", None)
            if enabled is None:
                return True
            return self.provider_id in enabled
        except Exception:
            logger.debug("Could not read metadata source switch for %s", self.provider_id)
            return True

    # ------------------------------------------------------------------ HTTP
    def _proxy_map(self) -> dict[str, str]:
        mode, url = "system", ""
        supplier = self._settings_supplier
        if supplier is not None:
            try:
                settings = supplier()
                mode = str(getattr(settings, "proxy_mode", "system"))
                url = effective_proxy_url(settings)
            except Exception:
                logger.debug("Could not read proxy settings for %s", self.provider_id)
        env_proxy = os.environ.get("MEDIA_LIBRARY_METADATA_PROXY", "").strip()
        if env_proxy:
            if env_proxy.casefold() in {"none", "direct", "off"}:
                return {}
            try:
                proxy = normalize_proxy_url(env_proxy)
            except ValueError:
                return {}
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
        allowed_hosts = self.api_hosts or None
        return open_public_https_url(
            url=url,
            headers=headers,
            timeout=self._timeout,
            proxy_map=self._proxy_map(),
            max_bytes=MAX_RESPONSE_BYTES,
            allowed_hosts=allowed_hosts,
            method=method,
            body=body,
        )

    def _injected_cover_request(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        return self._http_request("GET", url, headers, None)

    def _default_cover_request(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        return open_cover_url(
            provider_id=self.provider_id,
            url=url,
            headers=headers,
            timeout=self._timeout,
            proxy_map=self._proxy_map(),
            max_bytes=MAX_COVER_BYTES,
            allowed_hosts=self.cover_hosts,
        )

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
                # Do not echo the request URL or the raw exception: a TMDB v3
                # api_key travels in the query string and must never reach logs
                # or error banners through transport error messages.
                raise SourceFetchError(
                    f"{self.display_name}: network error ({type(exc).__name__})"
                ) from None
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
        key = f"{ONLINE_SESSION_CACHE_VERSION}|{_normalize(term)}|{query.category}|{query.language}"
        now = self._clock()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and cached[0] > now:
                return list(cached[1])
        make_key = getattr(self._cache_store, "make_key", None)
        persistent_key = (
            str(make_key(self.provider_id, term, query.category, query.language))
            if callable(make_key)
            else f"{ONLINE_SESSION_CACHE_VERSION}|{self.provider_id}|{_normalize(term)}|"
            f"{query.category}|{query.language}"
        )
        if self._cache_store is not None:
            try:
                stored = self._cache_store.get(persistent_key)
            except Exception:
                logger.exception(
                    "Could not read persistent metadata cache for %s", self.provider_id
                )
                stored = None
            if stored is not None:
                with self._lock:
                    self._cache[key] = (now + self._cache_ttl, tuple(stored))
                return list(stored)
        results = self._search_source(term, query)
        with self._lock:
            if len(self._cache) >= 128:
                self._cache.clear()
            self._cache[key] = (now + self._cache_ttl, tuple(results))
        if self._cache_store is not None:
            try:
                self._cache_store.put(
                    persistent_key,
                    provider_id=self.provider_id,
                    query_text=term,
                    category=query.category,
                    language=query.language,
                    candidates=results,
                )
            except Exception:
                logger.exception("Could not persist metadata cache for %s", self.provider_id)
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
        artists: str | None = None,
        voice_actors: str | None = None,
        cover_url: str | None = None,
    ) -> MetadataCandidate:
        safe_cover_url = (
            normalize_cover_url(self.provider_id, cover_url, allowed_hosts=self.cover_hosts)
            if cover_url
            else None
        )
        if cover_url and safe_cover_url is None:
            logger.info(
                "Ignoring disallowed cover URL from %s for item %s", self.provider_id, item_id
            )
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
            artists=_clean_text(artists, maximum=METADATA_FIELD_MAX_LENGTHS["artists"]),
            voice_actors=_clean_text(
                voice_actors, maximum=METADATA_FIELD_MAX_LENGTHS["voice_actors"]
            ),
            cover_url=safe_cover_url,
        )

    def cache_cover(self, candidate: MetadataCandidate, covers_dir: Path) -> Path | None:
        """Download a candidate cover after explicit binding; failures are non-fatal."""
        if not candidate.cover_url or not self.provider_id:
            return None
        if candidate.provider_id != self.provider_id:
            logger.info(
                "Cover download rejected: provider mismatch (%s != %s)",
                candidate.provider_id,
                self.provider_id,
            )
            return None
        try:
            cover_url = validate_cover_url(
                self.provider_id,
                candidate.cover_url,
                allowed_hosts=self.cover_hosts,
                allow_protocol_relative=False,
            )
        except UrlSafetyError as exc:
            logger.info(
                "Cover download rejected for %s/%s: %s",
                self.provider_id,
                candidate.provider_item_id,
                exc,
            )
            return None
        destination = Path(covers_dir) / cover_filename(
            self.provider_id, candidate.provider_item_id
        )
        try:
            with self._lock:
                self._wait_turn()
                status, raw = self._cover_http_request(
                    cover_url,
                    {"User-Agent": USER_AGENT, "Accept": "image/*"},
                )
            if status < 200 or status >= 300:
                logger.info(
                    "Cover download rejected for %s/%s (HTTP %s)",
                    self.provider_id,
                    candidate.provider_item_id,
                    status,
                )
                return None
            if len(raw) > MAX_COVER_BYTES:
                logger.info(
                    "Cover download rejected for %s/%s (response too large)",
                    self.provider_id,
                    candidate.provider_item_id,
                )
                return None
            return destination if save_cover_jpeg(raw, destination) else None
        except Exception as exc:
            logger.info(
                "Cover download failed for %s/%s (%s)",
                self.provider_id,
                candidate.provider_item_id,
                type(exc).__name__,
            )
            return None


class SteamProvider(OnlineMetadataProvider):
    provider_id = "steam"
    display_name = "Steam"
    min_interval_seconds = 0.8
    cover_hosts = STEAM_COVER_HOSTS
    api_hosts = STEAM_API_HOSTS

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
            raw_release = data.get("release_date")
            release: Mapping[str, object] = raw_release if isinstance(raw_release, Mapping) else {}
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
                    cover_url=str(data.get("header_image") or "") or None,
                )
            )
        return results


class BangumiProvider(OnlineMetadataProvider):
    provider_id = "bangumi"
    display_name = "Bangumi"
    min_interval_seconds = 0.9
    cover_hosts = BANGUMI_COVER_HOSTS
    api_hosts = BANGUMI_API_HOSTS

    @staticmethod
    def _subject_type(category: str) -> int:
        return {"anime": 2, "videos": 6, "video": 6, "voice": 3, "games": 4, "game": 4}.get(
            category.casefold(), 4
        )

    @staticmethod
    def _infobox_values(infobox: object) -> dict[str, str]:
        if not isinstance(infobox, list):
            return {}
        values: dict[str, str] = {}
        for entry in infobox:
            if not isinstance(entry, Mapping):
                continue
            key = str(entry.get("key", "")).strip()
            value = _field_value(entry.get("value"))
            if key and value:
                values[key] = value
        return values

    @classmethod
    def _creator(cls, infobox: object) -> str | None:
        values = cls._infobox_values(infobox)
        if not values:
            return None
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

    @classmethod
    def _people(cls, infobox: object, keys: tuple[str, ...]) -> str | None:
        values = cls._infobox_values(infobox)
        wanted = {key.casefold() for key in keys}
        found = [value for key, value in values.items() if key.casefold() in wanted]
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
            images = detail.get("images") or entry.get("images")
            cover_url = None
            if isinstance(images, Mapping):
                for size_key in ("large", "common", "medium", "small"):
                    candidate_url = images.get(size_key)
                    if isinstance(candidate_url, str) and candidate_url.strip():
                        cover_url = candidate_url.strip()
                        break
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
                    artists=self._people(
                        detail.get("infobox"),
                        (
                            "作画",
                            "原画",
                            "插画",
                            "插畫",
                            "画师",
                            "繪師",
                            "絵師",
                            "角色设计",
                            "角色設計",
                            "人物设定",
                            "人物設定",
                            "キャラクターデザイン",
                        ),
                    ),
                    voice_actors=self._people(
                        detail.get("infobox"),
                        ("声优", "聲優", "声優", "CV", "配音", "主要配音"),
                    ),
                    cover_url=cover_url,
                )
            )
        return results


class VndbProvider(OnlineMetadataProvider):
    provider_id = "vndb"
    display_name = "VNDB"
    min_interval_seconds = 0.9
    cover_hosts = VNDB_COVER_HOSTS
    api_hosts = VNDB_API_HOSTS

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        payload = self._request_json(
            "POST",
            "https://api.vndb.org/kana/vn",
            body={
                "filters": ["search", "=", term],
                "fields": (
                    "id,title,alttitle,released,description,developers.name,developers.original,"
                    "image.url"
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
            image = entry.get("image")
            cover_url = str(image.get("url") or "") or None if isinstance(image, Mapping) else None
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
                    cover_url=cover_url,
                )
            )
        return results


class TmdbProvider(OnlineMetadataProvider):
    provider_id = "tmdb"
    display_name = "TMDB"
    min_interval_seconds = 0.8
    cover_hosts = TMDB_COVER_HOSTS
    api_hosts = TMDB_API_HOSTS

    def _credentials(self) -> tuple[str, str]:
        """Return ``(api_key, access_token)``; environment variables override settings."""
        api_key = os.environ.get("MEDIA_LIBRARY_TMDB_API_KEY", "").strip()
        access_token = os.environ.get("MEDIA_LIBRARY_TMDB_ACCESS_TOKEN", "").strip()
        if not api_key and not access_token and self._settings_supplier is not None:
            try:
                settings = self._settings_supplier()
                saved = getattr(settings, "tmdb_api_key", "")
            except Exception:
                logger.debug("Could not read TMDB credential from settings")
                saved = ""
            saved = saved.strip() if isinstance(saved, str) else ""
            # v4 Read Access Tokens are JWTs (three dot-separated parts);
            # v3 API keys are plain 32-character tokens.
            if saved:
                if saved.count(".") >= 2:
                    access_token = saved
                else:
                    api_key = saved
        return api_key, access_token

    @property
    def configured(self) -> bool:
        api_key, access_token = self._credentials()
        return bool(api_key or access_token)

    def _search_source(self, term: str, query: MetadataQuery) -> list[MetadataCandidate]:
        api_key, access_token = self._credentials()
        if not api_key and not access_token:
            return []
        language = "en-US" if query.language.casefold().startswith("en") else "zh-CN"
        params: dict[str, object] = {
            "query": term,
            "include_adult": "false",
            "language": language,
            "page": 1,
        }
        headers: dict[str, str] = {}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        else:
            params["api_key"] = api_key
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
            poster_path = str(entry.get("poster_path") or "").strip()
            cover_url = (
                f"https://image.tmdb.org/t/p/w600_and_h900_bestv2{poster_path}"
                if poster_path
                else None
            )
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
                    cover_url=cover_url,
                )
            )
        return results


def online_registry(
    *,
    settings_supplier: Callable[[], Any] | None = None,
    http_request: HttpRequest | None = None,
    cache_store: Any | None = None,
) -> Any:
    """Registry used by the application: local DLsite id + opt-in online search."""
    from .providers import DlsiteProvider, MetadataProviderRegistry, PlaceholderProvider

    return MetadataProviderRegistry(
        [
            DlsiteProvider(),
            SteamProvider(
                settings_supplier=settings_supplier,
                http_request=http_request,
                cache_store=cache_store,
            ),
            BangumiProvider(
                settings_supplier=settings_supplier,
                http_request=http_request,
                cache_store=cache_store,
            ),
            VndbProvider(
                settings_supplier=settings_supplier,
                http_request=http_request,
                cache_store=cache_store,
            ),
            TmdbProvider(
                settings_supplier=settings_supplier,
                http_request=http_request,
                cache_store=cache_store,
            ),
            PlaceholderProvider("igdb", "IGDB"),
        ]
    )
