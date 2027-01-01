"""Validated, atomically written local application settings."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from . import credentials
from .comic_layout import (
    COMIC_DIRECTIONS,
    COMIC_FITS,
    COMIC_LAYOUTS,
    DEFAULT_COMIC_DIRECTION,
    DEFAULT_COMIC_FIT,
    DEFAULT_COMIC_LAYOUT,
    normalize_comic_choice,
)
from .credentials import CredentialError, CredentialStore
from .filters import LibraryFilterState
from .i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES
from .json_store import write_json_atomic

logger = logging.getLogger(__name__)
SETTINGS_SCHEMA_VERSION = 13
TMDB_CREDENTIAL_NAME = "tmdb-api-key"
PROXY_CREDENTIAL_NAME = "proxy-credentials"
MAX_PROXY_CREDENTIAL_CHARS = 1024
THEME_DEFAULT = "default"
THEMES: tuple[str, ...] = ("default", "dark")
LIBRARY_VIEW_MODES: tuple[str, ...] = ("cards", "compact")
DEFAULT_LIBRARY_VIEW_MODE = "cards"
PROXY_MODES: tuple[str, ...] = ("system", "none", "custom")
DEFAULT_CACHE_TTL_DAYS = 30
DEFAULT_SUBTITLE_FONT_SIZE = 44
SUBTITLE_FONT_SIZE_RANGE: tuple[int, int] = (24, 72)
DEFAULT_SUBTITLE_OUTLINE = 2.0
SUBTITLE_OUTLINE_RANGE: tuple[float, float] = (0.0, 6.0)
DEFAULT_READER_FONT_SIZE = 17
READER_FONT_SIZE_RANGE: tuple[int, int] = (11, 36)
DEFAULT_READER_LINE_HEIGHT = 185
READER_LINE_HEIGHTS: tuple[int, ...] = (160, 185, 210)
DEFAULT_READER_MEASURE = 640
READER_MEASURES: tuple[int, ...] = (520, 640, 760)
REPLAYGAIN_MODES: tuple[str, ...] = ("off", "track", "album")
DEFAULT_REPLAYGAIN_MODE = "off"
# "dlsite" is appended last: the older sources keep their order and the DLsite
# switch only controls online metadata fetching, never local RJ recognition.
ONLINE_METADATA_SOURCE_IDS: tuple[str, ...] = ("steam", "bangumi", "vndb", "tmdb", "dlsite")
DLSITE_SOURCE_ID = "dlsite"
# Schema 8 added the "dlsite" source. Older files without it default it on.
_FIRST_SCHEMA_WITH_DLSITE_SOURCE = 8
MAX_API_KEY_LENGTH = 512


def normalize_proxy_url(value: str) -> str:
    """Validate an HTTP(S) proxy URL; bare ``host:port`` gets an http:// prefix."""
    raw = value.strip()
    if not raw or any(character.isspace() for character in raw):
        raise ValueError("Proxy URL must not be empty or contain whitespace")
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Proxy URL must be an http:// or https:// URL")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Proxy URL has an invalid port") from exc
    return raw


def _proxy_host_port(parsed) -> str:
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    return host


def split_proxy_url_credentials(value: str) -> tuple[str, str, str]:
    """Return ``(url_without_userinfo, username, password)`` for a proxy URL.

    ``normalize_proxy_url`` keeps accepting legacy userinfo input; this helper
    is the persistence boundary that strips it before writing ``config.json``.
    """
    raw = normalize_proxy_url(value)
    parsed = urlsplit(raw)
    if parsed.username is None and parsed.password is None:
        return raw, "", ""
    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    sanitized = urlunsplit(
        (
            parsed.scheme,
            _proxy_host_port(parsed),
            parsed.path,
            parsed.query,
            parsed.fragment,
        )
    )
    return sanitized, username, password


def build_proxy_url_with_credentials(url: str, username: str, password: str) -> str:
    """Insert percent-encoded credentials into a sanitized proxy URL."""
    if not username and not password:
        return url
    sanitized, _, _ = split_proxy_url_credentials(url)
    parsed = urlsplit(sanitized)
    auth = quote(username, safe="")
    if password:
        auth = f"{auth}:{quote(password, safe='')}"
    return urlunsplit(
        (
            parsed.scheme,
            f"{auth}@{_proxy_host_port(parsed)}",
            parsed.path,
            parsed.query,
            parsed.fragment,
        )
    )


