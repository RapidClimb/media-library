"""Shared synthetic-volume helpers for the read-only storage domain tests.

Every volume, root and media file here lives under pytest's ``tmp_path``; no
real drive or sample library is ever touched.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from media_library.database import Database
from media_library.library import CATEGORY_FOLDER_NAMES, LibraryService
from media_library.paths import AppPaths
from media_library.storage import StaticVolumeProvider, StorageInventory, VolumeRecord


def default_volumes(vol_a: Path, vol_b: Path) -> tuple[VolumeRecord, ...]:
    return (
        VolumeRecord(
            volume_key="VOLA",
            label="Volume A",
            mount_path=str(vol_a),
            total_bytes=1000,
            used_bytes=400,
            free_bytes=600,
        ),
        VolumeRecord(
            volume_key="VOLB",
            label="Volume B",
            mount_path=str(vol_b),
            total_bytes=2000,
            used_bytes=500,
            free_bytes=1500,
        ),
    )


@dataclass
class StorageWorld:
    """A synthetic two-volume world backed by ``tmp_path``."""

    vol_a: Path
    vol_b: Path
    paths: AppPaths
    database: Database
    library: LibraryService
    resolver: object
    volumes: tuple[VolumeRecord, ...]
    provider: StaticVolumeProvider
    inventory: StorageInventory

    def root_dir(self, category: str) -> Path:
        return self.paths.home / CATEGORY_FOLDER_NAMES[category]

    def mixed_dir(self) -> Path:
        return self.paths.mixed_collections_dir

    def write(self, folder: Path, relative_path: str, content: bytes = b"") -> Path:
        target = folder / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return target


def make_world(
    tmp_path: Path,
    resolver_class,
    *,
    volumes: tuple[VolumeRecord, ...] | None = None,
) -> StorageWorld:
    vol_a = (tmp_path / "vol_a").resolve()
    vol_b = (tmp_path / "vol_b").resolve()
    vol_a.mkdir(parents=True, exist_ok=True)
    vol_b.mkdir(parents=True, exist_ok=True)
    paths = AppPaths.for_home(vol_a / "home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    database.initialize()
    resolver = resolver_class({"VOLA": vol_a, "VOLB": vol_b})
    library = LibraryService(database, paths, resolver=resolver)
    library.ensure_default_library()
    paths.mixed_collections_dir.mkdir(parents=True, exist_ok=True)
    if volumes is None:
        volumes = default_volumes(vol_a, vol_b)
    provider = StaticVolumeProvider(volumes)
    inventory = StorageInventory(library, paths, provider)
    return StorageWorld(
        vol_a=vol_a,
        vol_b=vol_b,
        paths=paths,
        database=database,
        library=library,
        resolver=resolver,
        volumes=volumes,
        provider=provider,
        inventory=inventory,
    )
