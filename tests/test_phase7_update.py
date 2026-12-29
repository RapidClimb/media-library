"""Phase 7 manual update check service, dialog, and settings entry."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.i18n import Translator
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_dialog import SettingsDialog
from media_library.ui.update_check_dialog import UpdateCheckDialog
from media_library.update_check import (
    LATEST_RELEASE_API_URL,
    ReleaseAsset,
    ReleaseInfo,
    UpdateChecker,
    UpdateCheckError,
    normalize_version_tag,
    parse_sha256sums,
)

DIGEST_ONE = hashlib.sha256(b"installer").hexdigest()
DIGEST_TWO = hashlib.sha256(b"portable").hexdigest()


def _payload(**overrides):
    data = {
        "tag_name": "v1.17.0",
        "name": "Media Library 1.17.0",
        "html_url": "https://github.com/RapidClimb/media-library/releases/tag/v1.17.0",
        "published_at": "2026-12-20T10:00:00Z",
        "body": "## Highlights\n- Japanese interface\n- AVIF and HEIC support",
        "assets": [
            {
                "name": "MediaLibrary-Setup-1.17.0.exe",
                "size": 52_428_800,
                "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-Setup-1.17.0.exe",
                "digest": f"sha256:{DIGEST_ONE}",
            },
            {
                "name": "MediaLibrary-1.17.0-portable.zip",
                "size": 48_000_000,
                "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-1.17.0-portable.zip",
            },
            {
                "name": "SHA256SUMS.txt",
                "size": 160,
                "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/SHA256SUMS.txt",
            },
            {
                "name": "notes-without-digest.txt",
                "size": 12,
                "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/notes-without-digest.txt",
            },
            {
                "name": "unsafe-url",
                "size": 1,
                "browser_download_url": "http://example.invalid/file",
            },
        ],
    }
    data.update(overrides)
    return data


def _release(**overrides) -> ReleaseInfo:
    data = {
        "current_version": "1.16.8",
        "version": "1.17.0",
        "tag_name": "v1.17.0",
        "title": "Media Library 1.17.0",
        "html_url": "https://github.com/RapidClimb/media-library/releases/tag/v1.17.0",
        "published_at": "2026-12-20T10:00:00Z",
        "notes": "## Highlights\n- Japanese interface\n- AVIF and HEIC support",
        "assets": (
            ReleaseAsset(
                name="MediaLibrary-Setup-1.17.0.exe",
                size_bytes=52_428_800,
                download_url="https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-Setup-1.17.0.exe",
                sha256=DIGEST_ONE,
            ),
            ReleaseAsset(
                name="MediaLibrary-1.17.0-portable.zip",
                size_bytes=48_000_000,
                download_url="https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-1.17.0-portable.zip",
                sha256=DIGEST_TWO,
            ),
            ReleaseAsset(
                name="notes-without-digest.txt",
                size_bytes=12,
                download_url="https://github.com/RapidClimb/media-library/releases/download/v1.17.0/notes-without-digest.txt",
                sha256=None,
            ),
        ),
        "checked_at": "2026-12-20T14:00:00+00:00",
        "update_available": True,
    }
    data.update(overrides)
    return ReleaseInfo(**data)


def test_parse_version_tags_and_sha256sums() -> None:
    assert normalize_version_tag("v1.17.0") == "1.17.0"
    assert normalize_version_tag("1.17.0-rc1") == "1.17.0"
    with pytest.raises(UpdateCheckError) as excinfo:
        normalize_version_tag("nightly")
    assert excinfo.value.code == "unsupported_version"
    text = (
        f"{DIGEST_ONE}  MediaLibrary-Setup-1.17.0.exe\n{DIGEST_TWO} *dist/portable.zip\nbad line\n"
    )
    assert parse_sha256sums(text) == {
        "MediaLibrary-Setup-1.17.0.exe": DIGEST_ONE,
        "portable.zip": DIGEST_TWO,
    }


def test_checker_fetches_release_digest_and_sums_file() -> None:
    requests: list[str] = []

    def http(method: str, url: str, headers):
        requests.append(url)
        assert method == "GET"
        if url == LATEST_RELEASE_API_URL:
            assert headers["Accept"] == "application/vnd.github+json"
            return 200, json.dumps(_payload()).encode("utf-8")
        if url.endswith("SHA256SUMS.txt"):
            assert headers["Accept"] == "text/plain"
            return 200, f"{DIGEST_TWO}  MediaLibrary-1.17.0-portable.zip\n".encode()
        raise AssertionError(url)

    checker = UpdateChecker(current_version="1.16.8", http_request=http)
    release = checker.check()
    assert requests == [
        LATEST_RELEASE_API_URL,
        "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/SHA256SUMS.txt",
    ]
    assert release.version == "1.17.0"
    assert release.update_available is True
    assert release.notes.startswith("## Highlights")
    assets = {asset.name: asset for asset in release.assets}
    assert "unsafe-url" not in assets
    assert assets["MediaLibrary-Setup-1.17.0.exe"].sha256 == DIGEST_ONE
    assert assets["MediaLibrary-1.17.0-portable.zip"].sha256 == DIGEST_TWO
    assert assets["notes-without-digest.txt"].sha256 is None
    assert all(asset.sha256 is None for asset in assets.values() if asset.name == "SHA256SUMS.txt")


def test_checker_ignores_non_github_asset_and_checksum_urls() -> None:
    requested: list[str] = []

    def http(method: str, url: str, headers):
        del method, headers
        requested.append(url)
        assert url == LATEST_RELEASE_API_URL
        payload = _payload(
            assets=[
                {
                    "name": "external.exe",
                    "size": 10,
                    "browser_download_url": "https://example.invalid/external.exe",
                    "digest": f"sha256:{DIGEST_ONE}",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "size": 10,
                    "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
                },
                {
                    "name": "MediaLibrary-Setup-1.17.0.exe",
                    "size": 10,
                    "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-Setup-1.17.0.exe",
                    "digest": f"sha256:{DIGEST_TWO}",
                },
            ]
        )
        return 200, json.dumps(payload).encode("utf-8")

    release = UpdateChecker(current_version="1.16.8", http_request=http).check()

    assert requested == [LATEST_RELEASE_API_URL]
    assert [asset.name for asset in release.assets] == ["MediaLibrary-Setup-1.17.0.exe"]
    assert release.assets[0].sha256 == DIGEST_TWO


def test_checker_treats_non_finite_asset_size_as_zero() -> None:
    def http(method: str, url: str, headers):
        del method, headers
        assert url == LATEST_RELEASE_API_URL
        payload = _payload(
            assets=[
                {
                    "name": "MediaLibrary-Setup-1.17.0.exe",
                    "size": float("inf"),
                    "browser_download_url": "https://github.com/RapidClimb/media-library/releases/download/v1.17.0/MediaLibrary-Setup-1.17.0.exe",
                }
            ]
        )
        return 200, json.dumps(payload).encode("utf-8")

    release = UpdateChecker(current_version="1.16.8", http_request=http).check()

    assert len(release.assets) == 1
    assert release.assets[0].size_bytes == 0


def test_checker_reports_latest_and_handles_errors() -> None:
    def http_latest(method: str, url: str, headers):
        del method, headers
        return 200, json.dumps(_payload(tag_name="v1.16.8", assets=[])).encode("utf-8")

    latest = UpdateChecker(current_version="1.16.8", http_request=http_latest).check()
    assert latest.update_available is False
    assert latest.assets == ()

    cases = [
        ("http", lambda *_: (404, b"")),
        ("timeout", lambda *_: (_ for _ in ()).throw(TimeoutError("slow"))),
        ("network", lambda *_: (_ for _ in ()).throw(URLError("offline"))),
        ("invalid_response", lambda *_: (200, b"not json")),
        ("invalid_response", lambda *_: (200, b"x" * (2 * 1024 * 1024 + 1))),
    ]
    for code, responder in cases:
        checker = UpdateChecker(current_version="1.16.8", http_request=responder)
        with pytest.raises(UpdateCheckError) as excinfo:
            checker.check()
        assert excinfo.value.code == code

    bad_tag = UpdateChecker(
        current_version="1.16.8",
        http_request=lambda *_: (200, json.dumps(_payload(tag_name="nightly")).encode()),
    )
    with pytest.raises(UpdateCheckError) as excinfo:
        bad_tag.check()
    assert excinfo.value.code == "unsupported_version"


class FakeChecker:
    current_version = "1.16.8"

    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    def check(self) -> ReleaseInfo:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _wait_until(qapp, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _dialog_context(checker) -> SimpleNamespace:
    translator = Translator("zh_CN")
    return SimpleNamespace(translator=translator, update_checker=checker)


def test_update_dialog_manual_check_shows_sha_and_copy(qapp) -> None:
    checker = FakeChecker(result=_release())
    context = _dialog_context(checker)
    dialog = UpdateCheckDialog(context)
    try:
        assert checker.calls == 0
        dialog.start_check()
        assert _wait_until(qapp, lambda: not dialog._checking)
        assert checker.calls == 1
        assert "发现新版本 v1.17.0" in dialog._status_label.text()
        assert "v1.16.8" in dialog._meta_label.text()
        assert "Media Library 1.17.0" in dialog._release_label.text()
        assert "Japanese interface" in dialog._notes_edit.toPlainText()
        assert dialog._asset_list.count() == 3
        first = dialog._asset_list.item(0)
        assert first.text().startswith("MediaLibrary-1.17.0-portable.zip")
        assert DIGEST_TWO in first.text()
        assert dialog._copy_button.isEnabled() is True
        assert dialog._open_button.isEnabled() is True
        assert dialog._open_button.objectName() == "primaryButton"
        assert dialog._retry_button.objectName() == "secondaryButton"

        dialog._copy_button.click()
        assert QApplication.clipboard().text() == DIGEST_TWO
        assert "MediaLibrary-1.17.0-portable.zip" in dialog._copy_status_label.text()

        for row in range(dialog._asset_list.count()):
            item = dialog._asset_list.item(row)
            asset = item.data(256)  # Qt.ItemDataRole.UserRole
            if asset.name == "notes-without-digest.txt":
                dialog._asset_list.setCurrentRow(row)
                break
        assert dialog._copy_button.isEnabled() is False
        dialog._copy_selected_sha()
        assert "未提供 SHA-256" in dialog._copy_status_label.text()

        opened: list[QUrl] = []
        original_open = QDesktopServices.openUrl
        try:
            QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url) or True)
            dialog._open_release()
        finally:
            QDesktopServices.openUrl = original_open
        assert opened and opened[0].toString() == _release().html_url
    finally:
        dialog.close()
        qapp.processEvents()


def test_update_dialog_error_state_and_retry_role(qapp) -> None:
    checker = FakeChecker(error=UpdateCheckError("http", "503"))
    dialog = UpdateCheckDialog(_dialog_context(checker))
    try:
        dialog.start_check()
        assert _wait_until(qapp, lambda: not dialog._checking)
        assert dialog._status_label.text() == "检查更新失败"
        assert "HTTP 503" in dialog._detail_label.text()
        assert dialog._meta_label.text() == "当前版本 1.16.8 | 检查失败"
        assert dialog._result_widget.isHidden() is True
        assert dialog._retry_button.isEnabled() is True
        assert dialog._retry_button.objectName() == "primaryButton"
        assert dialog._open_button.isEnabled() is False
        assert dialog._state_detail.text().startswith("没有自动重试或后台检查")
    finally:
        dialog.close()
        qapp.processEvents()


def test_update_check_never_runs_in_background(qapp, tmp_path: Path, monkeypatch) -> None:
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("update check must not run without an explicit click")

    monkeypatch.setattr(UpdateChecker, "_default_http_request", _forbidden)
    monkeypatch.setattr(UpdateChecker, "check", _forbidden)
    context = bootstrap(tmp_path / "home", console_log=False)
    assert isinstance(context.update_checker, UpdateChecker)
    window = MainWindow(context)
    try:
        window.show()
        qapp.processEvents()
        dialog = SettingsDialog(context, window)
        dialog._show_section("about")
        assert dialog._update_button.text() == "检查更新…"
        assert "GitHub Releases" in dialog._about_update_hint.text()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