def encode_proxy_credentials(username: str, password: str) -> str:
    """Serialize proxy credentials for the credential store (never logs values)."""
    return json.dumps(
        {"username": username, "password": password},
        ensure_ascii=True,
        separators=(",", ":"),
    )


def decode_proxy_credentials(value: str) -> tuple[str, str] | None:
    """Decode and validate a stored proxy-credential payload."""
    try:
        payload = json.loads(value)
    except TypeError, ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    username = payload.get("username", "")
    password = payload.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str):
        return None
    if not username and not password:
        return None
    if len(username) > MAX_PROXY_CREDENTIAL_CHARS or len(password) > MAX_PROXY_CREDENTIAL_CHARS:
        return None
    return username, password


def effective_proxy_url(settings: object) -> str:
    """Assemble the proxy URL used for a request from sanitized settings."""
    resolver = getattr(settings, "runtime_proxy_url", None)
    if callable(resolver):
        try:
            value = resolver()
        except Exception:
            value = ""
        if isinstance(value, str):
            return value
    value = getattr(settings, "proxy_url", "")
    return value if isinstance(value, str) else ""


def normalize_online_metadata_sources(values: Iterable[str]) -> tuple[str, ...]:
    """Validate selected online sources and return them in canonical order."""
    if isinstance(values, (str, bytes)):
        raise ValueError("Online metadata sources must be a collection of source IDs")
    selected: set[str] = set()
    try:
        items = iter(values)
    except TypeError as exc:
        raise ValueError("Online metadata sources must be a collection of source IDs") from exc
    for value in items:
        if not isinstance(value, str) or value not in ONLINE_METADATA_SOURCE_IDS:
            raise ValueError(f"Unsupported online metadata source: {value!r}")
        selected.add(value)
    return tuple(source for source in ONLINE_METADATA_SOURCE_IDS if source in selected)


def normalize_api_key(value: str) -> str:
    """Trim an API key/token and reject embedded whitespace or control characters."""
    if not isinstance(value, str):
        raise ValueError("API key must be a string")
    raw = value.strip()
    if len(raw) > MAX_API_KEY_LENGTH:
        raise ValueError(f"API key must be at most {MAX_API_KEY_LENGTH} characters")
    if any(
        character.isspace() or ord(character) < 32 or ord(character) == 127 for character in raw
    ):
        raise ValueError("API key must not contain whitespace or control characters")
    return raw


@dataclass(frozen=True, slots=True)
class AppSettings:
    language: str = DEFAULT_LANGUAGE
    theme: str = THEME_DEFAULT
    proxy_mode: str = "system"
    proxy_url: str = ""
    proxy_username: str = field(default="", repr=False)
    proxy_password: str = field(default="", repr=False)
    metadata_cache_ttl_days: int = DEFAULT_CACHE_TTL_DAYS
    watch_folders: bool = False
    view_state: LibraryFilterState = field(default_factory=LibraryFilterState)
    online_metadata_sources: tuple[str, ...] = ONLINE_METADATA_SOURCE_IDS
    tmdb_api_key: str = ""
    auto_build_fingerprints: bool = True
    local_metadata_enabled: bool = True
    fulltext_search_enabled: bool = True
    subtitle_font_size: int = DEFAULT_SUBTITLE_FONT_SIZE
    subtitle_outline: float = DEFAULT_SUBTITLE_OUTLINE
    reader_font_size: int = DEFAULT_READER_FONT_SIZE
    reader_line_height: int = DEFAULT_READER_LINE_HEIGHT
    reader_measure: int = DEFAULT_READER_MEASURE
    replaygain_mode: str = DEFAULT_REPLAYGAIN_MODE
    remember_window_state: bool = True
    library_view_mode: str = DEFAULT_LIBRARY_VIEW_MODE
    reader_comic_immersive: bool = True
    reader_comic_direction: str = DEFAULT_COMIC_DIRECTION
    reader_comic_layout: str = DEFAULT_COMIC_LAYOUT
    reader_comic_fit: str = DEFAULT_COMIC_FIT
    reader_comic_webtoon: bool = False

    def runtime_proxy_url(self) -> str:
        """Return the proxy URL with stored credentials for live requests only."""
        url = self.proxy_url.strip()
        if not url:
            return ""
        try:
            parsed = urlsplit(url)
            if parsed.username is not None or parsed.password is not None:
                return url
            if self.proxy_username or self.proxy_password:
                return build_proxy_url_with_credentials(
                    url, self.proxy_username, self.proxy_password
                )
        except ValueError:
            return ""
        return url


