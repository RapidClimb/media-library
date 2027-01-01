"""N-11 portable metadata package: settings entry and three-language labels."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

from PySide6.QtWidgets import QApplication

from media_library.app import bootstrap
from media_library.backup import BackupError
from media_library.ui.main_window import MainWindow
from media_library.ui.settings_dialog import SettingsDialog


def test_settings_storage_exports_portable_zip_retranslates_and_reports_failure(
    qapp: QApplication,
    tmp_path: Path,
    wait_for_scan,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    image = home / "图片" / "示例.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"png")
    context = bootstrap(home, console_log=False)
    window = MainWindow(context)
    window.show()
    qapp.processEvents()
    assert wait_for_scan(window) is True
    dialog = SettingsDialog(context, window)
    try:
        dialog.show()
        dialog._show_section("storage")
        qapp.processEvents()
        button = dialog._export_portable_button
        assert button.text() == "导出便携元数据包…"
        assert ".xmp" in button.toolTip() and "ZIP" in button.toolTip()
        assert button.isVisible()

        button.click()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            qapp.processEvents()
            if "便携元数据包" in dialog._storage_status_label.text():
                break
            time.sleep(0.01)
        qapp.processEvents()
        exports = list((home / "data" / "exports").glob("metadata-package-*.zip"))
        assert len(exports) == 1
        status = dialog._storage_status_label.text()
        assert "便携元数据包" in status
        assert str(exports[0]) in status
        with zipfile.ZipFile(exports[0]) as archive:
            assert "manifest.json" in archive.namelist()
            assert "图片/示例.png.xmp" in archive.namelist()

        for language, label in (
            ("en", "Export portable metadata package…"),
            ("ja", "メタデータパッケージを書き出す…"),
            ("zh_CN", "导出便携元数据包…"),
        ):
            context.translator.set_language(language)
            qapp.processEvents()
            assert button.text() == label
            assert button.toolTip()

        def fail(*_args, **_kwargs):
            raise BackupError("disk full")

        monkeypatch.setattr(context.backup_service, "export_portable_metadata", fail)
        dialog._on_export_portable_clicked()
        assert "导出便携元数据包失败" in dialog._storage_status_label.text()
        assert "disk full" in dialog._storage_status_label.text()
    finally:
        context.translator.set_language("zh_CN")
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()
        qapp.processEvents()
