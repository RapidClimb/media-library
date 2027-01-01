from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QMessageBox

from media_library.app import bootstrap
from media_library.metadata import DlsiteFetchError, DlsiteMetadataSync, DlsiteWork
from media_library.ui.main_window import MainWindow
from media_library.ui.metadata_health_dialog import MetadataHealthDialog


def _open_sync_dialog(win: MainWindow, qapp) -> MetadataHealthDialog:
    """Open the metadata health dialog wired to the window's DLsite sync actions."""
    dialog = MetadataHealthDialog(win._context, win, sync_host=win)
    dialog.fetch_new_requested.connect(win._fetch_new_metadata)
    dialog.fetch_all_requested.connect(lambda: win._fetch_all_metadata(parent=dialog))
    dialog.retry_failed_requested.connect(win._retry_failed_metadata)
    dialog.show()
    qapp.processEvents()
    return dialog


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _cover_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (560, 420), (50, 100, 150)).save(path, "JPEG")


class FakeClient:
    def __init__(self, cover_path: Path, gate: threading.Event | None = None) -> None:
        self.cover_path = cover_path
        self.gate = gate
        self.started = threading.Event()
        self.calls: list[str] = []

    def fetch_work(self, product_id: str, *, cancel_event=None) -> DlsiteWork:
        del cancel_event
        self.calls.append(product_id)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(timeout=5.0)
        return DlsiteWork(
            product_id=product_id,
            title=f"取得标题 {product_id}",
            creator="取得社团",
            release_date="2024-05-06",
            description="取得的简介",
            genres=("ASMR", "癒し"),
            cover_url="https://img.dlsite.jp/test-cover.jpg",
            source_url=f"https://www.dlsite.com/maniax/work/=/product_id/{product_id}.html",
        )

    def download_cover(self, url: str, *, cancel_event=None) -> bytes:
        del cancel_event, url
        return self.cover_path.read_bytes()


def _wait_for_idle(qapp, win: MainWindow, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if not win._metadata_sync_active and win._metadata_sync_worker is None:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def _window_with_voice_item(
    qapp, tmp_path: Path, wait_for_scan, *, gate: threading.Event | None = None
):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "音声" / "RJ01234567 夜の作品.mp3", b"audio")
    _write(home / "视频" / "RJ04567890 普通视频.mp4", b"video")
    _write(home / "音声" / "没有编号.mp3", b"audio")
    cover_source = tmp_path / "source-cover.jpg"
    _cover_file(cover_source)
    client = FakeClient(cover_source, gate=gate)
    context.dlsite_sync = DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )
    win = MainWindow(context)
    win.show()
    assert wait_for_scan(win) is True
    qapp.processEvents()
    return win, client, context, home


