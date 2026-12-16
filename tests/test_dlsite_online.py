from __future__ import annotations

import json

import pytest

from media_library.metadata.dlsite_online import (
    DlsiteFetchError,
    DlsiteOnlineClient,
    DlsiteRateLimited,
    DlsiteUnavailable,
    extract_item_rj_code,
    map_product,
)


def _payload(product_id: str = "RJ01123467", **overrides) -> dict:
    data = {
        "id": product_id,
        "title": "【合成】夜の作品 ～ささやきと癒しの時間～",
        "circle": {"id": "RG12345", "name": "Lusty*Kiss Production"},
        "price": {"amount": 1320, "currency": "JPY"},
        "rating": {"average": 4.7, "count": 123},
        "releaseDate": "2023-12-23",
        "genres": ["ASMR", "淫語", "ASMR", "ささやき"],
        "images": {
            "main": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01124000/"
            "RJ01123467_img_main.jpg",
            "samples": [],
        },
        "workType": "ボイス・ASMR",
        "ageRating": "adult",
        "description": "一行简介<br />第二行简介",
        "url": f"https://www.dlsite.com/maniax/work/=/product_id/{product_id}.html",
    }
    data.update(overrides)
    return data


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def test_map_public_work_extracts_requested_fields() -> None:
    work = map_product(_payload(), requested_id="RJ01123467")

    assert work.product_id == "RJ01123467"
    assert work.title == "【合成】夜の作品 ～ささやきと癒しの時間～"
    assert work.creator == "Lusty*Kiss Production"
    assert work.release_date == "2023-12-23"
    assert work.genres == ("ASMR", "淫語", "ささやき")
    assert work.cover_url == (
        "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01124000/RJ01123467_img_main.jpg"
    )
    assert work.source_url == ("https://www.dlsite.com/maniax/work/=/product_id/RJ01123467.html")
    assert work.work_type == "ボイス・ASMR"
    assert work.description == "一行简介\n第二行简介"

    candidate = work.to_candidate()
    assert candidate.provider_id == "dlsite"
    assert candidate.provider_item_id == "RJ01123467"
    assert candidate.confidence == 100
    assert candidate.reason == "dlsite_product_api"
    assert candidate.title == work.title
    assert candidate.creator == work.creator
    assert candidate.release_date == work.release_date
    assert candidate.description == work.description
    assert candidate.source_url == work.source_url


def test_map_public_work_handles_missing_optional_fields_and_rejects_mismatch() -> None:
    work = map_product(
        {"id": "RJ01123467", "title": "只有标题"},
        requested_id="RJ01123467",
    )
    assert work.creator is None
    assert work.release_date is None
    assert work.description is None
    assert work.genres == ()
    assert work.cover_url is None
    assert work.source_url == ("https://www.dlsite.com/maniax/work/=/product_id/RJ01123467.html")

    with pytest.raises(DlsiteFetchError, match="requested RJ09999999"):
        map_product(_payload(), requested_id="RJ09999999")
    with pytest.raises(DlsiteFetchError, match="no title"):
        map_product({"id": "RJ01123467"}, requested_id="RJ01123467")

    # The public API may carry a Unix timestamp; it must not be returned as text.
    timestamped = map_product(_payload(releaseDate=1703462400), requested_id="RJ01123467")
    assert timestamped.release_date == "2023-12-25"
    assert map_product(_payload(releaseDate=True), requested_id="RJ01123467").release_date is None
    assert (
        map_product(_payload(releaseDate="2023/12/23"), requested_id="RJ01123467").release_date
        == "2023/12/23"
    )


def test_extract_item_rj_code_requires_exactly_one_code() -> None:
    assert extract_item_rj_code("RJ01234567 作品", "RJ01234567 作品.mp3") == "RJ01234567"
    assert extract_item_rj_code("作品 rj01234567", "作品 rj01234567.mp3") == "RJ01234567"
    assert extract_item_rj_code("两个 RJ01234567 RJ02345678", "x.mp3") is None
    assert extract_item_rj_code("没有编号", "普通文件.mp3") is None
    assert extract_item_rj_code("", "RJ12345 太短.mp3") is None


