from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_library.paths import ENV_HOME
from media_library.playback.runtime import find_libmpv_dir
from media_library.selfcheck import run_self_check
from media_library.settings import SETTINGS_SCHEMA_VERSION


def test_selfcheck_reports_schema_translations_and_libmpv(monkeypatch, tmp_path: Path) -> None:
    if find_libmpv_dir() is None:
        pytest.skip("libmpv runtime is not installed in .local/libmpv")
    home = tmp_path / "self-check-home"
    monkeypatch.setenv(ENV_HOME, str(home))

    assert run_self_check() == 0
    report = json.loads((home / "data" / "self-check.json").read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["report_version"] == 2
    assert report["app_version"]
    assert report["python_version"]
    assert report["home"] == str(home.resolve())
    checks = report["checks"]
    assert checks["schema_at_least_9"] is True
    assert checks["schema_at_least_10"] is True
    assert checks["schema_at_least_11"] is True
    assert checks["schema_at_least_12"] is True
    assert checks["schema_at_least_13"] is True
    assert checks["schema_at_least_14"] is True
    assert checks["schema_at_least_15"] is True
    assert checks["schema_at_least_16"] is True
    assert checks["schema_at_least_17"] is True
    assert checks["schema_at_least_18"] is True
    assert checks["schema_at_least_19"] is True
    assert checks["schema_at_least_26"] is True
    assert checks["schema"] == 26
    assert checks["database_integrity"] == "ok"
    assert checks["database_integrity_ok"] is True
    assert checks["translations_complete"] is True
    assert checks["translation_key_count"] > 100
    assert checks["image_avif"] is True
    assert checks["image_heif"] is True
    assert checks["settings_schema"] == SETTINGS_SCHEMA_VERSION == 13
    assert checks["auto_build_fingerprints"] is True
    assert checks["data_writable"] is True
    assert checks["thumbs_dir_ready"] is True
    assert checks["pending_tasks_readable"] is True
    assert checks["pending_metadata_failures"] == 0
    assert checks["library_items"] == 0
    assert checks["metadata_cache_entries"] == 0
    assert checks["translation_keys"] == {"zh_CN": True, "en": True, "ja": True}
    assert checks["libmpv_found"] is True
    assert checks["libmpv_loaded"] is True
    assert checks["mpv_version"]
    assert checks["pdf_available"] is True
    assert checks["qtpdf_version"]
    spec_text = (
        Path(__file__).resolve().parent.parent / "packaging" / "media_library.spec"
    ).read_text(encoding="utf-8")
    assert "PySide6.QtPdf" in spec_text
    assert "PySide6.QtPdfWidgets" in spec_text
    assert (home / "data" / "library.db").is_file()
