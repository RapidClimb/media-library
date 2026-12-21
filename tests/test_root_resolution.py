"""One root-folder resolution rule shared by the catalog, health, and fingerprints."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_library.database import Database
from media_library.fingerprint_index import FingerprintIndex, FingerprintIndexError
from media_library.library import (
    LibraryService,
    RootFolderResolution,
    resolve_root_folder,
)
from media_library.maintenance import (
    STATE_ONLINE,
    STATE_PATH_MISSING,
    STATE_VOLUME_OFFLINE,
    MaintenanceService,
)
from media_library.paths import AppPaths


def _write(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_env(tmp_path: Path, resolver_class) -> SimpleNamespace:
    volume = tmp_path / "volume"
    volume.mkdir()
    paths = AppPaths.for_home(tmp_path / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    assert database.initialize() == 24
    resolver = resolver_class({"VOL1": volume})
    library = LibraryService(database, paths, resolver)
    games = volume / "games"
    games.mkdir()
    _write(games / "Game.bin", b"payload")
    root = library.add_root("games", games)
    library.scan()
    return SimpleNamespace(
        volume=volume,
        paths=paths,
        database=database,
        resolver=resolver,
        library=library,
        maintenance=MaintenanceService(database, resolver=resolver, library=library),
        fingerprints=FingerprintIndex(database, library=library, resolver=resolver),
        games=games,
        root=root,
        item=next(item for item in library.list_items("games") if item.name == "Game.bin"),
    )


def _root_fields(database: Database, root_id: int) -> tuple[str, str, str]:
    connection = database.connect()
    try:
        row = connection.execute(
            "SELECT volume_serial, relative_path, last_known_path FROM library_roots WHERE id = ?",
            (root_id,),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    return (
        str(row["volume_serial"] or ""),
        str(row["relative_path"] or ""),
        str(row["last_known_path"]),
    )


def _resolve(env: SimpleNamespace, root_id: int) -> RootFolderResolution:
    serial, relative, last_known = _root_fields(env.database, root_id)
    return resolve_root_folder(
        env.resolver,
        volume_serial=serial,
        relative_path=relative,
        last_known_path=last_known,
    )


def test_online_root_resolves_identically_in_catalog_health_and_fingerprints(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    record = next(root for root in env.library.list_roots() if root.id == env.root.id)
    assert record.online is True
    assert record.resolved_root is not None
    assert record.resolved_root.resolve() == env.games.resolve()
    health = next(
        entry for entry in env.maintenance.list_root_health() if entry.root_id == env.root.id
    )
    assert health.state == STATE_ONLINE
    assert health.resolved_root == record.resolved_root
    assert (
        env.fingerprints.item_full_path(env.item.id)
        == record.resolved_root / env.item.relative_path
    )
    resolution = _resolve(env, env.root.id)
    assert resolution == RootFolderResolution(path=record.resolved_root, volume_mounted=True)


def test_path_missing_and_volume_offline_states_agree_across_modules(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)

    # Volume is still mounted, but the registered relative folder is not.
    env.games.rename(env.volume / "games-away")
    record = next(root for root in env.library.list_roots() if root.id == env.root.id)
    assert record.online is False
    assert record.resolved_root is None
    health = next(
        entry for entry in env.maintenance.list_root_health() if entry.root_id == env.root.id
    )
    assert health.state == STATE_PATH_MISSING
    assert health.resolved_root is None
    assert _resolve(env, env.root.id) == RootFolderResolution(path=None, volume_mounted=True)
    with pytest.raises(FingerprintIndexError, match="offline or its folder cannot be found"):
        env.fingerprints.item_full_path(env.item.id)

    # Volume itself is no longer available. There is no last-known-path fallback
    # for roots that store a volume serial.
    (env.volume / "games-away").rename(env.games)
    env.resolver.remove("VOL1")
    record = next(root for root in env.library.list_roots() if root.id == env.root.id)
    assert record.online is False
    assert record.resolved_root is None
    health = next(
        entry for entry in env.maintenance.list_root_health() if entry.root_id == env.root.id
    )
    assert health.state == STATE_VOLUME_OFFLINE
    assert health.resolved_root is None
    assert _resolve(env, env.root.id) == RootFolderResolution(path=None, volume_mounted=False)
    with pytest.raises(FingerprintIndexError, match="offline or its folder cannot be found"):
        env.fingerprints.item_full_path(env.item.id)

    # Reconnecting the same volume restores all three views.
    env.resolver.register("VOL1", env.volume)
    assert next(root for root in env.library.list_roots() if root.id == env.root.id).online is True
    assert env.fingerprints.item_full_path(env.item.id) == env.games / env.item.relative_path


def test_locator_oserror_is_reported_as_volume_offline_everywhere(tmp_path, resolver_class) -> None:
    env = _make_env(tmp_path, resolver_class)

    class BrokenLocateResolver:
        def identify(self, path: Path):
            return env.resolver.identify(path)

        def locate(self, volume_serial: str, fallback_path: Path) -> Path | None:
            raise OSError("volume table is unavailable")

    broken = BrokenLocateResolver()
    library = LibraryService(env.database, env.paths, resolver=broken)
    maintenance = MaintenanceService(env.database, resolver=broken, library=library)
    fingerprints = FingerprintIndex(env.database, library=library, resolver=broken)

    record = next(root for root in library.list_roots() if root.id == env.root.id)
    assert record.online is False
    assert record.resolved_root is None
    health = next(entry for entry in maintenance.list_root_health() if entry.root_id == env.root.id)
    assert health.state == STATE_VOLUME_OFFLINE
    assert health.resolved_root is None
    serial, relative, last_known = _root_fields(env.database, env.root.id)
    assert resolve_root_folder(
        broken,
        volume_serial=serial,
        relative_path=relative,
        last_known_path=last_known,
    ) == RootFolderResolution(path=None, volume_mounted=False)
    with pytest.raises(FingerprintIndexError):
        fingerprints.item_full_path(env.item.id)


def test_legacy_root_without_serial_uses_last_known_path_in_all_consumers(
    tmp_path, resolver_class
) -> None:
    env = _make_env(tmp_path, resolver_class)
    legacy = tmp_path / "legacy-videos"
    _write(legacy / "clip.mp4", b"video")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    connection = env.database.connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO library_roots (
                category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES ('videos', '', '', '', ?, 0, ?)
            """,
            (str(legacy), now),
        )
        legacy_root_id = int(cursor.lastrowid)
        cursor = connection.execute(
            """
            INSERT INTO library_items (
                root_id, relative_path, name, title, category, kind,
                size_bytes, modified_ns, is_missing, indexed_at
            ) VALUES (?, 'clip.mp4', 'clip.mp4', 'clip', 'videos', 'mp4', 5, 1, 0, ?)
            """,
            (legacy_root_id, now),
        )
        legacy_item_id = int(cursor.lastrowid)
        connection.commit()
    finally:
        connection.close()

    record = next(root for root in env.library.list_roots() if root.id == legacy_root_id)
    assert record.volume_serial == ""
    assert record.online is True
    assert record.resolved_root == legacy
    health = next(
        entry for entry in env.maintenance.list_root_health() if entry.root_id == legacy_root_id
    )
    assert health.state == STATE_ONLINE
    assert health.resolved_root == legacy
    assert env.fingerprints.item_full_path(legacy_item_id) == legacy / "clip.mp4"
    assert _resolve(env, legacy_root_id) == RootFolderResolution(path=legacy, volume_mounted=True)

    # Removing the last-known folder is path_missing, not volume_offline: there
    # is no serial to consult for this legacy root.
    legacy.rename(tmp_path / "legacy-videos-away")
    record = next(root for root in env.library.list_roots() if root.id == legacy_root_id)
    assert record.online is False
    assert record.resolved_root is None
    health = next(
        entry for entry in env.maintenance.list_root_health() if entry.root_id == legacy_root_id
    )
    assert health.state == STATE_PATH_MISSING
    assert health.resolved_root is None
    assert _resolve(env, legacy_root_id) == RootFolderResolution(path=None, volume_mounted=True)
    with pytest.raises(FingerprintIndexError):
        env.fingerprints.item_full_path(legacy_item_id)
