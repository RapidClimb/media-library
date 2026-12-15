"""Optional debounced file-system watcher for library roots."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

logger = logging.getLogger(__name__)


class LibraryWatcher(QObject):
    """Watch library root folders and emit one debounced ``changed`` signal."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None, *, debounce_ms: int = 3000) -> None:
        super().__init__(parent)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_directory_changed)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(1, int(debounce_ms)))
        self._timer.timeout.connect(self._emit_changed)
        self._enabled = False
        self._paths: set[str] = set()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def watched_paths(self) -> set[str]:
        return set(self._paths)

    def set_enabled(
        self,
        enabled: bool,
        roots: Iterable[Path],
        *,
        force: bool = False,
    ) -> None:
        self._enabled = bool(enabled)
        self.set_roots(roots, force=force)
        if not self._enabled:
            self._timer.stop()
            existing = self._watcher.directories()
            if existing:
                self._watcher.removePaths(existing)
            self._paths = set()

    def set_roots(self, roots: Iterable[Path], *, force: bool = False) -> None:
        paths = sorted({str(Path(root).resolve()) for root in roots if Path(root).is_dir()})
        if not force and set(paths) == self._paths:
            return
        existing = self._watcher.directories()
        if existing:
            self._watcher.removePaths(existing)
        self._paths = set()
        if self._enabled and paths:
            if not self._watcher.addPaths(paths):
                logger.warning("Could not watch some library roots: %s", paths)
                paths = [path for path in paths if path in self._watcher.directories()]
            self._paths = set(paths)
        if not force:
            self._timer.stop()

    def _on_directory_changed(self, path: str) -> None:
        if not self._enabled:
            return
        logger.debug("Library root changed, re-arming scan: %s", path)
        self._timer.start()

    def _emit_changed(self) -> None:
        if self._enabled:
            self.changed.emit()

    def stop(self) -> None:
        self._enabled = False
        self._timer.stop()
        existing = self._watcher.directories()
        if existing:
            self._watcher.removePaths(existing)
        self._paths = set()
