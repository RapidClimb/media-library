from __future__ import annotations

import socket
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest
from PIL import Image

from media_library.metadata import url_safety
from media_library.metadata.dlsite_online import (
    DlsiteFetchError,
    DlsiteOnlineClient,
    DlsiteWork,
    map_product,
)
from media_library.metadata.models import MetadataCandidate
from media_library.metadata.online_sources import OnlineMetadataProvider, SteamProvider
from media_library.metadata.url_safety import (
    STEAM_COVER_HOSTS,
    UrlSafetyError,
    _GuardedRedirectHandler,
    cover_url_validator,
    ensure_public_host,
    guarded_opener,
    host_matches,
    normalize_cover_url,
    open_cover_url,
    open_public_https_url,
    validate_cover_url,
    validate_https_url,
)
from media_library.update_check import LATEST_RELEASE_API_URL, UpdateChecker, UpdateCheckError


class _FakeProvider(OnlineMetadataProvider):
    provider_id = "fake"
    display_name = "Fake"
    min_interval_seconds = 0
    cover_hosts = ("example.org",)


def _png_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (32, 32), (30, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def _addrinfo(ip: str) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
    if ":" in ip:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, 443, 0, 0))]
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]


def _dlsite_payload(cover: object) -> dict[str, object]:
    return {"id": "RJ01234567", "title": "Work", "images": {"main": cover}}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://img.dlsite.jp/a.jpg", "https://img.dlsite.jp/a.jpg"),
        ("HTTPS://IMG.DLSITE.JP/a.jpg", "https://img.dlsite.jp/a.jpg"),
        ("  https://img.dlsite.jp/a.jpg?x=1  ", "https://img.dlsite.jp/a.jpg?x=1"),
        ("https://img.dlsite.jp:443/a.jpg", "https://img.dlsite.jp/a.jpg"),
        ("https://img.dlsite.jp", "https://img.dlsite.jp/"),
    ],
)
def test_validate_https_url_canonicalizes_safe_urls(raw: str, expected: str) -> None:
    assert validate_https_url(raw) == expected


def test_protocol_relative_cover_urls_are_upgraded_only_when_allowed() -> None:
    with pytest.raises(UrlSafetyError):
        validate_https_url("//img.dlsite.jp/a.jpg")
    assert validate_https_url("//img.dlsite.jp/a.jpg", allow_protocol_relative=True) == (
        "https://img.dlsite.jp/a.jpg"
    )
    assert validate_cover_url("dlsite", "//img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert normalize_cover_url("dlsite", "//img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        None,
        123,
        "http://img.dlsite.jp/a.jpg",
        "ftp://img.dlsite.jp/a.jpg",
        "file:///C:/secret.jpg",
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "https://img.dlsite.jp.evil.example/a.jpg",
        "https://evilimg.dlsite.jp/a.jpg",
        "https://evil.example/a.jpg",
        "https://localhost/a.jpg",
        "https://127.0.0.1/a.jpg",
        "https://[::1]/a.jpg",
        "https://2130706433/a.jpg",
        "https://user:pass@img.dlsite.jp/a.jpg",
        "https://img.dlsite.jp@evil.example/a.jpg",
        "https://img.dlsite.jp:8443/a.jpg",
        "https://img.dlsite.jp/a.jpg#frag",
        "https://img.dlsite.jp/a b.jpg",
        "https://img.dlsite.jp/a\r\nX: y",
        "https://img.dlsite.jp/\\evil",
        "https://img.dlsite.jp./a.jpg",
        "https://img。dlsite.jp/a.jpg",
        "https://img.dlsite.jp/" + ("a" * 3000),
    ],
)
def test_cover_url_rejects_unsafe_or_malformed_values(raw: object) -> None:
    with pytest.raises(UrlSafetyError):
        validate_cover_url("dlsite", raw)
    assert normalize_cover_url("dlsite", raw) is None


