from __future__ import annotations

import json
from pathlib import Path

from media_library.paths import ENV_HOME
from media_library.selfcheck import run_self_check


def test_selfcheck_reports_schema_translations_and_libmpv(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "self-check-home"
    monkeypatch.setenv(ENV_HOME, str(home))

    assert run_self_check() == 0
    report = json.loads((home / "data" / "self-check.json").read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["app_version"]
    assert report["home"] == str(home.resolve())
    checks = report["checks"]
    assert checks["schema_at_least_8"] is True
    assert checks["translation_keys"] == {"zh_CN": True, "en": True}
    assert checks["libmpv_found"] is True
    assert checks["libmpv_loaded"] is True
    assert checks["mpv_version"]
    assert (home / "data" / "library.db").is_file()
