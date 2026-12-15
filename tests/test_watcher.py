from __future__ import annotations

import time
from pathlib import Path

from media_library.tasks import LibraryWatcher


def test_library_watcher_debounces_changes_and_disables_cleanly(qapp, tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    watcher = LibraryWatcher(debounce_ms=20)
    seen: list[bool] = []
    watcher.changed.connect(lambda: seen.append(True))
    watcher.set_enabled(True, [root])
    assert watcher.enabled is True
    assert watcher.watched_paths == {str(root.resolve())}

    watcher._on_directory_changed(str(root))
    watcher._on_directory_changed(str(root))
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and not seen:
        qapp.processEvents()
        time.sleep(0.01)
    assert seen == [True]

    watcher.set_enabled(False, [root])
    assert watcher.enabled is False
    assert watcher.watched_paths == set()
    before = len(seen)
    watcher._on_directory_changed(str(root))
    deadline = time.monotonic() + 0.08
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert len(seen) == before