def test_cover_host_allowlist_rules() -> None:
    assert host_matches("shared.akamai.steamstatic.com", STEAM_COVER_HOSTS)
    assert host_matches("steamcdn-a.akamaihd.net", STEAM_COVER_HOSTS)
    assert not host_matches("steamstatic.com", STEAM_COVER_HOSTS)
    assert not host_matches("evilsteamstatic.com", STEAM_COVER_HOSTS)
    assert not host_matches("shared.akamai.steamstatic.com.evil.example", STEAM_COVER_HOSTS)
    assert (
        validate_cover_url("steam", "https://shared.akamai.steamstatic.com/store/header.jpg")
        == "https://shared.akamai.steamstatic.com/store/header.jpg"
    )
    assert validate_cover_url("steam", "https://steamcdn-a.akamaihd.net/x.jpg").startswith(
        "https://steamcdn-a.akamaihd.net/"
    )
    with pytest.raises(UrlSafetyError):
        validate_cover_url("steam", "https://evil.example/x.jpg")
    with pytest.raises(UrlSafetyError):
        validate_cover_url("steam", "https://shared.akamai.steamstatic.com/x.jpg", allowed_hosts=())
    with pytest.raises(UrlSafetyError, match="allowlist"):
        validate_cover_url("unknown", "https://example.org/x.jpg")


def test_candidate_cover_url_enforces_strict_policy() -> None:
    valid = MetadataCandidate(
        "steam",
        "10",
        80,
        "test",
        cover_url="https://shared.akamai.steamstatic.com/x.jpg",
    )
    assert valid.cover_url is not None
    assert (
        MetadataCandidate(
            "custom", "1", 50, "test", cover_url="https://example.org/cover.jpg"
        ).cover_url
        == "https://example.org/cover.jpg"
    )
    for bad in (
        "http://shared.akamai.steamstatic.com/x.jpg",
        "https://evil.example/x.jpg",
        "//shared.akamai.steamstatic.com/x.jpg",
        "https://user@shared.akamai.steamstatic.com/x.jpg",
        "https://127.0.0.1/x.jpg",
    ):
        with pytest.raises(ValueError):
            MetadataCandidate("steam", "10", 80, "test", cover_url=bad)


def test_provider_candidate_sanitizes_untrusted_cover_urls() -> None:
    provider = SteamProvider()
    common = {
        "item_id": "10",
        "confidence": 50,
        "reason": "test",
        "source_url": "https://store.steampowered.com/app/10/",
        "title": "Portal 2",
    }
    valid = provider._candidate(**common, cover_url="//shared.akamai.steamstatic.com/x.jpg")
    assert valid.cover_url == "https://shared.akamai.steamstatic.com/x.jpg"
    assert provider._candidate(**common, cover_url="http://img.example/x.jpg").cover_url is None
    assert provider._candidate(**common, cover_url="https://evil.example/x.jpg").cover_url is None


def test_cache_cover_revalidates_provider_and_host(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []

    def fetch(method: str, url: str, headers, body) -> tuple[int, bytes]:
        del headers, body
        assert method == "GET"
        seen.append((method, url))
        return 200, _png_bytes()

    candidate = MetadataCandidate(
        "fake", "item-1", 80, "test", cover_url="https://example.org/cover.png"
    )
    provider = _FakeProvider(http_request=fetch, min_interval=0)
    destination = provider.cache_cover(candidate, tmp_path)
    assert destination is not None and destination.is_file()
    assert seen == [("GET", "https://example.org/cover.png")]

    seen.clear()
    mismatched = MetadataCandidate(
        "example", "item-2", 80, "test", cover_url="https://example.org/cover.png"
    )
    assert provider.cache_cover(mismatched, tmp_path) is None
    assert seen == []

    narrow = _FakeProvider(http_request=fetch, min_interval=0)
    narrow.cover_hosts = ("other.example",)
    assert narrow.cache_cover(candidate, tmp_path) is None
    assert seen == []


def test_dlsite_cover_urls_are_sanitized_and_downloads_are_restricted() -> None:
    for raw in (
        "https://img.dlsite.jp/main.jpg",
        "//img.dlsite.jp/main.jpg",
        "HTTPS://IMG.DLSITE.JP:443/main.jpg",
    ):
        work = map_product(_dlsite_payload(raw), requested_id="RJ01234567")
        assert work.cover_url == "https://img.dlsite.jp/main.jpg"
    for raw in (
        "http://img.dlsite.jp/main.jpg",
        "https://evil.example/main.jpg",
        "https://user@img.dlsite.jp/main.jpg",
        "https://img.dlsite.jp/main.jpg#frag",
        "https://127.0.0.1/main.jpg",
    ):
        assert map_product(_dlsite_payload(raw), requested_id="RJ01234567").cover_url is None
    assert (
        DlsiteWork.from_payload(
            {"product_id": "RJ01234567", "title": "Work", "cover_url": "https://evil.example/x.jpg"}
        ).cover_url
        is None
    )
    assert (
        DlsiteWork.from_payload(
            {"product_id": "RJ01234567", "title": "Work", "cover_url": "//img.dlsite.jp/x.jpg"}
        ).cover_url
        == "https://img.dlsite.jp/x.jpg"
    )

    calls: list[str] = []

    def fake_get(url: str, headers) -> tuple[int, bytes]:
        del headers
        calls.append(url)
        return 200, b"cover-bytes"

    client = DlsiteOnlineClient(min_interval=0, http_get=fake_get)
    assert client.download_cover("//img.dlsite.jp/a.jpg") == b"cover-bytes"
    assert calls == ["https://img.dlsite.jp/a.jpg"]
    calls.clear()
    for bad in (
        "http://img.dlsite.jp/a.jpg",
        "https://evil.example/a.jpg",
        "https://user@img.dlsite.jp/a.jpg",
        "https://img.dlsite.jp:8443/a.jpg",
        "https://127.0.0.1/a.jpg",
        "javascript:alert(1)",
    ):
        with pytest.raises(DlsiteFetchError, match="Invalid"):
            client.download_cover(bad)
    assert calls == []


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",
    ],
)
def test_ensure_public_host_rejects_non_public_addresses(monkeypatch, ip: str) -> None:
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo(ip))
    with pytest.raises(UrlSafetyError):
        ensure_public_host("img.dlsite.jp")