def test_client_fetches_public_api_with_browser_headers() -> None:
    calls: list[tuple[str, dict[str, str]]] = []

    def http_get(url: str, headers) -> tuple[int, bytes]:
        calls.append((url, dict(headers)))
        return 200, _json_bytes(_payload())

    client = DlsiteOnlineClient(min_interval=0, http_get=http_get, locale="ja_JP")
    work = client.fetch_work("rj01123467")

    assert work.product_id == "RJ01123467"
    assert len(calls) == 1
    url, headers = calls[0]
    assert url == "https://dlsite.null-base.com/v1/works/RJ01123467"
    assert headers["User-Agent"].startswith("Mozilla/5.0 ")
    assert headers["Accept"] == "application/json"
    assert "ja" in headers["Accept-Language"].lower()
    assert "Cookie" not in headers


def test_client_retries_home_site_after_404_and_then_reports_unavailable() -> None:
    urls: list[str] = []

    def http_get(url: str, headers) -> tuple[int, bytes]:
        del headers
        urls.append(url)
        if url.endswith("?site=home"):
            return 200, _json_bytes(_payload())
        return 404, b'{"error":{"code":"WORK_NOT_FOUND"}}'

    client = DlsiteOnlineClient(min_interval=0, http_get=http_get)
    assert client.fetch_work("RJ01123467").product_id == "RJ01123467"
    assert urls == [
        "https://dlsite.null-base.com/v1/works/RJ01123467",
        "https://dlsite.null-base.com/v1/works/RJ01123467?site=home",
    ]

    missing_calls: list[str] = []

    def missing(url: str, headers) -> tuple[int, bytes]:
        del headers
        missing_calls.append(url)
        return 404, b'{"error":{"code":"WORK_NOT_FOUND"}}'

    unavailable = DlsiteOnlineClient(min_interval=0, http_get=missing)
    with pytest.raises(DlsiteUnavailable, match="not found"):
        unavailable.fetch_work("RJ09999999")
    assert len(missing_calls) == 2


def test_client_reports_statuses_rate_limits_and_bad_json() -> None:
    def client_for(status: int, body: bytes) -> DlsiteOnlineClient:
        return DlsiteOnlineClient(
            min_interval=0,
            http_get=lambda url, headers: (status, body),
        )

    with pytest.raises(DlsiteRateLimited) as limited:
        client_for(429, b"").fetch_work("RJ01123467")
    assert limited.value.code == "rate_limited"

    with pytest.raises(DlsiteRateLimited) as blocked:
        client_for(403, b"").fetch_work("RJ01123467")
    assert blocked.value.code == "blocked"

    with pytest.raises(DlsiteFetchError, match="HTTP 503"):
        client_for(503, b"").fetch_work("RJ01123467")

    with pytest.raises(DlsiteFetchError, match="invalid JSON"):
        client_for(200, b"<html>not json</html>").fetch_work("RJ01123467")

    with pytest.raises(DlsiteFetchError, match="requested RJ09999999"):
        client_for(200, _json_bytes(_payload())).fetch_work("RJ09999999")


def test_client_rejects_non_rj_ids_without_any_request() -> None:
    requested: list[str] = []

    def http_get(url: str, headers) -> tuple[int, bytes]:
        requested.append(url)
        return 200, b"{}"

    client = DlsiteOnlineClient(min_interval=0, http_get=http_get)
    for product_id in ("BJ01234567", "RJ123", "RJ123456789", "not-a-code"):
        with pytest.raises(DlsiteFetchError, match="Not an RJ product id"):
            client.fetch_work(product_id)
    assert requested == []


def test_client_waits_between_requests_and_site_retry() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    def http_get(url: str, headers) -> tuple[int, bytes]:
        if url.endswith("?site=home"):
            return 200, _json_bytes(_payload())
        return 404, b"{}"

    client = DlsiteOnlineClient(
        min_interval=10.0,
        http_get=http_get,
        sleep=sleep,
        clock=clock,
    )
    assert client.fetch_work("RJ01123467").product_id == "RJ01123467"
    assert sleeps == [pytest.approx(10.0)]


