"""Cross-provider outbound HTTP policy and update-check host allowlists."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from media_library import update_check
from media_library.metadata import dlsite_online, online_sources, url_safety
from media_library.metadata.dlsite_online import DlsiteOnlineClient
from media_library.metadata.online_sources import (
    BangumiProvider,
    SteamProvider,
    TmdbProvider,
    VndbProvider,
)
from media_library.metadata.url_safety import UrlSafetyError, _GuardedRedirectHandler
from media_library.update_check import (
    LATEST_RELEASE_API_URL,
    RELEASES_PAGE_URL,
    UpdateChecker,
)

ASSET_URL = (
    "https://github.com/RapidClimb/media-library/releases/download/v1.17.3/"
    "MediaLibrary-Setup-1.17.3.exe"
)
CDN_URL = "https://release-assets.githubusercontent.com/github-production-release-asset/1/file"


def _capture_transport(monkeypatch, module, attribute: str) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []

    def fake(**kwargs):
        calls.append(kwargs)
        return 200, b"{}"

    monkeypatch.setattr(module, attribute, fake)
    return calls


def test_update_check_transport_passes_explicit_host_allowlist(monkeypatch) -> None:
    calls = _capture_transport(monkeypatch, update_check, "open_public_https_url")
    checker = UpdateChecker(current_version="1.17.2")
    checker._default_http_request("GET", LATEST_RELEASE_API_URL, {})
    checker._default_http_request("GET", ASSET_URL, {})

    assert len(calls) == 2
    api_hosts = calls[0].get("allowed_hosts")
    asset_hosts = calls[1].get("allowed_hosts")
    assert api_hosts is not None and "api.github.com" in tuple(api_hosts)
    assert "github.com" not in tuple(api_hosts)
    assert asset_hosts is not None
    assert "github.com" in tuple(asset_hosts)
    assert "release-assets.githubusercontent.com" in tuple(asset_hosts)
    assert "evil.example" not in tuple(asset_hosts)


@pytest.mark.parametrize(
    ("provider_factory", "url", "expected_host"),
    [
        (
            lambda: SteamProvider(min_interval=0),
            "https://store.steampowered.com/api/",
            "store.steampowered.com",
        ),
        (
            lambda: BangumiProvider(min_interval=0),
            "https://api.bgm.tv/search/subject/1",
            "api.bgm.tv",
        ),
        (lambda: VndbProvider(min_interval=0), "https://api.vndb.org/kana/vn", "api.vndb.org"),
        (
            lambda: TmdbProvider(min_interval=0),
            "https://api.themoviedb.org/3/search/multi",
            "api.themoviedb.org",
        ),
    ],
)
def test_metadata_provider_transports_keep_their_api_allowlists(
    monkeypatch, provider_factory, url: str, expected_host: str
) -> None:
    calls = _capture_transport(monkeypatch, online_sources, "open_public_https_url")
    provider = provider_factory()
    status, payload = provider._default_http_request("GET", url, {}, None)
    assert (status, payload) == (200, b"{}")
    assert len(calls) == 1
    allowed = tuple(calls[0]["allowed_hosts"] or ())
    assert expected_host in allowed
    assert "evil.example" not in allowed


def test_dlsite_transport_keeps_its_api_allowlist(monkeypatch) -> None:
    calls = _capture_transport(monkeypatch, dlsite_online, "open_public_https_url")
    client = DlsiteOnlineClient(min_interval=0)
    assert client._default_http_get("https://dlsite.null-base.com/v1/works/RJ01123467", {}) == (
        200,
        b"{}",
    )
    assert len(calls) == 1
    allowed = tuple(calls[0]["allowed_hosts"] or ())
    assert "dlsite.null-base.com" in allowed
    assert "evil.example" not in allowed


def test_update_check_validator_is_applied_to_initial_url_and_every_redirect(
    monkeypatch,
) -> None:
    captured: list[dict[str, object]] = []

    class FakeResponse:
        status = 200

        def read(self, amount: int = -1) -> bytes:
            return b"ok"[:amount]

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    class FakeOpener:
        def __init__(self, validate) -> None:
            self.validate = validate

        def open(self, request, timeout=None):
            del timeout
            captured.append({"request": request, "validate": self.validate})
            return FakeResponse()

    monkeypatch.setattr(
        url_safety,
        "guarded_opener",
        lambda proxy_map, *, validate: FakeOpener(validate),
    )
    monkeypatch.setattr(url_safety, "proxy_bypass", lambda host: False)
    monkeypatch.setattr(url_safety, "ensure_public_host", lambda host: None)

    checker = UpdateChecker(current_version="1.17.2")
    checker._default_http_request("GET", ASSET_URL, {})
    asset_validate = captured[0]["validate"]
    assert callable(asset_validate)
    assert asset_validate(ASSET_URL) == ASSET_URL
    assert asset_validate(CDN_URL) == CDN_URL
    for bad in (
        "https://evil.example/file",
        "https://release-assets.githubusercontent.com.evil.example/file",
        "http://release-assets.githubusercontent.com/file",
        "https://release-assets.githubusercontent.com:8443/file",
        "https://user:pass@release-assets.githubusercontent.com/file",
        "https://127.0.0.1/file",
        "https://release-assets.githubusercontent.com./file",
    ):
        with pytest.raises(UrlSafetyError):
            asset_validate(bad)

    redirect = _GuardedRedirectHandler(asset_validate)
    request = url_safety.Request(ASSET_URL)
    accepted = redirect.redirect_request(request, None, 302, "Found", None, CDN_URL)
    assert accepted is not None and accepted.full_url == CDN_URL
    with pytest.raises(UrlSafetyError, match="Redirect rejected"):
        redirect.redirect_request(request, None, 302, "Found", None, "https://evil.example/x")

    checker._default_http_request("GET", LATEST_RELEASE_API_URL, {})
    api_validate = captured[1]["validate"]
    assert callable(api_validate)
    assert api_validate(LATEST_RELEASE_API_URL) == LATEST_RELEASE_API_URL
    with pytest.raises(UrlSafetyError):
        api_validate(CDN_URL)
    assert url_safety.validate_https_url(RELEASES_PAGE_URL, allowed_hosts=("github.com",))


def test_redirect_handler_enforces_redirect_count_and_bounds() -> None:
    assert _GuardedRedirectHandler.max_redirections == url_safety.MAX_REDIRECTS == 10


def test_no_module_bypasses_url_safety_with_raw_urllib_requests() -> None:
    source_root = Path(__file__).resolve().parents[1] / "src" / "media_library"
    pattern = re.compile(r"\b(?:urlopen|build_opener|Request)\s*\(")
    offenders: list[str] = []
    for path in source_root.rglob("*.py"):
        if path.name == "url_safety.py":
            continue
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(path.relative_to(source_root)))
    assert offenders == []
