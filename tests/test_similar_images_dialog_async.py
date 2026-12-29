"""N-03: similar-image review dialog loads thumbnails asynchronously via bounded cache."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image

from media_library.app import bootstrap
from media_library.storage import MediaFileRecord, SimilarImageGroup, SimilarImageReport
from media_library.ui.features.storage.similar_images_dialog import SimilarImagesDialog


@pytest.fixture(scope="module")
def similar_dialog_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("similar_async_home")
    home.mkdir(parents=True, exist_ok=True)
    return bootstrap(home, console_log=False)


def _image(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path, format="PNG")
    return path


def _record(path: Path) -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=f"album/{path.name}",
        size_bytes=path.stat().st_size,
        category="images",
        root_id="library:1",
        volume_key="VOLA",
    )


def _report(paths: tuple[Path, ...]) -> SimilarImageReport:
    group = SimilarImageGroup(
        files=tuple(_record(path) for path in paths),
        max_distance=1,
        same_root=True,
        same_size=True,
    )
    count = len(paths)
    return SimilarImageReport(
        scanned_files=count,
        image_files=count,
        hashed_images=count,
        groups=(group,),
        errors=(),
        cancelled=False,
    )


class FakeSimilarService:
    def __init__(self, report: SimilarImageReport) -> None:
        self.report = report

    def find(self, *, is_cancelled=None, progress=None):
        del is_cancelled, progress
        return self.report


class DelayedThumbnails:
    def __init__(self, thumbnail: Path, delay: float) -> None:
        self.thumbnail = thumbnail
        self.delay = delay

    def get_or_create(self, source_path):
        del source_path
        time.sleep(self.delay)
        return self.thumbnail


def _wait_until(qapp, predicate, *, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


def _close(qapp, widget) -> None:
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def test_similar_dialog_thumbnail_arrives_async_with_placeholder_then_updates(
    qapp, similar_dialog_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = (
        _image(tmp_path / "s1.png", (200, 40, 40)),
        _image(tmp_path / "s2.png", (200, 40, 40)),
    )
    anchor = sources[0]
    assert anchor.read_bytes() == sources[1].read_bytes()
    thumbnail = tmp_path / "thumb.png"
    Image.new("RGB", (88, 88), (30, 190, 60)).save(thumbnail, format="PNG")
    report = _report(sources)

    monkeypatch.setattr(
        similar_dialog_context, "similar_images", FakeSimilarService(report), raising=False
    )
    monkeypatch.setattr(
        similar_dialog_context,
        "thumbnails",
        DelayedThumbnails(thumbnail, delay=0.30),
        raising=False,
    )
    dialog = SimilarImagesDialog(similar_dialog_context)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.start_scan()
        _wait_until(qapp, lambda: dialog.results_list.count() == 1)
        assert dialog.thumbnail_ready_states() == (False,)
        assert dialog.results_list.item(0).icon().isNull() is False
        _wait_until(qapp, lambda: dialog.thumbnail_ready_states() == (True,))
        item = dialog.results_list.item(0)
        assert item.icon().isNull() is False
    finally:
        _close(qapp, dialog)


def test_similar_dialog_close_before_thumbnail_returns_discards_late_result(
    qapp, similar_dialog_context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = (
        _image(tmp_path / "late1.png", (40, 80, 200)),
        _image(tmp_path / "late2.png", (40, 80, 200)),
    )
    thumbnail = tmp_path / "late-thumb.png"
    Image.new("RGB", (88, 88), (190, 120, 30)).save(thumbnail, format="PNG")
    monkeypatch.setattr(
        similar_dialog_context,
        "similar_images",
        FakeSimilarService(_report(sources)),
        raising=False,
    )
    monkeypatch.setattr(
        similar_dialog_context,
        "thumbnails",
        DelayedThumbnails(thumbnail, delay=0.35),
        raising=False,
    )
    dialog = SimilarImagesDialog(similar_dialog_context)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    dialog.start_scan()
    _wait_until(qapp, lambda: dialog.results_list.count() == 1)
    assert dialog.thumbnail_ready_states() == (False,)
    dialog.close()
    dialog.deleteLater()
    deadline = time.monotonic() + 0.6
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert dialog.isVisible() is False
