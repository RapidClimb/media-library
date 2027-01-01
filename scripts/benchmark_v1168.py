"""Synthetic 1.16.8 smoke benchmark for natural sorting, mixed scan and image albums.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\benchmark_v1168.py --mixed-files 3000 --images 1000

Only uses a temporary home and generated placeholder files; never touches real
media or the developer's runtime data.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

from media_library.app import bootstrap
from media_library.path_identity import natural_key

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from safe_removal import temporary_managed_dir  # noqa: E402


def _best[T](repeat: int, function: Callable[[], T]) -> tuple[T, float]:
    """Run a measurement repeatedly and return its result and fastest wall time."""
    result: T | None = None
    timings: list[float] = []
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        result = function()
        timings.append(time.perf_counter() - started)
    assert result is not None
    return result, min(timings)


def run_case(mixed_files: int, images: int, folders: int, repeat: int = 3) -> dict[str, object]:
    repeat = max(1, repeat)
    bench_root = Path(__file__).resolve().parent.parent / ".local" / "bench-v1168"
    with temporary_managed_dir(bench_root, "run-") as tmp:
        home = tmp / "home"
        context = bootstrap(home, console_log=False)
        mixed_root = context.mixed.ensure_root()
        per_folder = max(1, mixed_files // max(1, folders))
        created = 0
        for folder_index in range(folders):
            folder = mixed_root / f"主题 {folder_index + 1:03d}"
            folder.mkdir(parents=True, exist_ok=True)
            for file_index in range(per_folder):
                if created >= mixed_files:
                    break
                suffix = ".jpg" if file_index % 5 else ".txt"
                (folder / f"媒体 {file_index + 1:05d}{suffix}").write_bytes(b"x")
                created += 1
        image_root = home / "图片"
        for index in range(images):
            folder = image_root / f"相册 {index % 25:02d}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"图片 {index + 1:05d}.jpg").write_bytes(b"x")

        names = [f"旅行 Episode {index}" for index in range(max(1000, mixed_files))]
        sort_started = time.perf_counter()
        sorted(names, key=natural_key)
        sort_seconds = time.perf_counter() - sort_started

        mixed_started = time.perf_counter()
        mixed_report = context.mixed.scan()
        mixed_seconds = time.perf_counter() - mixed_started
        _, warm_mixed_seconds = _best(repeat, context.mixed.scan)
        collections, collections_seconds = _best(repeat, context.mixed.list_collections)
        root_members_seconds = 0.0
        if collections:
            _, root_members_seconds = _best(
                repeat, lambda: context.mixed.list_root_members(collections[0].id)
            )
        context.library.scan(["images"])

        root_entries, root_seconds = _best(repeat, context.images.root_entries)
        album_seconds = 0.0
        first_album = next((entry for entry in root_entries if entry.kind == "image_folder"), None)
        if first_album is not None and first_album.folder_path:
            view, album_seconds = _best(
                repeat, lambda: context.images.open_folder(first_album.folder_path)
            )
            _ = view.image_count

        return {
            "mixed_files_requested": mixed_files,
            "mixed_files_created": created,
            "mixed_collections_scanned": mixed_report.scanned,
            "mixed_scan_seconds": round(mixed_seconds, 4),
            "mixed_scan_warm_seconds": round(warm_mixed_seconds, 4),
            "mixed_scan_warm_runs": repeat,
            "mixed_list_collections_seconds": round(collections_seconds, 4),
            "mixed_list_root_members_seconds": round(root_members_seconds, 4),
            "image_files_created": images,
            "image_root_entries": len(root_entries),
            "image_root_seconds": round(root_seconds, 4),
            "image_root_runs": repeat,
            "image_album_open_seconds": round(album_seconds, 4),
            "natural_sort_names": len(names),
            "natural_sort_seconds": round(sort_seconds, 4),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed-files", type=int, default=1000)
    parser.add_argument("--images", type=int, default=500)
    parser.add_argument("--folders", type=int, default=20)
    parser.add_argument(
        "--repeat", type=int, default=3, help="best-of N for repeated read/warm scans"
    )
    args = parser.parse_args()
    print(
        json.dumps(
            run_case(args.mixed_files, args.images, args.folders, args.repeat),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
