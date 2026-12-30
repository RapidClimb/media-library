"""N-17: first-run onboarding wizard and dismissible scan receipts."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication, QLabel
from ui_layout_audit import audit_layout, format_findings

from media_library.activity import (
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    ActivityRecord,
    classify_activity_error,
    sanitize_error_detail,
)
from media_library.app import bootstrap
from media_library.library import RootScanResult, ScanReport
from media_library.onboarding import (
    OnboardingState,
    OnboardingStore,
    ScanReceipt,
    build_scan_receipt,
    needs_first_run_wizard,
)
from media_library.ui.first_run_wizard import FirstRunWizardDialog
from media_library.ui.main_window import MainWindow
from media_library.ui.scan_receipt import SCAN_RECEIPT_COUNTDOWN_MS, ScanReceiptBar
from media_library.ui.theme import apply_app_style


def _wait_until(qapp: QApplication, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return False


_DIR_MTIME_NS = 1_700_000_000_000_000_000


def _make_folder(base: Path, name: str) -> Path:
    folder = base / name
    alpha = folder / "Alpha"
    beta = folder / "Beta"
    alpha.mkdir(parents=True, exist_ok=True)
    beta.mkdir(parents=True, exist_ok=True)
    (alpha / "readme.txt").write_text("alpha", encoding="utf-8")
    # Pin directory mtimes so Windows' delayed directory-time update cannot
    # turn a routine second scan into a false "updated" entry.
    for directory in (alpha, beta):
        os.utime(directory, ns=(_DIR_MTIME_NS, _DIR_MTIME_NS))
    return folder


def _fresh_context(tmp_path: Path):
    context = bootstrap(tmp_path / "home", console_log=False)
    context.translator.set_language("zh_CN")
    return context


def _top_strip_colors(bar: ScanReceiptBar) -> list[str]:
    """Sampled top-edge colours, one per logical column of the receipt bar."""
    image = bar.grab().toImage()
    dpr = image.devicePixelRatio() or 1.0
    y = min(image.height() - 1, int(1.5 * dpr))
    return [
        image.pixelColor(min(image.width() - 1, int((x + 0.5) * dpr)), y).name().upper()
        for x in range(bar.width())
    ]


# ---------------------------------------------------------------------- service


def test_onboarding_store_round_trip_and_safe_fallback(tmp_path: Path) -> None:
    path = tmp_path / "onboarding.json"
    store = OnboardingStore(path)
    assert store.load() == OnboardingState()

    assert store.mark_completed(skipped=False) is True
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema"] == 1
    assert saved["completed"] is True
    assert saved["skipped"] is False
    assert isinstance(saved["completed_at"], float)
    loaded = store.load()
    assert loaded.completed is True and loaded.skipped is False

    # Corruption and unknown versions fall back to a not-completed state.
    path.write_text("{broken", encoding="utf-8")
    assert store.load() == OnboardingState()
    path.write_text(json.dumps({"schema": 99, "completed": True}), encoding="utf-8")
    assert store.load() == OnboardingState()
    path.write_text(json.dumps({"schema": 1, "completed": "yes"}), encoding="utf-8")
    assert store.load() == OnboardingState()

    assert store.mark_completed(skipped=True) is True
    assert store.load().skipped is True


def test_needs_first_run_wizard_conditions() -> None:
    default_roots = [type("Root", (), {"is_default": True})()]
    custom_roots = [type("Root", (), {"is_default": False})()]

    # Fresh install: empty library with only auto-seeded default roots.
    assert needs_first_run_wizard(OnboardingState(), roots=default_roots, has_items=False)
    # Literal "no roots" empty library.
    assert needs_first_run_wizard(OnboardingState(), roots=[], has_items=False)
    # Already configured custom root or any catalog item never nags.
    assert not needs_first_run_wizard(OnboardingState(), roots=custom_roots, has_items=False)
    assert not needs_first_run_wizard(OnboardingState(), roots=default_roots, has_items=True)
    # Completed or skipped stays quiet.
    assert not needs_first_run_wizard(OnboardingState(completed=True), roots=[], has_items=False)


def test_scan_report_counts_added_updated_skipped(tmp_path: Path) -> None:
    context = _fresh_context(tmp_path)
    for root in context.library.list_roots():
        context.library.remove_root(root.id)
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)

    first = context.library.scan(["games"])
    assert first.added_count == 2
    assert first.updated_count == 0
    assert first.skipped_count == 0
    assert first.failed_count == 0
    assert first.indexed_count == 2

    second = context.library.scan(["games"])
    assert second.added_count == 0
    assert second.updated_count == 0
    assert second.skipped_count == 2
    assert second.failed_count == 0
    assert second.indexed_count == 2

    readme = folder / "Alpha" / "readme.txt"
    readme.write_text("alpha changed size", encoding="utf-8")
    (folder / "Beta" / "readme.txt").write_text("beta", encoding="utf-8")
    os.utime(folder / "Beta", ns=(_DIR_MTIME_NS + 1_000_000_000,) * 2)
    third = context.library.scan(["games"])
    assert third.added_count == 0
    assert third.updated_count == 1
    assert third.skipped_count == 1
    assert third.failed_count == 0


def test_scan_report_counts_offline_root_as_failed(tmp_path: Path, resolver_class) -> None:
    context = _fresh_context(tmp_path)
    for root in context.library.list_roots():
        context.library.remove_root(root.id)
    drive = tmp_path / "drive"
    folder = _make_folder(drive, "Games")
    context.library.resolver = resolver_class({"VOL1": drive})
    context.library.add_root("games", folder)
    assert context.library.scan(["games"]).added_count == 2

    context.library.resolver = resolver_class({})
    report = context.library.scan(["games"])
    assert report.offline_count == 1
    assert report.failed_count == 1
    assert report.roots[0].failed == 1


def test_build_scan_receipt_counts_duration_and_sanitized_reasons(tmp_path: Path) -> None:
    secret = r"C:\Users\alice\token=supersecret\private"
    report = ScanReport(
        (
            RootScanResult(
                1,
                "games",
                "scanned",
                str(tmp_path),
                5,
                0,
                added=3,
                updated=1,
                skipped=1,
            ),
            RootScanResult(
                2,
                "videos",
                "error",
                secret,
                0,
                0,
                error=f"PermissionError: [WinError 5] {secret}",
                failed=1,
            ),
        )
    )
    record = ActivityRecord(
        id="scan-1",
        kind="scan",
        title_key="activity.task.scan",
        status=STATUS_SUCCEEDED,
        started_at=100.0,
        finished_at=102.4,
    )
    receipt = build_scan_receipt(record, report)
    assert (receipt.added, receipt.updated, receipt.skipped, receipt.failed) == (3, 1, 1, 1)
    assert receipt.elapsed_seconds == pytest.approx(2.4)
    assert receipt.reason_keys == ("activity.error.permission",)
    assert "supersecret" not in repr(receipt)

    failed_record = ActivityRecord(
        id="scan-2",
        kind="scan",
        title_key="activity.task.scan",
        status=STATUS_FAILED,
        started_at=10.0,
        finished_at=10.5,
        error=f"PermissionError: {secret} token=abc",
    )
    failed_receipt = build_scan_receipt(failed_record, None)
    assert failed_receipt.failed == 1
    assert failed_receipt.reason_keys == (classify_activity_error(failed_record.error),)
    assert "supersecret" not in repr(failed_receipt)
    assert sanitize_error_detail(failed_record.error).find("supersecret") == -1


# ---------------------------------------------------------------------- UI flow


def test_fresh_empty_install_shows_wizard_and_skip_persists(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        assert _wait_until(qapp, lambda: window._first_run_wizard is not None)
        wizard = window._first_run_wizard
        assert wizard is not None and wizard.isVisible()
        assert wizard.current_step == 0
        assert wizard.step_label.text().startswith("01 / 03")
        assert len(wizard.boundary_labels) == 3
        assert all(label.text().strip() for label in wizard.boundary_labels)
        assert wizard.skip_button.isVisible()

        wizard.skip_button.click()
        qapp.processEvents()
        assert not wizard.isVisible()
        state = OnboardingStore(context.paths.data_dir / "onboarding.json").load()
        assert state.completed is True
        assert state.skipped is True
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()

    restarted = MainWindow(context)
    try:
        restarted.show()
        assert wait_for_scan(restarted) is True
        _wait_until(qapp, lambda: restarted._startup_phase == 3)
        qapp.processEvents()
        assert restarted._first_run_wizard is None
    finally:
        restarted.close()
        restarted.deleteLater()
        qapp.processEvents()


def test_existing_custom_root_does_not_trigger_wizard(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        _wait_until(qapp, lambda: window._startup_phase == 3)
        qapp.processEvents()
        assert window._first_run_wizard is None
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_wizard_drop_preview_add_confirm_scan_and_open_inbox(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    for root in context.library.list_roots():
        context.library.remove_root(root.id)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        assert _wait_until(qapp, lambda: window._first_run_wizard is not None)
        wizard = window._first_run_wizard
        assert wizard is not None

        wizard.next_button.click()
        qapp.processEvents()
        assert wizard.current_step == 1
        assert wizard.confirm_button.isEnabled() is False

        folder = _make_folder(tmp_path / "library", "Games")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(folder))])
        assert wizard.handle_drop_mime(mime) is True
        qapp.processEvents()
        assert Path(wizard.path_edit.text()) == folder.resolve()
        # Dropping only prepares the path; it must never add or scan by itself.
        assert context.library.list_roots() == []
        assert wizard.confirm_button.isEnabled() is True

        wizard.confirm_button.click()
        roots = context.library.list_roots()
        assert len(roots) == 1
        assert roots[0].category == "games"
        assert Path(roots[0].last_known_path) == folder.resolve()

        assert _wait_until(
            qapp,
            lambda: wizard.current_step == 2 and wizard.receipt is not None,
            timeout=8.0,
        )
        receipt = wizard.receipt
        assert receipt is not None
        assert receipt.added == 2
        assert receipt.failed == 0
        assert "新增 2" in wizard.summary_label.text()
        assert "耗时" in wizard.summary_label.text()
        assert wizard.finish_button.isEnabled() is True
        assert wizard.view_activity_button.isEnabled() is True
        assert wizard.open_inbox_button.isEnabled() is True

        wizard.open_inbox_button.click()
        qapp.processEvents()
        assert not wizard.isVisible()
        assert window.current_category == "inbox"
        state = OnboardingStore(context.paths.data_dir / "onboarding.json").load()
        assert state.completed is True
        assert state.skipped is False
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_scan_receipt_bar_from_activity_event_dismiss_and_inbox(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    OnboardingStore(context.paths.data_dir / "onboarding.json").mark_completed()
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        assert _wait_until(
            qapp,
            lambda: (
                window._last_scan_receipt is not None and not window._scan_receipt_bar.isHidden()
            ),
        )
        receipt = window._last_scan_receipt
        assert receipt is not None
        assert receipt.added == 2
        assert receipt.failed == 0
        bar = window._scan_receipt_bar
        assert "新增 2" in bar.summary_label.text()
        assert "跳过 0" in bar.summary_label.text()
        assert "查看活动" in bar.activity_button.text()
        assert "打开未分类" in bar.inbox_button.text()
        assert "耗时" in bar.summary_label.text()
        assert bar.error_label.isHidden() is True

        bar.close_button.click()
        qapp.processEvents()
        assert bar.isHidden() is True
        assert window._last_scan_receipt is None

        window._show_scan_receipt(receipt)
        qapp.processEvents()
        assert bar.isVisible() is True
        bar.inbox_button.click()
        qapp.processEvents()
        assert window.current_category == "inbox"
        assert bar.isHidden() is True
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_scan_receipt_countdown_strip_drains_and_auto_dismisses(
    qapp: QApplication, tmp_path: Path
) -> None:
    context = _fresh_context(tmp_path)
    bar = ScanReceiptBar(context.translator.tr, countdown_ms=500)
    dismissed: list[str] = []
    bar.dismiss_requested.connect(lambda: (dismissed.append("dismiss"), bar.hide()))
    bar.set_receipt(ScanReceipt(added=2, skipped=1, elapsed_seconds=1.0))
    bar.resize(360, 64)
    try:
        assert SCAN_RECEIPT_COUNTDOWN_MS == 5000
        assert bar.countdown_ms == 500
        assert bar.countdown_progress() == 1.0
        bar.show()
        qapp.processEvents()
        assert bar._countdown_timer.isActive() is True

        # Freeze at half time to verify the left-anchored 3 px signal fill.
        bar._countdown_timer.stop()
        bar._countdown_remaining_ms = bar.countdown_ms // 2
        bar.update()
        qapp.processEvents()
        colors = _top_strip_colors(bar)
        assert abs(colors.count("#FFFA00") - bar.width() // 2) <= 2
        assert colors[1] == "#FFFA00"
        assert colors[-3] != "#FFFA00"

        # Replacing the receipt while visible restarts the countdown.
        bar.set_receipt(ScanReceipt(added=5, updated=1, elapsed_seconds=2.0))
        assert bar.countdown_progress() == 1.0
        assert bar._countdown_timer.isActive() is True
        assert (
            _wait_until(
                qapp,
                lambda: dismissed == ["dismiss"] and bar.isHidden(),
                timeout=2.0,
            )
            is True
        )
        assert bar.countdown_progress() == 0.0
        assert bar._countdown_timer.isActive() is False

        # Showing the receipt again starts a fresh countdown; hiding stops it.
        bar.show()
        qapp.processEvents()
        assert bar._countdown_timer.isActive() is True
        assert bar.countdown_progress() > 0.8
        bar.hide()
        qapp.processEvents()
        assert bar._countdown_timer.isActive() is False
    finally:
        bar.hide()
        bar.deleteLater()
        qapp.processEvents()


def test_startup_scan_receipt_countdown_auto_dismiss_and_restart(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    OnboardingStore(context.paths.data_dir / "onboarding.json").mark_completed()
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        assert _wait_until(
            qapp,
            lambda: (
                window._last_scan_receipt is not None and not window._scan_receipt_bar.isHidden()
            ),
        )
        bar = window._scan_receipt_bar
        receipt = window._last_scan_receipt
        assert receipt is not None
        assert SCAN_RECEIPT_COUNTDOWN_MS == 5000
        assert bar.countdown_ms == 5000
        assert bar._countdown_timer.isActive() is True
        assert bar.countdown_progress() > 0.5
        assert _top_strip_colors(bar)[1] == "#FFFA00"

        # Shorten only this instance to prove the host auto-closes and clears it.
        bar._countdown_ms = 160
        bar.restart_countdown()
        assert bar.countdown_progress() == 1.0
        assert (
            _wait_until(
                qapp,
                lambda: bar.isHidden() and window._last_scan_receipt is None,
                timeout=2.0,
            )
            is True
        )
        assert bar._countdown_timer.isActive() is False
        assert bar.countdown_progress() == 0.0

        # Showing the receipt again starts over; manual dismissal cancels it.
        window._show_scan_receipt(receipt)
        qapp.processEvents()
        assert bar.isVisible() is True
        assert bar._countdown_timer.isActive() is True
        assert bar.countdown_progress() == 1.0
        window._dismiss_scan_receipt()
        qapp.processEvents()
        assert bar.isHidden() is True
        assert bar._countdown_timer.isActive() is False
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_partial_scan_failure_receipt_is_sanitized_and_view_activity(
    qapp: QApplication, tmp_path: Path, wait_for_scan, monkeypatch
) -> None:
    context = _fresh_context(tmp_path)
    OnboardingStore(context.paths.data_dir / "onboarding.json").mark_completed()
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)
    window = MainWindow(context)
    try:
        window.show()
        assert wait_for_scan(window) is True
        _wait_until(qapp, lambda: not window._scan_receipt_bar.isHidden())
        window._dismiss_scan_receipt()

        secret_path = r"C:\Users\alice\token=supersecret\private"
        report = ScanReport(
            (
                RootScanResult(
                    1,
                    "games",
                    "scanned",
                    str(folder),
                    2,
                    0,
                    added=1,
                    skipped=1,
                ),
                RootScanResult(
                    2,
                    "videos",
                    "error",
                    secret_path,
                    0,
                    0,
                    error=f"PermissionError: [WinError 5] {secret_path}",
                    failed=1,
                ),
            )
        )
        monkeypatch.setattr(
            context.library,
            "scan",
            lambda categories=None, root_ids=None, *, is_cancelled=None: report,
        )
        opened: list[bool] = []
        monkeypatch.setattr(window, "_open_activity_panel", lambda: opened.append(True))

        window._start_scan()
        assert _wait_until(
            qapp,
            lambda: (
                window._last_scan_receipt is not None
                and window._last_scan_receipt.failed == 1
                and not window._scan_receipt_bar.isHidden()
            ),
        )
        bar = window._scan_receipt_bar
        receipt = window._last_scan_receipt
        assert receipt is not None
        assert receipt.added == 1
        assert receipt.skipped == 1
        assert receipt.failed == 1
        assert receipt.reason_keys == ("activity.error.permission",)
        assert "新增 1" in bar.summary_label.text()
        assert "失败 1" in bar.summary_label.text()
        assert not bar.error_label.isHidden()
        assert "没有权限访问所需文件" in bar.error_label.text()
        all_text = " ".join(label.text() for label in bar.findChildren(QLabel))
        assert "supersecret" not in all_text
        assert "WinError" not in all_text
        assert "C:\\Users" not in all_text

        bar.activity_button.click()
        qapp.processEvents()
        assert opened == [True]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_wizard_view_activity_and_finish_signals(qapp: QApplication, tmp_path: Path) -> None:
    context = _fresh_context(tmp_path)
    wizard = FirstRunWizardDialog(context.library, context.translator.tr)
    events: list[str] = []
    wizard.activity_requested.connect(lambda: events.append("activity"))
    wizard.inbox_requested.connect(lambda: events.append("inbox"))
    try:
        wizard.show()
        qapp.processEvents()
        wizard._goto_step(2)
        wizard.set_scan_receipt(
            ScanReceipt(
                added=1,
                updated=2,
                skipped=3,
                failed=1,
                elapsed_seconds=1.2,
                reason_keys=("activity.error.permission",),
            )
        )
        qapp.processEvents()
        assert "新增 1" in wizard.summary_label.text()
        assert "更新 2" in wizard.summary_label.text()
        assert "跳过 3" in wizard.summary_label.text()
        assert "失败 1" in wizard.summary_label.text()
        assert "没有权限访问所需文件" in wizard.error_label.text()

        wizard.view_activity_button.click()
        qapp.processEvents()
        assert events == ["activity"]
        assert wizard.outcome == "completed"
        assert not wizard.isVisible()
    finally:
        wizard.deleteLater()
        qapp.processEvents()

    wizard2 = FirstRunWizardDialog(context.library, context.translator.tr)
    wizard2.show()
    wizard2._goto_step(2)
    wizard2.set_scan_receipt(ScanReceipt(added=1))
    wizard2.open_inbox_button.click()
    qapp.processEvents()
    assert wizard2.outcome == "completed"
    wizard2.deleteLater()
    qapp.processEvents()


def test_retranslate_updates_wizard_and_receipt_bar(qapp: QApplication, tmp_path: Path) -> None:
    context = _fresh_context(tmp_path)
    wizard = FirstRunWizardDialog(context.library, context.translator.tr)
    try:
        wizard.show()
        wizard._goto_step(2)
        wizard.set_scan_receipt(
            ScanReceipt(added=2, failed=1, reason_keys=("activity.error.permission",))
        )
        context.translator.set_language("en")
        wizard.retranslate()
        qapp.processEvents()
        assert wizard.step_label.text().startswith("03 / 03")
        assert "Added 2" in wizard.summary_label.text()
        assert (
            "Permission" in wizard.error_label.text()
            or "permission" in wizard.error_label.text().lower()
        )
    finally:
        wizard.deleteLater()
        context.translator.set_language("zh_CN")
        qapp.processEvents()

    context.translator.set_language("en")
    t = context.translator.tr
    bar = ScanReceiptBar(t)
    bar.set_receipt(
        ScanReceipt(added=4, updated=1, skipped=2, failed=0, elapsed_seconds=3.0),
        t,
    )
    assert "Added 4" in bar.summary_label.text()
    assert "View activity" in bar.activity_button.text()
    context.translator.set_language("ja")
    bar.retranslate(context.translator.tr)
    qapp.processEvents()
    assert "追加 4" in bar.summary_label.text()
    context.translator.set_language("zh_CN")
    bar.deleteLater()
    qapp.processEvents()


# ---------------------------------------------------------------------- layout audit


@pytest.mark.parametrize("size", [(680, 540), (760, 620)])
def test_wizard_layout_audit_all_languages_themes_and_steps(
    qapp: QApplication, tmp_path: Path, size: tuple[int, int]
) -> None:
    context = _fresh_context(tmp_path)
    folder = _make_folder(tmp_path / "library", "Games")
    dialog = FirstRunWizardDialog(context.library, context.translator.tr)
    try:
        dialog.resize(*size)
        dialog.show()
        for theme in ("default", "dark"):
            for language in ("zh_CN", "en", "ja"):
                context.translator.set_language(language)
                apply_app_style(qapp, theme, language)
                dialog.resize(*size)
                qapp.processEvents()

                dialog._goto_step(0)
                qapp.processEvents()
                findings = audit_layout(dialog)
                assert findings == [], format_findings(f"{language} {theme} {size} step0", findings)

                dialog._goto_step(1)
                dialog.set_folder_path(folder)
                qapp.processEvents()
                findings = audit_layout(dialog)
                assert findings == [], format_findings(f"{language} {theme} {size} step1", findings)

                dialog._goto_step(2)
                dialog.set_scan_receipt(
                    ScanReceipt(
                        added=12,
                        updated=3,
                        skipped=40,
                        failed=1,
                        elapsed_seconds=75.4,
                        reason_keys=("activity.error.permission",),
                    )
                )
                qapp.processEvents()
                findings = audit_layout(dialog)
                assert findings == [], format_findings(f"{language} {theme} {size} step2", findings)
    finally:
        dialog.close()
        dialog.deleteLater()
        apply_app_style(qapp, "default", "zh_CN")
        context.translator.set_language("zh_CN")
        qapp.processEvents()


def test_main_window_with_scan_receipt_layout_audit_all_languages_and_themes(
    qapp: QApplication, tmp_path: Path, wait_for_scan
) -> None:
    context = _fresh_context(tmp_path)
    OnboardingStore(context.paths.data_dir / "onboarding.json").mark_completed()
    folder = _make_folder(tmp_path / "library", "Games")
    context.library.add_root("games", folder)
    window = MainWindow(context)
    try:
        window.resize(1120, 680)
        window.show()
        assert wait_for_scan(window) is True
        assert _wait_until(
            qapp,
            lambda: (
                window._last_scan_receipt is not None and not window._scan_receipt_bar.isHidden()
            ),
        )
        for theme in ("default", "dark"):
            for language in ("zh_CN", "en", "ja"):
                assert window.set_language(language) is True
                apply_app_style(qapp, theme, language)
                window.resize(1120, 680)
                qapp.processEvents()
                qapp.processEvents()
                # Six audits can outlast the 5 s countdown; freeze it per pass.
                window._scan_receipt_bar._countdown_timer.stop()
                assert window._scan_receipt_bar.isVisible() is True
                findings = audit_layout(window)
                assert findings == [], format_findings(f"{language} {theme} main+receipt", findings)
    finally:
        window.close()
        window.deleteLater()
        apply_app_style(qapp, "default", "zh_CN")
        context.translator.set_language("zh_CN")
        qapp.processEvents()
