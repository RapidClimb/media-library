"""B7: lightweight TestWorld / AppContextBuilder for real services on temp data.

Only existing production services are constructed (via ``bootstrap`` with
online metadata disabled); tests can add synthetic media files, override a
context field, and clean the temporary world up afterwards.  No real media
directory, credential store, network or installed application is touched.
"""

from __future__ import annotations

import dataclasses
import logging
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from media_library.app import AppContext, bootstrap
from media_library.categories import FOLDER_CATEGORIES
from media_library.path_identity import is_within, normalize_relative_key


class TestWorld:
    """Isolated temporary home, database, media roots, and real AppContext."""

    __test__ = False  # imported helper, not a pytest test class

    def __init__(
        self,
        *,
        root: Path,
        home: Path,
        media_dir: Path,
        context: AppContext,
        added_root_ids: tuple[int, ...],
    ) -> None:
        self.root = root
        self.home = home
        self.media_dir = media_dir
        self.context = context
        self.added_root_ids = added_root_ids
        self._cleaned = False

    @property
    def paths(self):
        return self.context.paths

    @property
    def database(self):
        return self.context.database

    @property
    def library(self):
        return self.context.library

    @property
    def backup_service(self):
        return self.context.backup_service

    @property
    def settings_store(self):
        return self.context.settings_store

    @property
    def bookmarks(self):
        return self.context.bookmarks

    @property
    def metadata(self):
        return self.context.metadata

    @property
    def text_index(self):
        return self.context.text_index

    @property
    def closed(self) -> bool:
        return self._cleaned

    def write_media(self, relative: str, data: bytes | str = b"x") -> Path:
        """Write one synthetic media file under this world's temporary media root."""
        normalized = normalize_relative_key(relative)
        if not normalized or ":" in normalized or Path(relative).is_absolute():
            raise ValueError(f"Unsafe TestWorld media path: {relative!r}")
        target = self.media_dir.joinpath(*normalized.split("/"))
        if not is_within(target, self.media_dir, resolve_links=False):
            raise ValueError(f"TestWorld media path escapes media root: {relative!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            target.write_text(data, encoding="utf-8")
        else:
            target.write_bytes(data)
        return target

    def cleanup(self) -> None:
        """Close handlers rooted here, then remove this temporary world (idempotent)."""
        if self._cleaned:
            return
        self._cleaned = True
        logger = logging.getLogger("media_library")
        for handler in tuple(logger.handlers):
            base_filename = getattr(handler, "baseFilename", None)
            if not base_filename:
                continue
            try:
                handler_path = Path(base_filename)
            except TypeError, ValueError:
                continue
            if is_within(handler_path, self.root, resolve_links=False):
                logger.removeHandler(handler)
                handler.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> TestWorld:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self.cleanup()
        return False

    @classmethod
    def create(
        cls,
        tmp_path: Path,
        *,
        name: str = "world",
        files: Mapping[str, bytes | str] | None = None,
        settings: Mapping[str, Any] | None = None,
        overrides: Mapping[str, object] | None = None,
        scan: bool = True,
    ) -> TestWorld:
        builder = AppContextBuilder(tmp_path, name=name)
        for relative, data in (files or {}).items():
            builder.add_file(relative, data)
        if settings:
            builder.with_settings(**dict(settings))
        for field_name, value in (overrides or {}).items():
            builder.with_override(field_name, value)
        if not scan:
            builder.with_scan(False)
        return builder.build()


class AppContextBuilder:
    """Builder owning temporary folders and constructing a TestWorld once."""

    def __init__(self, root: Path, *, name: str = "world") -> None:
        self.root = Path(root) / name
        self.home = self.root / "home"
        self.media_dir = self.root / "media"
        self._files: list[tuple[str, bytes | str]] = []
        self._settings_updates: dict[str, Any] = {}
        self._overrides: dict[str, object] = {}
        self._volume_resolver = None
        self._scan = True

    def add_file(self, relative: str, data: bytes | str = b"x") -> AppContextBuilder:
        normalized = normalize_relative_key(relative)
        if not normalized or ":" in normalized or Path(relative).is_absolute():
            raise ValueError(f"Unsafe TestWorld media path: {relative!r}")
        category = normalized.split("/", 1)[0]
        if category not in FOLDER_CATEGORIES:
            raise ValueError(
                f"TestWorld media paths must start with a folder category: {relative!r}"
            )
        self._files.append((normalized, data))
        return self

    def with_settings(self, **updates: Any) -> AppContextBuilder:
        self._settings_updates.update(updates)
        return self

    def with_override(self, field_name: str, value: object) -> AppContextBuilder:
        self._overrides[field_name] = value
        return self

    def with_volume_resolver(self, resolver: object) -> AppContextBuilder:
        self._volume_resolver = resolver
        return self

    def with_scan(self, enabled: bool = True) -> AppContextBuilder:
        self._scan = bool(enabled)
        return self

    def build(self) -> TestWorld:
        if self.root.exists() and any(self.root.iterdir()):
            raise ValueError(f"TestWorld root already exists and is not empty: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        files_by_category: set[str] = set()
        for relative, data in self._files:
            target = self.media_dir.joinpath(*relative.split("/"))
            if not is_within(target, self.media_dir, resolve_links=False):
                raise ValueError(f"TestWorld file escapes media root: {relative!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, str):
                target.write_text(data, encoding="utf-8")
            else:
                target.write_bytes(data)
            files_by_category.add(relative.split("/", 1)[0])

        valid_fields = {field.name for field in dataclasses.fields(AppContext)}
        unknown = sorted(set(self._overrides).difference(valid_fields))
        if unknown:
            raise ValueError(f"Unknown AppContext fields: {unknown}")

        context = bootstrap(
            self.home,
            console_log=False,
            volume_resolver=self._volume_resolver,
            online_metadata=False,
        )
        if context.dlsite_sync is not None:
            raise AssertionError("TestWorld must disable online metadata services")
        if self._settings_updates:
            settings = dataclasses.replace(context.settings_store.load(), **self._settings_updates)
            context.settings_store.save(settings)
            context = dataclasses.replace(context, settings=settings)

        added_root_ids: list[int] = []
        for category in FOLDER_CATEGORIES:
            if category not in files_by_category:
                continue
            folder = self.media_dir / category
            folder.mkdir(parents=True, exist_ok=True)
            record = context.library.add_root(category, folder)
            added_root_ids.append(record.id)

        if self._scan:
            report = context.library.scan()
            if report.error_count:
                raise AssertionError(f"TestWorld scan failed: {report.error_count} error(s)")
        if self._overrides:
            context = dataclasses.replace(context, **self._overrides)
        return TestWorld(
            root=self.root,
            home=self.home,
            media_dir=self.media_dir,
            context=context,
            added_root_ids=tuple(added_root_ids),
        )