def test_ensure_public_host_accepts_public_and_rejects_mixed_or_failed(monkeypatch) -> None:
    monkeypatch.setattr(
        url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("93.184.216.34")
    )
    ensure_public_host("img.dlsite.jp")
    monkeypatch.setattr(
        url_safety.socket,
        "getaddrinfo",
        lambda *a, **k: _addrinfo("93.184.216.34") + _addrinfo("127.0.0.1"),
    )
    with pytest.raises(UrlSafetyError):
        ensure_public_host("img.dlsite.jp")

    def fail(*args, **kwargs):
        del args, kwargs
        raise socket.gaierror("dns failure")

    monkeypatch.setattr(url_safety.socket, "getaddrinfo", fail)
    with pytest.raises(UrlSafetyError):
        ensure_public_host("img.dlsite.jp")
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: [])
    with pytest.raises(UrlSafetyError):
        ensure_public_host("img.dlsite.jp")
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("not-an-ip"))
    with pytest.raises(UrlSafetyError):
        ensure_public_host("img.dlsite.jp")


def test_default_transports_reject_loopback_dns(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("127.0.0.1"))
    candidate = MetadataCandidate(
        "steam",
        "10",
        80,
        "test",
        cover_url="https://shared.akamai.steamstatic.com/x.jpg",
    )
    provider = SteamProvider(min_interval=0)
    assert provider.cache_cover(candidate, tmp_path) is None

    client = DlsiteOnlineClient(min_interval=0)
    with pytest.raises(DlsiteFetchError, match="blocked"):
        client.download_cover("https://img.dlsite.jp/a.jpg")


def test_api_and_update_transports_reject_non_public_or_plain_http(monkeypatch) -> None:
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("127.0.0.1"))
    provider = SteamProvider(min_interval=0)
    with pytest.raises(UrlSafetyError):
        provider._default_http_request(
            "GET", "https://store.steampowered.com/api/storesearch/", {}, None
        )
    client = DlsiteOnlineClient(min_interval=0)
    with pytest.raises(UrlSafetyError):
        client._default_http_get("https://dlsite.null-base.com/v1/works/RJ01123467", {})
    checker = UpdateChecker(current_version="1.16.8")
    with pytest.raises(UpdateCheckError) as excinfo:
        checker.check()
    assert excinfo.value.code == "network"

    monkeypatch.setattr(
        url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("93.184.216.34")
    )
    with pytest.raises(UrlSafetyError):
        provider._default_http_request("GET", "http://store.steampowered.com/api/", {}, None)
    with pytest.raises(UrlSafetyError):
        client._default_http_get("https://evil.example/v1/works/RJ01123467", {})
    assert LATEST_RELEASE_API_URL.startswith("https://api.github.com/")