def test_window_manual_fetch_new_refetch_and_full_flow(
    qapp, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    win, client, context, home = _window_with_voice_item(qapp, tmp_path, wait_for_scan)
    try:
        voice_id = next(
            item.id for item in context.library.list_items("voice") if item.name.startswith("RJ")
        )
        video = next(item for item in context.library.list_items("videos"))

        # Scanning new items is detection only: no network request is sent automatically.
        assert client.calls == []
        assert context.metadata.effective(voice_id).link is None
        dialog = _open_sync_dialog(win, qapp)
        try:
            assert dialog._sync_frame.isHidden() is False
            assert dialog._fetch_new_metadata_button.text() == "获取新媒体（1）"
            assert dialog._fetch_new_metadata_button.isEnabled() is True
            assert dialog._fetch_new_metadata_button.isHidden() is False
            assert dialog._fetch_all_metadata_button.text() == "全量获取（1）"
            assert dialog._fetch_all_metadata_button.isEnabled() is True
            assert win._metadata_strip.isHidden() is True

            # "Fetch new" is one click, then shows the fetching label + progress bar.
            dialog._fetch_new_metadata_button.click()
            assert win._metadata_sync_active is True
            assert win._metadata_strip.isHidden() is False
            assert win._metadata_progress_label.text().startswith("正在获取")
            assert win._metadata_progress.value() == 0
            assert win._metadata_progress.maximum() == 1
            assert dialog._fetch_new_metadata_button.isEnabled() is False
            assert dialog._fetch_all_metadata_button.isEnabled() is False
            assert _wait_for_idle(qapp, win) is True
            assert client.calls == ["RJ01234567"]
            assert win._metadata_strip.isHidden() is True

            voice = next(
                item for item in context.library.list_items("voice") if item.id == voice_id
            )
            assert voice.effective_title == "取得标题 RJ01234567"
            assert voice.cover_path is not None and Path(voice.cover_path).is_file()
            effective = context.metadata.effective(voice_id)
            assert effective.fields["creator"] == "取得社团"
            assert effective.fields["release_date"] == "2024-05-06"
            assert effective.fields["description"] == "取得的简介"
            assert {tag.name for tag in context.tags.tags_for_item(voice_id)} == {"ASMR", "癒し"}
            assert all(
                tag.is_metadata and not tag.is_manual
                for tag in context.tags.tags_for_item(voice_id)
            )
            # Completed sync recaps are gone from the single-line status.
            assert win._scan_status_label.text() == ""
            assert dialog._fetch_new_metadata_button.text() == "获取新媒体（0）"
            assert dialog._fetch_new_metadata_button.isEnabled() is False
            assert dialog._fetch_all_metadata_button.text() == "全量获取（1）"
            assert dialog._fetch_all_metadata_button.isEnabled() is True
            assert context.metadata.effective(video.id).link is None
            assert context.metadata.effective(video.id).fields == {}

            # Selecting the voice item reveals a per-item "Refetch" button.
            win._on_category_clicked("voice")
            qapp.processEvents()
            assert win._current_item is not None and win._current_item.id == voice_id
            cover = win._detail_cover
            deadline = time.monotonic() + 3.0
            while cover.pixmap().isNull() and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            assert not cover.pixmap().isNull()
            assert win._detail_title.text() == "取得标题 RJ01234567"
            assert win._refetch_metadata_button.isHidden() is False
            assert win._refetch_metadata_button.isEnabled() is True
            assert win._refetch_metadata_button.text() == "重新获取"

            # Refetch works on the already-linked item and starts only on click.
            win._refetch_metadata_button.click()
            assert _wait_for_idle(qapp, win) is True
            assert client.calls == ["RJ01234567", "RJ01234567"]

            # A manual rescan is still detection only and never starts a network request.
            win._start_scan()
            assert wait_for_scan(win) is True
            qapp.processEvents()
            assert client.calls == ["RJ01234567", "RJ01234567"]
            assert dialog._fetch_new_metadata_button.text() == "获取新媒体（0）"

            # "Fetch all" asks for confirmation and re-fetches already linked items.
            monkeypatch.setattr(
                QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
            )
            dialog._fetch_all_metadata_button.click()
            assert _wait_for_idle(qapp, win) is True
            assert client.calls == ["RJ01234567", "RJ01234567", "RJ01234567"]
            assert dialog._fetch_new_metadata_button.text() == "获取新媒体（0）"
        finally:
            dialog.close()
            dialog.deleteLater()
            qapp.processEvents()

        # Selecting an ineligible item hides Refetch (video with an RJ code is not eligible).
        win._on_category_clicked("videos")
        qapp.processEvents()
        assert win._current_item is not None and win._current_item.id == video.id
        assert win._refetch_metadata_button.isHidden() is True
    finally:
        win.close()
        qapp.processEvents()


def test_progress_panel_shows_current_rj_while_request_is_in_flight(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    gate = threading.Event()
    win, client, context, _home = _window_with_voice_item(qapp, tmp_path, wait_for_scan, gate=gate)
    dialog = _open_sync_dialog(win, qapp)
    try:
        dialog._fetch_new_metadata_button.click()
        assert client.started.wait(timeout=3.0) is True
        deadline = time.monotonic() + 2.0
        while (
            time.monotonic() < deadline and "RJ01234567" not in dialog._sync_progress_label.text()
        ):
            qapp.processEvents()
            time.sleep(0.01)
        assert dialog._sync_progress_label.isHidden() is False
        assert dialog._sync_progress_label.text() == "正在获取：RJ01234567（0/1）"
        assert dialog._sync_progress_bar.value() == 0
        assert dialog._sync_progress_bar.maximum() == 1
        assert win._metadata_strip.isHidden() is False
        assert win._refetch_metadata_button.isEnabled() is False
        gate.set()
        assert _wait_for_idle(qapp, win) is True
        assert dialog._sync_progress_label.isHidden() is True
        assert win._metadata_strip.isHidden() is True
    finally:
        dialog.close()
        dialog.deleteLater()
        gate.set()
        win.close()
        qapp.processEvents()


def test_failed_metadata_offers_persisted_retry_button(qapp, tmp_path: Path, wait_for_scan) -> None:
    win, client, context, home = _window_with_voice_item(qapp, tmp_path, wait_for_scan)
    original_fetch = client.fetch_work
    state = {"fail": True}

    def fetch_work(product_id: str, *, cancel_event=None):
        if state["fail"]:
            client.calls.append(product_id)
            raise DlsiteFetchError("network down")
        return original_fetch(product_id, cancel_event=cancel_event)

    client.fetch_work = fetch_work
    dialog = _open_sync_dialog(win, qapp)
    try:
        assert dialog._retry_failed_metadata_button.isHidden() is True
        dialog._fetch_new_metadata_button.click()
        assert _wait_for_idle(qapp, win) is True

        assert dialog._retry_failed_metadata_button.isHidden() is False
        assert dialog._retry_failed_metadata_button.text() == "重试失败（1）"
        assert dialog._retry_failed_metadata_button.isEnabled() is True
        pending = json.loads((home / "data" / "pending_tasks.json").read_text(encoding="utf-8"))
        assert pending["metadata_failures"][0]["rj_code"] == "RJ01234567"
        voice_id = next(
            item.id for item in context.library.list_items("voice") if item.name.startswith("RJ")
        )
        assert context.metadata.effective(voice_id).link is None

        state["fail"] = False
        dialog._retry_failed_metadata_button.click()
        assert win._metadata_ctl.active is True
        assert dialog._retry_failed_metadata_button.isEnabled() is False
        assert _wait_for_idle(qapp, win) is True
        assert context.metadata.effective(voice_id).link is not None
        assert dialog._retry_failed_metadata_button.isHidden() is True
        pending = json.loads((home / "data" / "pending_tasks.json").read_text(encoding="utf-8"))
        assert pending["metadata_failures"] == []
        assert client.calls == ["RJ01234567", "RJ01234567"]
    finally:
        dialog.close()
        dialog.deleteLater()
        win.close()
        qapp.processEvents()