def _read_bool(raw: dict, key: str, default: bool, warning: str) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        logger.warning("%s", warning)
        return default
    return value


def _read_choice(
    raw: dict,
    key: str,
    allowed: Iterable[str],
    default: str,
    warning: str,
    *,
    show_value: bool = False,
) -> str:
    value = raw.get(key, default)
    if value not in allowed:
        if show_value:
            logger.warning(warning, value)
        else:
            logger.warning("%s", warning)
        return default
    return value


def _read_int_range(raw: dict, key: str, default: int, low: int, high: int, warning: str) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        logger.warning("%s", warning)
        return default
    return value


def _read_int_choice(
    raw: dict, key: str, allowed: tuple[int, ...], default: int, warning: str
) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value not in allowed:
        logger.warning("%s", warning)
        return default
    return value


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except OverflowError:
        return None
    return numeric if math.isfinite(numeric) else None


def _read_float_range(
    raw: dict, key: str, default: float, low: float, high: float, warning: str
) -> float:
    value = _finite_float(raw.get(key, default))
    if value is None or not low <= value <= high:
        logger.warning("%s", warning)
        return default
    return value


def _read_proxy_settings(raw: dict) -> tuple[str, str, str, str]:
    proxy_mode = _read_choice(
        raw,
        "proxy_mode",
        PROXY_MODES,
        "system",
        "Unknown proxy mode %r in settings; using system",
        show_value=True,
    )
    raw_proxy_url = raw.get("proxy_url", "")
    proxy_url = raw_proxy_url.strip() if isinstance(raw_proxy_url, str) else ""
    username = ""
    password = ""
    if proxy_url:
        try:
            proxy_url, username, password = split_proxy_url_credentials(proxy_url)
        except ValueError:
            logger.warning("Invalid proxy URL in settings; ignoring it")
            proxy_url, username, password = "", "", ""
    if proxy_mode == "custom" and not proxy_url:
        logger.warning("Custom proxy mode without a valid URL; using system proxy")
        proxy_mode = "system"
    return proxy_mode, proxy_url, username, password


def _read_schema_version(raw: dict) -> int:
    raw_schema = raw.get("schema_version", 0)
    if isinstance(raw_schema, bool) or not isinstance(raw_schema, int) or raw_schema < 0:
        logger.warning("Invalid schema_version in settings; treating it as a legacy file")
        return 0
    return raw_schema


def _read_online_sources(raw: dict, *, legacy_sources: bool) -> tuple[str, ...]:
    raw_sources = raw.get("online_metadata_sources", ONLINE_METADATA_SOURCE_IDS)
    if not isinstance(raw_sources, (list, tuple)):
        logger.warning("Invalid online_metadata_sources setting; enabling all sources")
        return ONLINE_METADATA_SOURCE_IDS
    requested_sources = {item for item in raw_sources if isinstance(item, str)}
    if legacy_sources:
        # Files written before schema 8 could not contain the new DLsite
        # switch; default it on once, exactly like a fresh install.
        requested_sources.add(DLSITE_SOURCE_ID)
    return tuple(source for source in ONLINE_METADATA_SOURCE_IDS if source in requested_sources)


def _read_comic_choice(
    raw: dict, key: str, allowed: tuple[str, ...], default: str, warning: str
) -> str:
    raw_value = raw.get(key, default)
    value = normalize_comic_choice(raw_value, allowed, default)
    if value != raw_value:
        logger.warning("%s", warning)
    return value