def test_invalid_metadata_proxy_env_is_ignored(monkeypatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_METADATA_PROXY", "ftp://bad-proxy")
    assert SteamProvider(min_interval=0)._proxy_map() == {}
    client = DlsiteOnlineClient(min_interval=0, http_get=lambda url, headers: (200, b"{}"))
    assert client._proxy_map() == {}


def test_proxy_aware_validators_delegate_dns_only_for_proxied_requests(monkeypatch) -> None:
    resolved: list[str] = []
    bypassed = False
    monkeypatch.setattr(url_safety, "proxy_bypass", lambda host: bypassed)
    proxies = {"HTTPS": "http://proxy.example:8080"}
    validate = cover_url_validator("dlsite", resolve_host=resolved.append, proxy_map=proxies)

    assert validate("https://img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert resolved == []
    for bad in (
        "http://img.dlsite.jp/a.jpg",
        "https://evil.example/a.jpg",
        "https://user@img.dlsite.jp/a.jpg",
        "https://img.dlsite.jp:8443/a.jpg",
    ):
        with pytest.raises(UrlSafetyError):
            validate(bad)
    assert resolved == []

    bypassed = True
    assert validate("https://img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert resolved == ["img.dlsite.jp"]

    bypassed = False
    http_only = cover_url_validator(
        "dlsite", resolve_host=resolved.append, proxy_map={"http": "http://proxy.example:8080"}
    )
    assert http_only("https://img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert resolved == ["img.dlsite.jp", "img.dlsite.jp"]

    direct = cover_url_validator("dlsite", resolve_host=resolved.append)
    assert direct("https://img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert resolved == ["img.dlsite.jp", "img.dlsite.jp", "img.dlsite.jp"]


def test_proxied_transports_skip_local_dns_but_bypassed_requests_stay_guarded(
    monkeypatch,
) -> None:
    dns_calls: list[str] = []

    def unavailable_local_dns(host: str, *args, **kwargs) -> list[tuple]:
        del args, kwargs
        dns_calls.append(host)
        raise socket.gaierror("local DNS unavailable")

    monkeypatch.setattr(url_safety.socket, "getaddrinfo", unavailable_local_dns)
    proxied = {"img.dlsite.jp": False, "api.github.com": False}
    monkeypatch.setattr(url_safety, "proxy_bypass", lambda host: proxied.get(host, False))

    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def read(self, amount: int = -1) -> bytes:
            captured["read_amount"] = amount
            return b"abcdef"[:amount]

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    class FakeOpener:
        def open(self, request, timeout=None):
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse()

    def fake_opener(proxy_map, *, validate):
        captured["proxy_map"] = proxy_map
        captured["validate"] = validate
        return FakeOpener()

    monkeypatch.setattr(url_safety, "guarded_opener", fake_opener)
    proxy_map = {"https": "http://proxy.example:8080"}
    status, payload = open_cover_url(
        provider_id="dlsite",
        url="https://img.dlsite.jp/a.jpg",
        headers={},
        timeout=1.0,
        proxy_map=proxy_map,
        max_bytes=3,
    )
    assert (status, payload) == (200, b"abcd")
    assert dns_calls == []
    assert captured["proxy_map"] == proxy_map
    assert captured["request"].full_url == "https://img.dlsite.jp/a.jpg"
    assert captured["request"].host == "img.dlsite.jp"

    status, payload = open_public_https_url(
        url="https://api.github.com/repos/RapidClimb/media-library/releases/latest",
        headers={},
        timeout=1.0,
        proxy_map=proxy_map,
        max_bytes=4,
    )
    assert (status, payload) == (200, b"abcde")
    assert dns_calls == []

    proxied["img.dlsite.jp"] = True
    with pytest.raises(UrlSafetyError, match="Could not resolve host"):
        open_cover_url(
            provider_id="dlsite",
            url="https://img.dlsite.jp/a.jpg",
            headers={},
            timeout=1.0,
            proxy_map=proxy_map,
            max_bytes=3,
        )
    assert dns_calls == ["img.dlsite.jp"]


def test_redirect_validator_and_handler_reject_unsafe_targets() -> None:
    resolved: list[str] = []
    validate = cover_url_validator("dlsite", resolve_host=resolved.append)
    assert validate("https://img.dlsite.jp/a.jpg") == "https://img.dlsite.jp/a.jpg"
    assert resolved == ["img.dlsite.jp"]
    for bad in (
        "http://img.dlsite.jp/a.jpg",
        "https://evil.example/a.jpg",
        "https://user:pass@img.dlsite.jp/a.jpg",
        "https://img.dlsite.jp:8443/a.jpg",
        "https://127.0.0.1/a.jpg",
    ):
        with pytest.raises(UrlSafetyError):
            validate(bad)

    handler = _GuardedRedirectHandler(validate)
    req = url_safety.Request("https://img.dlsite.jp/start.jpg")
    with pytest.raises(UrlSafetyError, match="Redirect rejected"):
        handler.redirect_request(req, None, 302, "Found", None, "http://img.dlsite.jp/a.jpg")
    with pytest.raises(UrlSafetyError, match="Redirect rejected"):
        handler.redirect_request(req, None, 302, "Found", None, "https://evil.example/a.jpg")
    redirected = handler.redirect_request(req, None, 302, "Found", None, "//img.dlsite.jp/next.jpg")
    assert redirected is not None and redirected.full_url == "https://img.dlsite.jp/next.jpg"

    opener = guarded_opener({"https": "http://127.0.0.1:8080"}, validate=validate)
    handler_types = {type(item) for item in opener.handlers}
    assert _GuardedRedirectHandler in handler_types
    assert url_safety.HTTPRedirectHandler not in handler_types


def test_open_cover_url_guards_before_network_and_reads_bounded(monkeypatch) -> None:
    monkeypatch.setattr(url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("127.0.0.1"))
    with pytest.raises(UrlSafetyError):
        open_cover_url(
            provider_id="dlsite",
            url="https://img.dlsite.jp/a.jpg",
            headers={},
            timeout=0.1,
            proxy_map={},
            max_bytes=16,
        )
    with pytest.raises(UrlSafetyError, match="allowlist"):
        open_cover_url(
            provider_id="unknown",
            url="https://example.org/a.jpg",
            headers={},
            timeout=1.0,
            proxy_map={},
            max_bytes=16,
        )
    with pytest.raises(UrlSafetyError):
        open_cover_url(
            provider_id="dlsite",
            url="http://img.dlsite.jp/a.jpg",
            headers={},
            timeout=1.0,
            proxy_map={},
            max_bytes=16,
        )

    monkeypatch.setattr(
        url_safety.socket, "getaddrinfo", lambda *a, **k: _addrinfo("93.184.216.34")
    )
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __init__(self, payload: bytes) -> None:
            self.payload = payload
            self.read_args: list[int] = []

        def read(self, amount: int = -1) -> bytes:
            self.read_args.append(amount)
            return self.payload[:amount]

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    class FakeOpener:
        def __init__(self, validate) -> None:
            self.validate = validate
            self.responses: list[object] = [FakeResponse(b"abcdef")]

        def open(self, request, timeout=None):
            captured["request"] = request
            captured["timeout"] = timeout
            captured["validate"] = self.validate
            result = self.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

    def fake_opener(proxy_map, *, validate):
        captured["proxy_map"] = proxy_map
        return FakeOpener(validate)

    monkeypatch.setattr(url_safety, "guarded_opener", fake_opener)
    status, payload = open_cover_url(
        provider_id="dlsite",
        url="//img.dlsite.jp/a.jpg",
        headers={"Accept": "image/*"},
        timeout=0.1,
        proxy_map={"https": "http://proxy.example:8080"},
        max_bytes=3,
    )
    assert status == 200 and payload == b"abcd"
    request = captured["request"]
    assert isinstance(request, url_safety.Request)
    assert request.full_url == "https://img.dlsite.jp/a.jpg"
    assert request.get_header("Accept") == "image/*"
    assert captured["timeout"] == 1.0
    assert captured["proxy_map"] == {"https": "http://proxy.example:8080"}
    validate = captured["validate"]
    assert callable(validate)
    with pytest.raises(UrlSafetyError):
        validate("https://evil.example/a.jpg")
    with pytest.raises(UrlSafetyError):
        validate("http://img.dlsite.jp/a.jpg")

    opener = FakeOpener(validate)
    opener.responses = [
        HTTPError("https://img.dlsite.jp/a.jpg", 403, "Forbidden", None, BytesIO(b"denied"))
    ]
    monkeypatch.setattr(url_safety, "guarded_opener", lambda proxy_map, *, validate: opener)
    assert open_cover_url(
        provider_id="dlsite",
        url="https://img.dlsite.jp/a.jpg",
        headers={},
        timeout=5.0,
        proxy_map={},
        max_bytes=64,
    ) == (403, b"denied")
