from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_library.metadata.dlsite_online import (
    DlsiteFetchError,
    DlsiteOnlineClient,
    DlsiteRateLimited,
    DlsiteUnavailable,
    extract_item_rj_code,
    map_product,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dlsite"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _payload(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_map_product_extracts_requested_fields_from_voice_fixture() -> None:
    fixture = _fixture("api_voice_en.json")
    work = map_product(fixture["data"], requested_id="RJ01005844")

    assert work.product_id == "RJ01005844"
    assert work.title == (
        "(17-Hour ASMR) Soothing Girl Helps You Sleep Immediately "
        "(Ear Cleaning, Massage, Whispering)"
    )
    assert work.creator == "Patra Suou"
    assert work.release_date == "2023-05-26"
    assert work.genres == (
        "ASMR",
        "VTuber",
        "Healing",
        "Wholesome",
        "Binaural",
        "Ear Cleaning",
        "Whispering",
    )
    assert work.cover_url == (
        "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01006000/RJ01005844_img_main.jpg"
    )
    assert work.source_url == "https://www.dlsite.com/home/work/=/product_id/RJ01005844.html"
    assert work.work_type == "Voice / ASMR"
    assert work.site_id == "home"
    assert work.description is not None
    assert "Superior audio with warmth" in work.description
    assert "Track List" in work.description
    assert "<br" not in work.description
    assert "<h3>" not in work.description
    assert len(work.description) <= 6000

    candidate = work.to_candidate()
    assert candidate.provider_id == "dlsite"
    assert candidate.provider_item_id == "RJ01005844"
    assert candidate.confidence == 100
    assert candidate.reason == "dlsite_product_api"
    assert candidate.title == work.title
    assert candidate.creator == "Patra Suou"
    assert candidate.release_date == "2023-05-26"
    assert candidate.description == work.description
    assert candidate.source_url == work.source_url


def test_map_product_track_list_uses_plain_text_and_jst_date() -> None:
    fixture = _fixture("api_tracklist_en.json")
    work = map_product(fixture["data"], requested_id="RJ01638386")
    assert work.release_date == "2026-06-21"
    assert work.description is not None
    assert "\n- " in work.description
    assert "<li>" not in work.description
    assert len(work.genres) == 8


def test_map_product_rejects_a_different_product_id() -> None:
    fixture = _fixture("api_voice_en.json")
    with pytest.raises(DlsiteFetchError, match="requested RJ09999999"):
        map_product(fixture["data"], requested_id="RJ09999999")


def test_extract_item_rj_code_requires_exactly_one_code() -> None:
    assert extract_item_rj_code("RJ01234567 作品", "RJ01234567 作品.mp3") == "RJ01234567"
    assert extract_item_rj_code("作品 rj01234567", "作品 rj01234567.mp3") == "RJ01234567"
    assert extract_item_rj_code("两个 RJ01234567 RJ02345678", "x.mp3") is None
    assert extract_item_rj_code("没有编号", "普通文件.mp3") is None
    assert extract_item_rj_code("", "RJ12345 太短.mp3") is None


def test_client_retries_with_the_site_named_by_the_api() -> None:
    calls: list[tuple[str, dict[str, str]]] = []
    wrong_site = _payload("api_wrong_site.json")

    def http_get(url: str, headers) -> tuple[int, bytes]:
        calls.append((url, dict(headers)))
        if "/api/product/maniax/" in url:
            return 200, wrong_site
        return 200, _payload("api_voice_en.json")

    client = DlsiteOnlineClient(min_interval=0, http_get=http_get, locale="ja_JP")
    work = client.fetch_work("rj01005844")

    assert work.product_id == "RJ01005844"
    assert len(calls) == 2
    first_url, first_headers = calls[0]
    second_url, _ = calls[1]
    assert first_url.startswith(
        "https://www.dlsite.com/api/product/maniax/fetchProduct/RJ01005844?"
    )
    assert "product_id=RJ01005844" in first_url
    assert "product_type=work" in first_url
    assert "locale=ja_JP" in first_url
    assert second_url.startswith(
        "https://www.dlsite.com/api/product/girls/fetchProduct/RJ01005844?"
    )
    assert first_headers["Cookie"] == "locale=ja_JP; loginchecked=1"
    assert first_headers["User-Agent"].startswith("Mozilla/5.0 ")


def test_client_reports_unavailable_region_and_rate_limit_answers() -> None:
    def client_for(status: int, body: bytes) -> DlsiteOnlineClient:
        return DlsiteOnlineClient(
            min_interval=0,
            http_get=lambda url, headers: (status, body),
        )

    with pytest.raises(DlsiteUnavailable, match="販売されていません") as not_found:
        client_for(200, _payload("api_not_found.json")).fetch_work("RJ01481010")
    assert not_found.value.code == "unavailable"

    with pytest.raises(DlsiteUnavailable, match="not found"):
        client_for(404, b"").fetch_work("RJ01481010")

    with pytest.raises(DlsiteUnavailable, match="restricted"):
        client_for(200, _payload("api_hidden_by_country.json")).fetch_work("RJ01099639")

    with pytest.raises(DlsiteRateLimited) as limited:
        client_for(429, b"").fetch_work("RJ01481010")
    assert limited.value.code == "rate_limited"

    with pytest.raises(DlsiteRateLimited) as blocked:
        client_for(403, b"").fetch_work("RJ01481010")
    assert blocked.value.code == "blocked"

    with pytest.raises(DlsiteFetchError, match="without JSON"):
        client_for(200, b"<html>not json</html>").fetch_work("RJ01481010")


def test_client_does_not_loop_when_wrong_site_repeats() -> None:
    calls = 0

    def http_get(url: str, headers) -> tuple[int, bytes]:
        nonlocal calls
        del url, headers
        calls += 1
        return 200, _payload("api_wrong_site.json")

    client = DlsiteOnlineClient(min_interval=0, http_get=http_get)
    with pytest.raises(DlsiteFetchError, match="rejected"):
        client.fetch_work("RJ01723044")
    assert calls == 2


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


def test_client_waits_between_requests_including_site_retry() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    def http_get(url: str, headers) -> tuple[int, bytes]:
        if "/maniax/" in url:
            return 200, _payload("api_wrong_site.json")
        return 200, _payload("api_voice_en.json")

    client = DlsiteOnlineClient(
        min_interval=10.0,
        http_get=http_get,
        sleep=sleep,
        clock=clock,
    )
    assert client.fetch_work("RJ01005844").product_id == "RJ01005844"
    assert sleeps == [pytest.approx(10.0)]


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
