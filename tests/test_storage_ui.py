from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtWidgets import QLabel, QProgressBar, QWidget

from media_library.app import bootstrap
from media_library.storage import (
    DiskUsageRecord,
    DiskUsageReport,
    DuplicateGroup,
    DuplicateReport,
    MediaFileRecord,
)
from media_library.ui.endfield_widgets import ElidedLabel, Hairline
from media_library.ui.features.storage import DiskUsagePanel, DuplicatesDialog


def _pump(qapp, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


class _FakeDuplicateFinder:
    def __init__(self) -> None:
        self.calls = 0

    def find(self, *, is_cancelled=None, progress=None):
        del is_cancelled
        self.calls += 1
        if progress:
            progress(1, 1, "full-hash")
        files = (
            MediaFileRecord(
                path=Path("D:/a.jpg"),
                relative_path="a.jpg",
                size_bytes=4,
                category="images",
                root_id="library:1",
                volume_key="v1",
            ),
            MediaFileRecord(
                path=Path("D:/b.jpg"),
                relative_path="b.jpg",
                size_bytes=4,
                category="images",
                root_id="library:1",
                volume_key="v1",
            ),
        )
        group = DuplicateGroup(
            size_bytes=4,
            digest="a" * 64,
            evidence="full-sha256",
            files=files,
            quick_digest="b" * 64,
        )
        return DuplicateReport(
            scanned_files=2,
            candidate_groups=1,
            groups=(group,),
            errors=(),
            cancelled=False,
            quick_hashed_files=2,
            full_hashed_files=2,
        )


class _FakeDiskUsageService:
    def __init__(
        self,
        records: tuple[DiskUsageRecord, ...],
        *,
        cached_records: tuple[DiskUsageRecord, ...] = (),
    ) -> None:
        self.records = records
        self.cached_records = cached_records

    def load_cached_report(self) -> DiskUsageReport:
        return DiskUsageReport(
            records=self.cached_records,
            captured_at=self.cached_records[0].captured_at if self.cached_records else "",
            committed=False,
        )

    def scan(self, *, is_cancelled=None, progress=None) -> DiskUsageReport:
        del is_cancelled
        if progress:
            progress(1, 1, "inventory")
        return DiskUsageReport(
            records=self.records,
            captured_at=self.records[0].captured_at,
            committed=True,
        )


def test_disk_usage_panel_separates_volume_identity_from_capacity_and_keeps_title_visible(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    first = DiskUsageRecord(
        volume_key="c",
        label="C盘",
        mount_path="C:\\",
        total_bytes=1024**3,
        used_bytes=780 * 1024**2,
        free_bytes=244 * 1024**2,
        managed_bytes=381 * 1024**2,
        managed_root_count=4,
        media_percent=37.2,
        online=True,
        captured_at="2026-12-19T12:00:00+00:00",
    )
    second = DiskUsageRecord(
        volume_key="d",
        label="数据盘",
        mount_path="D:\\",
        total_bytes=2048**3,
        used_bytes=820 * 1024**2,
        free_bytes=1228 * 1024**2,
        managed_bytes=512 * 1024**2,
        managed_root_count=2,
        media_percent=25.0,
        online=True,
        captured_at="2026-12-19T12:00:00+00:00",
    )
    fake = _FakeDiskUsageService((first, second))
    context.disk_usage = fake  # type: ignore[assignment]
    panel = DiskUsagePanel(context)
    panel.resize(360, 520)
    panel.show()
    try:
        panel.refresh()
        assert _pump(
            qapp, lambda: panel._report is not None and not panel._jobs.is_active("disk:usage")
        )
        qapp.processEvents()
        titles = [
            label
            for label in panel.findChildren(ElidedLabel)
            if label.objectName() == "settingsItemTitle"
        ]
        paths = [
            label
            for label in panel.findChildren(ElidedLabel)
            if label.objectName() == "settingsHint" and label.text() in {"C:\\", "D:\\"}
        ]
        metrics = [
            label for label in panel.findChildren(QLabel) if label.objectName() == "settingsMetric"
        ]
        assert [label.text() for label in titles] == ["C盘", "数据盘"]
        assert [label.text() for label in paths] == ["C:\\", "D:\\"]
        assert len(metrics) == 2
        assert len([line for line in panel.findChildren(Hairline) if line.isVisible()]) == 1

        title, path, metric = titles[0], paths[0], metrics[0]
        row = title.parentWidget()
        assert title.toolTip() == "C盘"
        assert path.toolTip() == "C:\\"
        assert title.font().weight() > path.font().weight()
        assert (
            title.mapTo(row, title.rect().topRight()).x()
            < metric.mapTo(row, metric.rect().topLeft()).x()
        )
        assert (
            path.mapTo(row, path.rect().topRight()).x()
            < metric.mapTo(row, metric.rect().topLeft()).x()
        )

        visible_text = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "总容量" in visible_text
        assert "媒体库占用" in visible_text
    finally:
        panel._jobs.shutdown(500)
        panel.close()
        panel.deleteLater()
        qapp.processEvents()


def test_disk_usage_refresh_hides_previous_snapshot_rows_before_deferred_delete(
    qapp, tmp_path: Path
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    cached_record = DiskUsageRecord(
        volume_key="c",
        label="OS",
        mount_path="C:\\",
        total_bytes=1024**3,
        used_bytes=760 * 1024**2,
        free_bytes=264 * 1024**2,
        managed_bytes=300 * 1024**2,
        managed_root_count=2,
        media_percent=29.3,
        online=True,
        captured_at="2026-12-19T12:00:00+00:00",
    )
    live_record = DiskUsageRecord(
        volume_key="c",
        label="OS",
        mount_path="C:\\",
        total_bytes=1024**3,
        used_bytes=800 * 1024**2,
        free_bytes=224 * 1024**2,
        managed_bytes=310 * 1024**2,
        managed_root_count=2,
        media_percent=30.3,
        online=True,
        captured_at="2026-12-19T12:01:00+00:00",
    )
    fake = _FakeDiskUsageService((live_record,), cached_records=(cached_record,))
    context.disk_usage = fake  # type: ignore[assignment]
    panel = DiskUsagePanel(context)
    panel.resize(520, 340)
    panel.show()
    try:
        qapp.processEvents()
        old_rows = [
            row
            for row in panel.findChildren(QWidget)
            if row.objectName() == "diskVolumeRow" and row.isVisible()
        ]
        assert len(old_rows) == 1
        panel._render(
            DiskUsageReport(
                records=(live_record,), captured_at=live_record.captured_at, committed=True
            )
        )
        # deleteLater has not run yet; the old row must already be hidden.
        assert old_rows[0].isHidden() is True
        qapp.processEvents()
        visible_rows = [
            row
            for row in panel.findChildren(QWidget)
            if row.objectName() == "diskVolumeRow" and row.isVisible()
        ]
        visible_bars = [
            bar
            for bar in panel.findChildren(QProgressBar)
            if bar.objectName() == "diskUsedBar" and bar.isVisible()
        ]
        assert len(visible_rows) == 1
        assert len(visible_bars) == 1
    finally:
        panel._jobs.shutdown(500)
        panel.close()
        panel.deleteLater()
        qapp.processEvents()


def test_duplicates_dialog_scans_and_shows_full_hash_groups(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    fake = _FakeDuplicateFinder()
    context.duplicates = fake  # type: ignore[assignment]
    dialog = DuplicatesDialog(context)
    dialog.show()
    try:
        assert dialog.scan_button.isEnabled() is True
        dialog.scan_button.click()
        assert _pump(qapp, lambda: fake.calls == 1 and dialog.scan_button.isEnabled())
        assert dialog.results_list.count() == 1
        text = dialog.results_list.item(0).text()
        assert "D:/a.jpg" in text or "D:\\a.jpg" in text
        assert "b.jpg" in text
        assert "SHA-256" in text
        assert not hasattr(dialog, "delete_button")
        assert "2" in dialog.summary_label.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
