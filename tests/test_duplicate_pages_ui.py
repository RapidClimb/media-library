"""UI and wiring tests for N-15 read-only duplicate page checks."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from ui_layout_audit import AUDIT_LANGUAGES, audit_layout, format_findings

from media_library.activity import ActivityRecord, ActivityService
from media_library.app import bootstrap
from media_library.duplicate_pages import (
    DuplicatePage,
    DuplicatePageGroup,
    DuplicatePageIssue,
    DuplicatePageReport,
)
from media_library.tasks.center import COMIC_PAGES_JOB_KEY, TaskCenter
from media_library.ui.endfield_widgets import ChamferButton
from media_library.ui.features.storage import DuplicatePagesDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.theme import apply_app_style
from tests.duplicate_page_fixtures import (
    blank_png,
    jpeg_page,
    png_page,
    write_cbz,
    write_pdf,
)


@pytest.fixture(scope="module")
def pages_context(tmp_path_factory: pytest.TempPathFactory):
    home = tmp_path_factory.mktemp("duplicate_pages_n15_home")
    home.mkdir(parents=True, exist_ok=True)
    context = bootstrap(home, console_log=False)
    context.translator.set_language("zh_CN")
    yield context
    context.translator.set_language("zh_CN")


def _pump_until(qapp: QApplication, predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _close(qapp: QApplication, widget) -> None:
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def _snapshot(paths: list[Path]) -> dict[Path, tuple[bytes, int]]:
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}


def _button_texts(dialog: DuplicatePagesDialog) -> list[str]:
    return [button.text() for button in dialog.findChildren(ChamferButton)]


class _BlockingScanner:
    """Scanner stub that blocks until cancelled and reports progress."""

    def scan(self, *, paths=None, is_cancelled=None, progress=None) -> DuplicatePageReport:
        assert paths is not None
        assert is_cancelled is not None
        assert progress is not None
        progress(0, 3, "fake.cbz")
        while not is_cancelled():
            time.sleep(0.01)
        return DuplicatePageReport(0, 0, 0, (), (), True)


def test_dialog_scan_groups_cbz_and_pdf_and_never_rewrites_files(
    qapp: QApplication, pages_context, tmp_path: Path
) -> None:
    first = write_cbz(
        tmp_path / "alpha.cbz",
        [("01.png", png_page(1)), ("02.png", png_page(2))],
    )
    second = write_cbz(
        tmp_path / "beta.zip",
        [("001.jpg", jpeg_page(1)), ("002.png", png_page(3))],
    )
    pdf = write_pdf(tmp_path / "volume.pdf", [4, 4])
    paths = [first, second, pdf]
    before = _snapshot(paths)
    listing_before = sorted(path.name for path in tmp_path.iterdir())
    center = TaskCenter()
    dialog = DuplicatePagesDialog(pages_context, center, paths=paths)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    try:
        assert dialog.results_stack.currentWidget() is dialog.empty_state
        assert dialog.empty_state.text() == "尚未检查重复页"
        assert dialog.scan_button.isEnabled()
        assert dialog.cancel_button.isEnabled() is False
        texts = _button_texts(dialog)
        assert texts == ["开始检查", "取消检查", "关闭"]
        assert not any("删除" in text or "delete" in text.lower() for text in texts)

        dialog.scan_button.click()
        qapp.processEvents()
        assert dialog._running is True
        assert dialog.cancel_button.isEnabled() is True
        assert dialog.scan_button.isEnabled() is False
        assert _pump_until(qapp, lambda: dialog.report is not None and not dialog._running), (
            "duplicate page scan did not finish"
        )

        report = dialog.report
        assert report is not None
        assert report.cancelled is False
        assert [len(group.pages) for group in report.groups] == [2, 2]
        assert dialog.results_stack.currentWidget() is dialog.results_list
        rows = [
            dialog.results_list.item(index).text() for index in range(dialog.results_list.count())
        ]
        assert len(rows) == 6
        assert rows[0] == "重复组 1 │ 2 页重复"
        assert rows[1].startswith("第 1 页 │ alpha.cbz │ 01.png")
        assert rows[2].startswith("第 1 页 │ beta.zip │ 001.jpg")
        assert rows[3] == "重复组 2 │ 2 页重复"
        assert "volume.pdf" in rows[4] and "│ PDF" in rows[4]
        assert "volume.pdf" in rows[5]
        assert "扫描 3 个文件 / 6 页 / 2 组重复（4 页）" in dialog.summary_label.text()
        assert dialog.issues_label.isVisible() is False
        assert dialog.progress.isVisible() is False
        assert dialog.scan_button.isEnabled() is True
        assert dialog.cancel_button.isEnabled() is False
        assert _snapshot(paths) == before
        assert sorted(path.name for path in tmp_path.iterdir()) == listing_before
    finally:
        _close(qapp, dialog)
        center.shutdown()
        center.deleteLater()
        qapp.processEvents()


def test_no_duplicates_and_issue_counts_show_empty_state(
    qapp: QApplication, pages_context, tmp_path: Path
) -> None:
    unique = write_cbz(
        tmp_path / "unique.cbz",
        [
            ("1.png", png_page(5)),
            ("2.png", blank_png()),
            ("3.png", png_page(6)),
        ],
    )
    encrypted = tmp_path / "locked.pdf"
    encrypted.write_bytes(b"%PDF-1.7\n1 0 obj\n<< /Encrypt 1 0 R >>\nendobj\n%%EOF\n")
    corrupt = tmp_path / "broken.pdf"
    corrupt.write_bytes(b"%PDF-1.4\nnot a real document\n%%EOF\n")
    paths = [unique, encrypted, corrupt]
    before = _snapshot(paths)
    center = TaskCenter()
    dialog = DuplicatePagesDialog(pages_context, center, paths=paths)
    dialog.resize(1020, 720)
    dialog.show()
    qapp.processEvents()
    try:
        dialog.scan_button.click()
        assert _pump_until(qapp, lambda: dialog.report is not None and not dialog._running)
        report = dialog.report
        assert report is not None and report.groups == ()
        assert report.blank_pages == 1
        assert dialog.results_stack.currentWidget() is dialog.empty_state
        assert dialog.empty_state.text() == "没有发现重复页"
        assert "跳过 1 个空白页" in dialog.summary_label.text()
        assert dialog.issues_label.isVisible() is True
        issue_text = dialog.issues_label.text()
        assert "2 个文件未完成检查" in issue_text
        assert "已加密 1" in issue_text and "损坏 1" in issue_text
        assert _snapshot(paths) == before
    finally:
        _close(qapp, dialog)
        center.shutdown()
        center.deleteLater()
        qapp.processEvents()


def test_activity_observes_progress_and_cancels_via_panel_and_button(
    qapp: QApplication, pages_context, tmp_path: Path
) -> None:
    center = TaskCenter()
    activity = ActivityService(tmp_path / "activity.json")
    center.job_event.connect(activity.observe)
    activity.set_cancel_handler(
        lambda record: (
            center.cancel_job(COMIC_PAGES_JOB_KEY) if record.kind == "comic_pages" else False
        )
    )
    dialog = DuplicatePagesDialog(
        pages_context,
        center,
        paths=[tmp_path / "fake.cbz"],
        scanner=_BlockingScanner(),
    )
    dialog.show()
    qapp.processEvents()
    try:
        dialog.scan_button.click()
        assert _pump_until(
            qapp,
            lambda: any(
                record.kind == "comic_pages"
                and record.status == "running"
                and record.total == 3
                and record.can_cancel
                for record in activity.records()
            ),
        ), "activity record never reported running progress"
        record = next(record for record in activity.records() if record.kind == "comic_pages")
        assert record.title_key == "activity.task.comic_pages"

        assert activity.cancel(record.id) is True
        assert _pump_until(
            qapp,
            lambda: (
                not dialog._running
                and record.status == "cancelled"
                and not center.jobs.is_active(COMIC_PAGES_JOB_KEY)
            ),
        )
        assert dialog.status_label.text() == "检查已取消，没有显示半成品结果。"
        assert dialog.report is None
        assert dialog.results_stack.currentWidget() is dialog.empty_state
        assert dialog.scan_button.isEnabled() is True
        assert dialog.cancel_button.isEnabled() is False
        assert dialog.progress.isVisible() is False

        dialog.scan_button.click()
        assert _pump_until(qapp, lambda: dialog.cancel_button.isEnabled())
        dialog.cancel_button.click()
        assert _pump_until(
            qapp, lambda: not dialog._running and not center.jobs.is_active(COMIC_PAGES_JOB_KEY)
        )
        assert dialog.status_label.text() == "检查已取消，没有显示半成品结果。"
        assert dialog.scan_button.isEnabled() is True
    finally:
        _close(qapp, dialog)
        center.job_event.disconnect(activity.observe)
        activity.deleteLater()
        center.shutdown()
        center.deleteLater()
        qapp.processEvents()


def test_main_window_tools_entry_and_activity_cancel_route(
    qapp: QApplication,
    tmp_path: Path,
    wait_for_scan,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    context.translator.set_language("zh_CN")
    window = MainWindow(context)
    window.resize(1280, 800)
    window.show()
    assert wait_for_scan(window)
    try:
        assert window._duplicate_pages_action.text() == "重复页检查…"
        assert "重复页检查…" in [action.text() for action in window._tools_menu.actions()]
        spec = window._commands.require("tools.duplicate_pages")
        assert spec.title_key == "tools.duplicate_pages"
        assert spec.enabled is not None

        opened: list[object] = []
        monkeypatch.setattr(
            "media_library.ui.main_window_actions.exec_and_release",
            lambda dialog: opened.append(dialog),
        )
        window._duplicate_pages_action.trigger()
        qapp.processEvents()
        assert len(opened) == 1
        dialog = opened[0]
        assert isinstance(dialog, DuplicatePagesDialog)
        assert dialog._task_center is window._task_center
        _close(qapp, dialog)

        captured: list[str] = []
        monkeypatch.setattr(
            window._task_center,
            "cancel_job",
            lambda key: captured.append(key) or True,
        )
        record = ActivityRecord(
            id="activity-test",
            kind="comic_pages",
            title_key="activity.task.comic_pages",
            status="running",
        )
        assert window._cancel_activity_record(record) is True
        assert captured == [COMIC_PAGES_JOB_KEY]
    finally:
        _close(qapp, window)


def _sample_page(
    path: str,
    item_title: str,
    relative_path: str,
    page_format: str,
    page_number: int,
    page_label: str,
) -> DuplicatePage:
    return DuplicatePage(
        path=Path(path),
        item_id=1,
        item_title=item_title,
        relative_path=relative_path,
        format=page_format,
        page_number=page_number,
        page_label=page_label,
        width=160,
        height=220,
    )


def _sample_report() -> DuplicatePageReport:
    long_dir = (
        r"C:\Comics\A very long anthology title that keeps wrapping across rows"
        r"\volume-0001-revised-edition"
    )
    cbz_path = f"{long_dir}\\alpha-collection-with-a-long-file-name.cbz"
    pdf_path = r"C:\PDF\scanned-artbook-volume-03-revised-printing.pdf"
    first = DuplicatePageGroup(
        pages=(
            _sample_page(
                cbz_path,
                "漫画合集 第一卷 / 完整标题用于检查换行",
                "chapter-01/001.png",
                "cbz",
                1,
                "chapter-01/001.png",
            ),
            _sample_page(
                cbz_path,
                "漫画合集 第一卷 / 完整标题用于检查换行",
                "chapter-03/012.png",
                "cbz",
                12,
                "chapter-03/012.png",
            ),
            _sample_page(
                pdf_path,
                "扫描版画册 第三册（修订版）",
                "pdf/scanned-artbook-volume-03-revised-printing.pdf",
                "pdf",
                4,
                "",
            ),
        )
    )
    second = DuplicatePageGroup(
        pages=(
            _sample_page(
                cbz_path,
                "漫画合集 第一卷 / 完整标题用于检查换行",
                "chapter-02/004.png",
                "cbz",
                4,
                "chapter-02/004.png",
            ),
            _sample_page(
                cbz_path,
                "漫画合集 第一卷 / 完整标题用于检查换行",
                "chapter-02/004-copy.png",
                "cbz",
                5,
                "chapter-02/004-copy.png",
            ),
        )
    )
    issues = (
        DuplicatePageIssue(Path(r"C:\Comics\locked.cbz"), "encrypted"),
        DuplicatePageIssue(Path(r"C:\Comics\broken.cbz"), "corrupt"),
        DuplicatePageIssue(Path(r"C:\Comics\huge.cbz"), "limit"),
    )
    return DuplicatePageReport(
        scanned_files=12,
        scanned_pages=480,
        blank_pages=9,
        groups=(first, second),
        issues=issues,
        cancelled=False,
    )


def test_dialog_layout_audit_all_languages_themes_and_sizes(
    qapp: QApplication, pages_context
) -> None:
    report = _sample_report()
    try:
        for language in AUDIT_LANGUAGES:
            for theme in ("default", "dark"):
                pages_context.translator.set_language(language)
                apply_app_style(qapp, theme, language)
                for size in ((840, 580), (1120, 720)):
                    center = TaskCenter()
                    dialog = DuplicatePagesDialog(pages_context, center)
                    dialog.resize(*size)
                    dialog.show()
                    qapp.processEvents()
                    try:
                        assert dialog.size().width() == size[0]
                        assert dialog.size().height() == size[1]
                        idle_findings = audit_layout(dialog)
                        assert idle_findings == [], format_findings(
                            f"duplicate-pages-idle-{language}-{theme}-{size[0]}",
                            idle_findings,
                        )
                        dialog._render_report(report)
                        qapp.processEvents()
                        assert dialog.results_list.count() == 7
                        assert dialog.issues_label.isVisible() is True
                        findings = audit_layout(dialog)
                        assert findings == [], format_findings(
                            f"duplicate-pages-{language}-{theme}-{size[0]}",
                            findings,
                        )
                        for row in range(dialog.results_list.count()):
                            item = dialog.results_list.item(row)
                            assert item is not None and item.sizeHint().height() > 0
                    finally:
                        _close(qapp, dialog)
                        center.shutdown()
                        center.deleteLater()
                        qapp.processEvents()
    finally:
        pages_context.translator.set_language("zh_CN")
        apply_app_style(qapp, "default", "zh_CN")
