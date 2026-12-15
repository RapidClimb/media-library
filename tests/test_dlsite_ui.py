from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

from media_library.app import bootstrap
from media_library.metadata import DlsiteMetadataSync, DlsiteWork
from media_library.ui.main_window import MainWindow


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _cover_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (560, 420), (50, 100, 150)).save(path, "JPEG")


class FakeClient:
    def __init__(self, cover_path: Path) -> None:
        self.cover_path = cover_path
        self.calls: list[str] = []

    def fetch_work(self, product_id: str, *, cancel_event=None) -> DlsiteWork:
        del cancel_event
        self.calls.append(product_id)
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


def _wait_for_metadata(qapp, win: MainWindow, item_id: int, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if (
            not win._metadata_sync_active
            and win._metadata_sync_total > 0
            and win._metadata_sync_done == win._metadata_sync_total
            and win._context.metadata.effective(item_id).link is not None
        ):
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


def test_window_auto_enriches_only_new_voice_game_anime_items(
    qapp, tmp_path: Path, wait_for_scan
) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    _write(home / "音声" / "RJ01234567 夜の作品.mp3", b"audio")
    _write(home / "视频" / "RJ04567890 普通视频.mp4", b"video")
    _write(home / "音声" / "没有编号.mp3", b"audio")
    cover_source = tmp_path / "source-cover.jpg"
    _cover_file(cover_source)
    client = FakeClient(cover_source)
    context.dlsite_sync = DlsiteMetadataSync(
        context.database,
        context.metadata,
        context.tags,
        context.paths,
        client=client,
    )
    win = MainWindow(context)
    try:
        win.show()
        assert wait_for_scan(win) is True
        voice_id = next(
            item.id for item in context.library.list_items("voice") if item.name.startswith("RJ")
        )
        assert _wait_for_metadata(qapp, win, voice_id) is True
        assert client.calls == ["RJ01234567"]

        voice = next(item for item in context.library.list_items("voice") if item.id == voice_id)
        assert voice.effective_title == "取得标题 RJ01234567"
        assert voice.cover_path is not None and Path(voice.cover_path).is_file()
        effective = context.metadata.effective(voice_id)
        assert effective.fields["creator"] == "取得社团"
        assert effective.fields["release_date"] == "2024-05-06"
        assert effective.fields["description"] == "取得的简介"
        assert {tag.name for tag in context.tags.tags_for_item(voice_id)} == {"ASMR", "癒し"}
        assert all(
            tag.is_metadata and not tag.is_manual for tag in context.tags.tags_for_item(voice_id)
        )
        assert "DLsite 元数据：更新 1 条" in win._scan_status_label.text()

        video = next(item for item in context.library.list_items("videos"))
        assert video.effective_title == "RJ04567890 普通视频"
        assert context.metadata.effective(video.id).link is None
        assert context.metadata.effective(video.id).fields == {}

        win._on_category_clicked("voice")
        qapp.processEvents()
        assert win._current_item is not None and win._current_item.id == voice_id
        assert not win._detail_cover.pixmap().isNull()
        assert win._detail_title.text() == "取得标题 RJ01234567"

        # A manual rescan has no new ids and must not trigger another DLsite request.
        win._start_scan()
        assert wait_for_scan(win) is True
        deadline = time.monotonic() + 1.0
        while win._metadata_sync_active and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        assert client.calls == ["RJ01234567"]
    finally:
        win.close()
        qapp.processEvents()