def test_client_resolves_dynamic_system_proxy_and_explicit_override(monkeypatch) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_METADATA_PROXY", raising=False)
    state: dict[str, str] = {}
    monkeypatch.setattr(
        "media_library.metadata.dlsite_online.getproxies",
        lambda: dict(state),
    )
    client = DlsiteOnlineClient(min_interval=0, http_get=lambda url, headers: (200, b"{}"))
    assert client._proxy_map() == {}

    state.update({"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})
    assert client._proxy_map() == {
        "http": "http://127.0.0.1:7890",
        "https": "http://127.0.0.1:7890",
    }

    fixed = DlsiteOnlineClient(
        min_interval=0,
        http_get=lambda url, headers: (200, b"{}"),
        proxy="127.0.0.1:7890",
    )
    assert fixed._proxy_map() == {
        "http": "http://127.0.0.1:7890",
        "https": "http://127.0.0.1:7890",
    }
    direct = DlsiteOnlineClient(
        min_interval=0,
        http_get=lambda url, headers: (200, b"{}"),
        proxy="none",
    )
    assert direct._proxy_map() == {}


def test_client_downloads_cover_bytes_and_maps_cdn_statuses() -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def ok(url: str, headers) -> tuple[int, bytes]:
        seen.append((url, dict(headers)))
        return 200, b"fake-image-bytes"

    client = DlsiteOnlineClient(min_interval=0, http_get=ok)
    assert client.download_cover("//img.dlsite.jp/a.jpg") == b"fake-image-bytes"
    assert seen[0][0] == "https://img.dlsite.jp/a.jpg"
    assert seen[0][1]["Referer"] == "https://www.dlsite.com/"
    assert "Cookie" not in seen[0][1]

    blocked = DlsiteOnlineClient(min_interval=0, http_get=lambda url, headers: (403, b""))
    with pytest.raises(DlsiteRateLimited) as excinfo:
        blocked.download_cover("https://img.dlsite.jp/a.jpg")
    assert excinfo.value.code == "blocked"

    with pytest.raises(DlsiteFetchError, match="Invalid"):
        client.download_cover("file:///c:/secret.jpg")


def test_client_proxy_modes_custom_and_set_proxy(monkeypatch) -> None:
    monkeypatch.delenv("MEDIA_LIBRARY_METADATA_PROXY", raising=False)
    client = DlsiteOnlineClient(
        min_interval=0,
        http_get=lambda url, headers: (200, b"{}"),
        proxy_mode="custom",
        proxy_url="127.0.0.1:7891",
    )
    assert client._proxy_map() == {
        "http": "http://127.0.0.1:7891",
        "https": "http://127.0.0.1:7891",
    }
    client.set_proxy("none", "")
    assert client._proxy_map() == {}
    client.set_proxy("custom", "http://127.0.0.1:7892")
    assert client._proxy_map()["https"] == "http://127.0.0.1:7892"
    with pytest.raises(ValueError):
        client.set_proxy("custom", "")
    with pytest.raises(ValueError):
        client.set_proxy("neon", "")


def test_env_proxy_takes_priority_over_settings(monkeypatch) -> None:
    monkeypatch.setenv("MEDIA_LIBRARY_METADATA_PROXY", "http://127.0.0.1:7999")
    client = DlsiteOnlineClient(
        min_interval=0,
        http_get=lambda url, headers: (200, b"{}"),
        proxy_mode="none",
    )
    assert client._proxy_map() == {
        "http": "http://127.0.0.1:7999",
        "https": "http://127.0.0.1:7999",
    }
    monkeypatch.setenv("MEDIA_LIBRARY_METADATA_PROXY", "none")
    assert client._proxy_map() == {}


def test_check_connection_reports_success_and_failure() -> None:
    urls: list[str] = []

    def ok(url: str, headers) -> tuple[int, bytes]:
        urls.append(url)
        return 200, b"{}"

    client = DlsiteOnlineClient(min_interval=0, http_get=ok)
    assert client.check_connection() == (True, "HTTP 200")
    assert urls == ["https://dlsite.null-base.com/v1/works/RJ01123467"]

    for status, expected in ((404, (True, "HTTP 404")), (429, (False, "HTTP 429 (rate limited)"))):
        client = DlsiteOnlineClient(
            min_interval=0, http_get=lambda url, headers, value=status: (value, b"")
        )
        assert client.check_connection() == expected

    def fail(url: str, headers) -> tuple[int, bytes]:
        raise OSError("connection refused")

    client = DlsiteOnlineClient(min_interval=0, http_get=fail)
    ok_result, detail = client.check_connection()
    assert ok_result is False
    assert "connection refused" in detail
