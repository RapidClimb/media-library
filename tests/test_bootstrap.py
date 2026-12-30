from __future__ import annotations

from pathlib import Path

import pytest

from media_library.app import AppInstanceError, bootstrap, release_instance_lock


def test_bootstrap_prepares_local_runtime_and_settings(qapp, tmp_path: Path) -> None:
    context = bootstrap(tmp_path, console_log=False)

    assert context.paths.home == tmp_path.resolve()
    assert context.paths.database_path.is_file()
    assert context.paths.logs_dir.joinpath("application.log").is_file()
    assert context.schema_version == 26
    assert context.settings.language == "zh_CN"
    assert context.translator.language == "zh_CN"
    assert len(context.library.list_roots()) == 5
    for folder_name in ("游戏", "番剧", "视频", "图片", "音声"):
        assert (tmp_path / folder_name).is_dir()
    assert (tmp_path / "待整理").is_dir()
    assert context.inbox.directory == (tmp_path / "待整理").resolve()

    # A second bootstrap in the same home must be idempotent and retain settings.
    context.settings_store.save(type(context.settings)(language="en"))
    again = bootstrap(tmp_path, console_log=False)
    assert again.schema_version == 26
    assert again.translator.language == "en"
    assert len(again.library.list_roots()) == 5


def test_bootstrap_single_instance_lock_rejects_second_gui_context(qapp, tmp_path: Path) -> None:
    home = tmp_path / "single-instance-home"
    bootstrap(home, console_log=False, single_instance=True)
    try:
        with pytest.raises(AppInstanceError):
            bootstrap(home, console_log=False, single_instance=True)
    finally:
        release_instance_lock()
    second = bootstrap(home, console_log=False, single_instance=True)
    assert second is not None
    release_instance_lock()