class SettingsStore:
    """Load and save ``config.json`` inside the install data directory.

    The TMDB credential and custom proxy credentials are never stored in
    ``config.json``. They live in Windows Credential Manager through
    :mod:`media_library.credentials`; legacy plaintext values are migrated out
    of the file on first load.
    """

    def __init__(self, path: Path, credential_store: CredentialStore | None = None) -> None:
        self.path = Path(path)
        self._credential_store = credential_store

    @property
    def credential_store(self) -> CredentialStore:
        if self._credential_store is None:
            self._credential_store = credentials.default_credential_store()
        return self._credential_store

    def _stored_proxy_credentials(self) -> tuple[str, str]:
        try:
            stored = self.credential_store.get(PROXY_CREDENTIAL_NAME)
        except CredentialError, OSError:
            logger.warning("Could not read proxy credentials from Windows Credential Manager")
            return "", ""
        if not isinstance(stored, str) or not stored:
            return "", ""
        decoded = decode_proxy_credentials(stored)
        if decoded is None:
            logger.warning("Stored proxy credentials are invalid; ignoring them")
            return "", ""
        return decoded

    def stored_proxy_credentials(self) -> tuple[str, str]:
        """Return the currently stored proxy credentials, or empty when unavailable."""
        return self._stored_proxy_credentials()

    def _store_proxy_credentials(
        self,
        username: str,
        password: str,
        *,
        preserve_existing_password: bool = False,
    ) -> None:
        if preserve_existing_password and username and not password:
            # The network page treats a blank password as "keep the saved
            # password".  A failed credential read leaves the same blank value
            # in AppSettings, so recover the matching stored secret instead of
            # overwriting it with an empty password.  If the store is still
            # unreadable, refuse to replace the secret with an empty one.
            try:
                stored = self.credential_store.get(PROXY_CREDENTIAL_NAME)
            except (CredentialError, OSError) as exc:
                raise CredentialError(
                    "Could not read the saved proxy password; refusing to replace it "
                    "with an empty value."
                ) from exc
            existing = decode_proxy_credentials(stored) if isinstance(stored, str) else None
            if existing is not None:
                old_username, old_password = existing
                if old_password and old_username == username:
                    password = old_password
                elif old_password and old_username != username:
                    raise CredentialError(
                        "A proxy password is required when changing the saved account."
                    )
        if username or password:
            self.credential_store.set(
                PROXY_CREDENTIAL_NAME, encode_proxy_credentials(username, password)
            )
        else:
            self.credential_store.delete(PROXY_CREDENTIAL_NAME)

    def _load_and_migrate_proxy_credentials(
        self,
        raw: dict,
        *,
        proxy_url: str,
        inline_username: str,
        inline_password: str,
    ) -> tuple[str, str]:
        if inline_username or inline_password:
            try:
                self._store_proxy_credentials(inline_username, inline_password)
            except CredentialError, OSError:
                logger.warning(
                    "Could not migrate proxy credentials to Windows Credential Manager; "
                    "stripping legacy userinfo from settings on disk for future sessions"
                )
                raw["proxy_url"] = proxy_url
                candidate = dict(raw)
                try:
                    write_json_atomic(self.path, candidate)
                except OSError:
                    logger.warning("Could not strip legacy proxy userinfo from settings on disk")
                return inline_username, inline_password
            candidate = dict(raw)
            candidate["proxy_url"] = proxy_url
            raw["proxy_url"] = proxy_url
            try:
                write_json_atomic(self.path, candidate)
            except OSError:
                logger.warning("Could not rewrite settings after proxy credential migration")
            return inline_username, inline_password
        if not proxy_url:
            return "", ""
        return self._stored_proxy_credentials()

    def _stored_api_key(self) -> str:
        try:
            stored = self.credential_store.get(TMDB_CREDENTIAL_NAME)
        except CredentialError, OSError:
            logger.warning("Could not read the TMDB credential from Windows Credential Manager")
            return ""
        if not isinstance(stored, str) or not stored:
            return ""
        try:
            return normalize_api_key(stored)
        except ValueError:
            logger.warning("Stored TMDB credential is invalid; ignoring it")
            return ""

    def _load_and_migrate_api_key(self, raw: dict, *, online_sources: tuple[str, ...]) -> str:
        """Return the TMDB credential, moving any legacy plaintext value out of config.

        When this rewrite happens the payload is re-saved at the current schema
        version, so the already migrated online sources must be written too;
        otherwise a legacy list lacking ``dlsite`` would be read as an explicit
        opt-out on the next start.
        """
        field_present = "tmdb_api_key" in raw
        plaintext = raw.get("tmdb_api_key", "")
        migrated_value = ""
        if isinstance(plaintext, str):
            try:
                migrated_value = normalize_api_key(plaintext)
            except ValueError:
                logger.warning("Invalid tmdb_api_key in settings; ignoring it")
        elif field_present:
            logger.warning("Invalid tmdb_api_key in settings; ignoring it")
        if migrated_value:
            try:
                self.credential_store.set(TMDB_CREDENTIAL_NAME, migrated_value)
            except CredentialError, OSError:
                logger.warning(
                    "Could not migrate the TMDB credential to Windows Credential Manager; "
                    "stripping plaintext tmdb_api_key from settings on disk for future sessions"
                )
                candidate = dict(raw)
                candidate.pop("tmdb_api_key", None)
                candidate["schema_version"] = SETTINGS_SCHEMA_VERSION
                candidate["online_metadata_sources"] = list(online_sources)
                raw.pop("tmdb_api_key", None)
                raw["schema_version"] = SETTINGS_SCHEMA_VERSION
                raw["online_metadata_sources"] = list(online_sources)
                try:
                    write_json_atomic(self.path, candidate)
                except OSError:
                    logger.warning("Could not strip plaintext tmdb_api_key from settings on disk")
                return migrated_value
        if field_present:
            candidate = dict(raw)
            candidate.pop("tmdb_api_key", None)
            candidate["schema_version"] = SETTINGS_SCHEMA_VERSION
            candidate["online_metadata_sources"] = list(online_sources)
            raw.pop("tmdb_api_key", None)
            try:
                write_json_atomic(self.path, candidate)
            except OSError:
                logger.warning("Could not rewrite settings after credential migration")
        if migrated_value:
            return migrated_value
        return self._stored_api_key()

    def _fallback_settings(self) -> AppSettings:
        """Defaults for a missing or unreadable config that keep the stored TMDB key.

        A broken config must not look like "no API key": saving the fallback
        settings would otherwise delete the credential the user already stored.
        """
        return AppSettings(tmdb_api_key=self._stored_api_key())

    def load(self) -> AppSettings:
        if not self.path.exists():
            return self._fallback_settings()
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except OSError, UnicodeDecodeError, json.JSONDecodeError:
            logger.warning("Could not read settings; using defaults and keeping stored credentials")
            return self._fallback_settings()
        if not isinstance(raw, dict):
            logger.warning("Ignoring settings file with unexpected root type")
            return self._fallback_settings()
        language = _read_choice(
            raw,
            "language",
            SUPPORTED_LANGUAGES,
            DEFAULT_LANGUAGE,
            "Unknown language %r in settings; using default",
            show_value=True,
        )
        theme = _read_choice(
            raw,
            "theme",
            THEMES,
            THEME_DEFAULT,
            "Unknown theme %r in settings; using default",
            show_value=True,
        )
        proxy_mode, proxy_url, inline_username, inline_password = _read_proxy_settings(raw)
        proxy_username, proxy_password = self._load_and_migrate_proxy_credentials(
            raw,
            proxy_url=proxy_url,
            inline_username=inline_username,
            inline_password=inline_password,
        )
        cache_ttl = _read_int_range(
            raw,
            "metadata_cache_ttl_days",
            DEFAULT_CACHE_TTL_DAYS,
            1,
            3650,
            "Invalid metadata cache TTL in settings; using default",
        )
        watch_folders = _read_bool(
            raw, "watch_folders", False, "Invalid watch_folders setting; using False"
        )
        raw_schema = _read_schema_version(raw)
        online_sources = _read_online_sources(
            raw, legacy_sources=raw_schema < _FIRST_SCHEMA_WITH_DLSITE_SOURCE
        )
        tmdb_api_key = self._load_and_migrate_api_key(raw, online_sources=online_sources)
        auto_build_fingerprints = _read_bool(
            raw,
            "auto_build_fingerprints",
            True,
            "Invalid auto_build_fingerprints setting; building fingerprints by default",
        )
        local_metadata_enabled = _read_bool(
            raw,
            "local_metadata_enabled",
            True,
            "Invalid local_metadata_enabled setting; reading local metadata by default",
        )
        fulltext_search_enabled = _read_bool(
            raw,
            "fulltext_search_enabled",
            True,
            "Invalid fulltext_search_enabled setting; enabling full-text search by default",
        )
        subtitle_font_size = _read_int_range(
            raw,
            "subtitle_font_size",
            DEFAULT_SUBTITLE_FONT_SIZE,
            *SUBTITLE_FONT_SIZE_RANGE,
            "Invalid subtitle_font_size in settings; using default",
        )
        subtitle_outline = _read_float_range(
            raw,
            "subtitle_outline",
            DEFAULT_SUBTITLE_OUTLINE,
            *SUBTITLE_OUTLINE_RANGE,
            "Invalid subtitle_outline in settings; using default",
        )
        replaygain_mode = _read_choice(
            raw,
            "replaygain_mode",
            REPLAYGAIN_MODES,
            DEFAULT_REPLAYGAIN_MODE,
            "Invalid replaygain_mode in settings; using off",
        )
        reader_font_size = _read_int_range(
            raw,
            "reader_font_size",
            DEFAULT_READER_FONT_SIZE,
            *READER_FONT_SIZE_RANGE,
            "Invalid reader_font_size in settings; using default",
        )
        reader_line_height = _read_int_choice(
            raw,
            "reader_line_height",
            READER_LINE_HEIGHTS,
            DEFAULT_READER_LINE_HEIGHT,
            "Invalid reader_line_height in settings; using default",
        )
        reader_measure = _read_int_choice(
            raw,
            "reader_measure",
            READER_MEASURES,
            DEFAULT_READER_MEASURE,
            "Invalid reader_measure in settings; using default",
        )
        remember_window_state = _read_bool(
            raw,
            "remember_window_state",
            True,
            "Invalid remember_window_state setting; remembering by default",
        )
        library_view_mode = _read_choice(
            raw,
            "library_view_mode",
            LIBRARY_VIEW_MODES,
            DEFAULT_LIBRARY_VIEW_MODE,
            "Invalid library_view_mode setting; using cards",
        )
        reader_comic_immersive = _read_bool(
            raw,
            "reader_comic_immersive",
            True,
            "Invalid reader_comic_immersive setting; using immersive by default",
        )
        reader_comic_direction = _read_comic_choice(
            raw,
            "reader_comic_direction",
            COMIC_DIRECTIONS,
            DEFAULT_COMIC_DIRECTION,
            "Invalid reader_comic_direction setting; using left-to-right",
        )
        reader_comic_layout = _read_comic_choice(
            raw,
            "reader_comic_layout",
            COMIC_LAYOUTS,
            DEFAULT_COMIC_LAYOUT,
            "Invalid reader_comic_layout setting; using single page",
        )
        reader_comic_fit = _read_comic_choice(
            raw,
            "reader_comic_fit",
            COMIC_FITS,
            DEFAULT_COMIC_FIT,
            "Invalid reader_comic_fit setting; using fit height",
        )
        reader_comic_webtoon = _read_bool(
            raw,
            "reader_comic_webtoon",
            False,
            "Invalid reader_comic_webtoon setting; using paged mode",
        )
        return AppSettings(
            language=language,
            theme=theme,
            proxy_mode=proxy_mode,
            proxy_url=proxy_url,
            proxy_username=proxy_username,
            proxy_password=proxy_password,
            metadata_cache_ttl_days=cache_ttl,
            watch_folders=watch_folders,
            view_state=LibraryFilterState.from_dict(raw.get("view_state", {})),
            online_metadata_sources=online_sources,
            tmdb_api_key=tmdb_api_key,
            auto_build_fingerprints=auto_build_fingerprints,
            local_metadata_enabled=local_metadata_enabled,
            fulltext_search_enabled=fulltext_search_enabled,
            subtitle_font_size=subtitle_font_size,
            subtitle_outline=subtitle_outline,
            reader_font_size=reader_font_size,
            reader_line_height=reader_line_height,
            reader_measure=reader_measure,
            replaygain_mode=replaygain_mode,
            remember_window_state=remember_window_state,
            library_view_mode=library_view_mode,
            reader_comic_immersive=reader_comic_immersive,
            reader_comic_direction=reader_comic_direction,
            reader_comic_layout=reader_comic_layout,
            reader_comic_fit=reader_comic_fit,
            reader_comic_webtoon=reader_comic_webtoon,
        )

    def save(
        self,
        settings: AppSettings,
        *,
        delete_missing_proxy_credentials: bool = False,
        delete_missing_tmdb_credential: bool = False,
    ) -> None:
        """Persist settings and explicitly supplied credentials.

        An empty credential value can also mean "the credential store was
        unreadable while loading".  Ordinary settings saves therefore only
        upsert non-empty secrets and never delete an existing credential unless
        the caller explicitly asks to clear it (the network / online-source
        pages do this after the user clears an already loaded secret).
        """
        if settings.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {settings.language}")
        if settings.theme not in THEMES:
            raise ValueError(f"Unsupported theme: {settings.theme}")
        if settings.proxy_mode not in PROXY_MODES:
            raise ValueError(f"Unsupported proxy mode: {settings.proxy_mode}")
        raw_proxy_url = settings.proxy_url.strip()
        proxy_url = ""
        proxy_username = ""
        proxy_password = ""
        if settings.proxy_mode == "custom" or raw_proxy_url:
            proxy_url, inline_username, inline_password = split_proxy_url_credentials(raw_proxy_url)
            if inline_username or inline_password:
                proxy_username, proxy_password = inline_username, inline_password
            else:
                proxy_username = settings.proxy_username
                proxy_password = settings.proxy_password
            if not isinstance(proxy_username, str) or not isinstance(proxy_password, str):
                raise ValueError("Proxy credentials must be strings")
            if (
                len(proxy_username) > MAX_PROXY_CREDENTIAL_CHARS
                or len(proxy_password) > MAX_PROXY_CREDENTIAL_CHARS
            ):
                raise ValueError(
                    f"Proxy credentials must be at most {MAX_PROXY_CREDENTIAL_CHARS} characters"
                )
            if not proxy_url:
                proxy_username = ""
                proxy_password = ""
        if (
            isinstance(settings.metadata_cache_ttl_days, bool)
            or not isinstance(settings.metadata_cache_ttl_days, int)
            or not 1 <= settings.metadata_cache_ttl_days <= 3650
        ):
            raise ValueError("Metadata cache TTL must be between 1 and 3650 days")
        if not isinstance(settings.watch_folders, bool):
            raise ValueError("watch_folders must be a boolean")
        if not isinstance(settings.auto_build_fingerprints, bool):
            raise ValueError("auto_build_fingerprints must be a boolean")
        if not isinstance(settings.local_metadata_enabled, bool):
            raise ValueError("local_metadata_enabled must be a boolean")
        if not isinstance(settings.fulltext_search_enabled, bool):
            raise ValueError("fulltext_search_enabled must be a boolean")
        font_low, font_high = SUBTITLE_FONT_SIZE_RANGE
        if (
            isinstance(settings.subtitle_font_size, bool)
            or not isinstance(settings.subtitle_font_size, int)
            or not font_low <= settings.subtitle_font_size <= font_high
        ):
            raise ValueError(f"Subtitle font size must be between {font_low} and {font_high}")
        outline_low, outline_high = SUBTITLE_OUTLINE_RANGE
        outline = _finite_float(settings.subtitle_outline)
        if outline is None or not outline_low <= outline <= outline_high:
            raise ValueError(f"Subtitle outline must be between {outline_low} and {outline_high}")
        if settings.replaygain_mode not in REPLAYGAIN_MODES:
            raise ValueError(f"Unsupported replaygain_mode: {settings.replaygain_mode!r}")
        reader_low, reader_high = READER_FONT_SIZE_RANGE
        if (
            isinstance(settings.reader_font_size, bool)
            or not isinstance(settings.reader_font_size, int)
            or not reader_low <= settings.reader_font_size <= reader_high
        ):
            raise ValueError(f"Reader font size must be between {reader_low} and {reader_high}")
        if (
            isinstance(settings.reader_line_height, bool)
            or settings.reader_line_height not in READER_LINE_HEIGHTS
        ):
            raise ValueError(
                f"Reader line height must be one of {', '.join(map(str, READER_LINE_HEIGHTS))}"
            )
        if (
            isinstance(settings.reader_measure, bool)
            or settings.reader_measure not in READER_MEASURES
        ):
            raise ValueError(
                f"Reader measure must be one of {', '.join(map(str, READER_MEASURES))}"
            )
        if not isinstance(settings.view_state, LibraryFilterState):
            raise ValueError("view_state must be a LibraryFilterState")
        if not isinstance(settings.remember_window_state, bool):
            raise ValueError("remember_window_state must be a boolean")
        if settings.library_view_mode not in LIBRARY_VIEW_MODES:
            raise ValueError(f"Unsupported library_view_mode: {settings.library_view_mode!r}")
        if not isinstance(settings.reader_comic_immersive, bool):
            raise ValueError("reader_comic_immersive must be a boolean")
        if settings.reader_comic_direction not in COMIC_DIRECTIONS:
            raise ValueError(f"reader_comic_direction must be one of {', '.join(COMIC_DIRECTIONS)}")
        if settings.reader_comic_layout not in COMIC_LAYOUTS:
            raise ValueError(f"reader_comic_layout must be one of {', '.join(COMIC_LAYOUTS)}")
        if settings.reader_comic_fit not in COMIC_FITS:
            raise ValueError(f"reader_comic_fit must be one of {', '.join(COMIC_FITS)}")
        if not isinstance(settings.reader_comic_webtoon, bool):
            raise ValueError("reader_comic_webtoon must be a boolean")
        online_sources = normalize_online_metadata_sources(settings.online_metadata_sources)
        tmdb_api_key = normalize_api_key(settings.tmdb_api_key)
        payload = {
            "schema_version": SETTINGS_SCHEMA_VERSION,
            "language": settings.language,
            "theme": settings.theme,
            "proxy_mode": settings.proxy_mode,
            "proxy_url": proxy_url,
            "metadata_cache_ttl_days": settings.metadata_cache_ttl_days,
            "watch_folders": settings.watch_folders,
            "auto_build_fingerprints": settings.auto_build_fingerprints,
            "local_metadata_enabled": settings.local_metadata_enabled,
            "fulltext_search_enabled": settings.fulltext_search_enabled,
            "subtitle_font_size": settings.subtitle_font_size,
            "subtitle_outline": float(settings.subtitle_outline),
            "reader_font_size": settings.reader_font_size,
            "reader_line_height": settings.reader_line_height,
            "reader_measure": settings.reader_measure,
            "replaygain_mode": settings.replaygain_mode,
            "remember_window_state": settings.remember_window_state,
            "library_view_mode": settings.library_view_mode,
            "reader_comic_immersive": settings.reader_comic_immersive,
            "reader_comic_direction": settings.reader_comic_direction,
            "reader_comic_layout": settings.reader_comic_layout,
            "reader_comic_fit": settings.reader_comic_fit,
            "reader_comic_webtoon": settings.reader_comic_webtoon,
            "view_state": settings.view_state.to_dict(),
            "online_metadata_sources": list(online_sources),
        }
        # Persist secrets first: if Credential Manager refuses, no partial
        # settings file is written and the caller sees the failure.  Empty
        # values from a failed read are not proof that the user cleared them.
        if proxy_username or proxy_password:
            self._store_proxy_credentials(
                proxy_username,
                proxy_password,
                preserve_existing_password=True,
            )
        elif delete_missing_proxy_credentials:
            self._store_proxy_credentials("", "")
        if tmdb_api_key:
            self.credential_store.set(TMDB_CREDENTIAL_NAME, tmdb_api_key)
        elif delete_missing_tmdb_credential:
            self.credential_store.delete(TMDB_CREDENTIAL_NAME)
        write_json_atomic(self.path, payload)
