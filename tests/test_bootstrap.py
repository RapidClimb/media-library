from __future__ import annotations

from pathlib import Path

from media_library.app import bootstrap


def test_bootstrap_prepares_local_runtime_and_settings(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path, console_log=False)

    assert context.paths.home == tmp_path.resolve()
    assert context.paths.database_path.is_file()
    assert context.paths.logs_dir.joinpath("application.log").is_file()
    assert context.schema_version == 1
    assert context.settings.language == "zh_CN"
    assert context.translator.language == "zh_CN"

    # A second bootstrap in the same home must be idempotent and retain settings.
    context.settings_store.save(type(context.settings)(language="en"))
    again = bootstrap(tmp_path, console_log=False)
    assert again.schema_version == 1
    assert again.translator.language == "en"
