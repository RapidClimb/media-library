"""N-13: session-bound duplicate / similar review decisions and read-only cleanup list."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from media_library.storage import (
    EVIDENCE_FULL_SHA256,
    DuplicateGroup,
    DuplicateReport,
    MediaFileRecord,
    SimilarImageGroup,
    SimilarImageReport,
)
from media_library.storage.decisions import (
    DECISION_MARKS,
    EXPORT_FORMAT,
    EXPORT_VERSION,
    KIND_DUPLICATE,
    KIND_SIMILAR,
    MARK_ALTERNATIVE,
    MARK_DUPLICATE,
    MARK_UNRELATED,
    ROLE_PRIMARY,
    ROLE_UNMARKED,
    CleanupEntry,
    DecisionFile,
    DecisionGroupSpec,
    DecisionSession,
    duplicate_group_specs,
    duplicate_session,
    similar_group_specs,
    similar_session,
)


def _record(path: Path, root: str = "library:1") -> MediaFileRecord:
    return MediaFileRecord(
        path=path,
        relative_path=f"album/{path.name}",
        size_bytes=path.stat().st_size if path.is_file() else 128,
        category="images",
        root_id=root,
        volume_key="VOLA",
    )


def _write(path: Path, data: bytes = b"same-bytes") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _spec(key: str, *paths: Path | str, evidence: str = "") -> DecisionGroupSpec:
    files = []
    for raw in paths:
        path = Path(raw)
        files.append(
            DecisionFile(
                path=str(path),
                relative_path=f"album/{path.name}",
                size_bytes=path.stat().st_size if path.is_file() else 64,
            )
        )
    return DecisionGroupSpec(key=key, files=tuple(files), evidence=evidence)


@pytest.fixture
def two_groups(tmp_path: Path) -> tuple[DecisionGroupSpec, DecisionGroupSpec]:
    first = _spec(
        "sim:0", _write(tmp_path / "a.png"), _write(tmp_path / "b.png"), _write(tmp_path / "c.png")
    )
    second = _spec("sim:1", _write(tmp_path / "d.png"), _write(tmp_path / "e.png", b"other"))
    return first, second


def test_primary_and_marks_are_tracked_per_group(two_groups) -> None:
    first, second = two_groups
    session = DecisionSession(KIND_SIMILAR, (first, second))
    a, b, c = (record.path for record in first.files)
    d = second.files[0].path

    assert session.unprocessed_keys() == ("sim:0", "sim:1")
    assert session.primary("sim:0") is None
    assert session.marks("sim:0") == {}
    assert session.can_undo is False

    assert session.set_primary("sim:0", b) is True
    assert session.primary("sim:0") == b
    assert session.is_processed("sim:0") is True
    assert session.is_processed("sim:1") is False
    assert session.unprocessed_keys() == ("sim:1",)
    assert session.can_undo is True

    # Setting the same primary again is not a new undo step.
    assert session.set_primary("sim:0", b) is False

    assert session.set_mark("sim:0", a, MARK_DUPLICATE) is True
    assert session.set_mark("sim:0", c, MARK_ALTERNATIVE) is True
    assert session.marks("sim:0") == {a: MARK_DUPLICATE, c: MARK_ALTERNATIVE}
    assert session.mark_of("sim:0", b) == ""

    # The primary cannot carry a mark; unknown paths, groups and marks are rejected.
    with pytest.raises(ValueError):
        session.set_mark("sim:0", b, MARK_UNRELATED)
    with pytest.raises(ValueError):
        session.set_mark("sim:0", d, MARK_DUPLICATE)
    with pytest.raises(ValueError):
        session.set_mark("sim:0", a, "delete")
    with pytest.raises(KeyError):
        session.set_mark("missing", a, MARK_DUPLICATE)
    with pytest.raises(KeyError):
        session.set_primary("missing", a)
    with pytest.raises(KeyError):
        session.marks("missing")
    with pytest.raises(ValueError):
        session.set_primary("sim:0", d)
    with pytest.raises(KeyError):
        session.group("missing")
    assert session.marks("sim:1") == {}


def test_marks_switch_clear_and_undo_steps_restore_each_group(two_groups) -> None:
    first, second = two_groups
    session = DecisionSession(KIND_SIMILAR, (first, second))
    a, b, _c = (record.path for record in first.files)
    d, e = (record.path for record in second.files)

    session.set_mark("sim:0", a, MARK_DUPLICATE)
    session.set_primary("sim:0", b)
    session.set_mark("sim:1", d, MARK_UNRELATED)
    session.mark_group_unrelated("sim:1")

    assert session.primary("sim:1") == d
    assert session.marks("sim:1") == {e: MARK_UNRELATED}
    assert session.counts().processed == 2

    # Undo walks backwards across groups:
    # sim:1 mark -> sim:1 primary -> sim:0 primary -> sim:0 mark.
    assert session.undo() == "sim:1"
    assert session.primary("sim:1") is None
    assert session.marks("sim:1") == {d: MARK_UNRELATED}
    assert session.undo() == "sim:1"
    assert session.marks("sim:1") == {}
    assert session.undo() == "sim:0"
    assert session.primary("sim:0") is None
    assert session.marks("sim:0") == {a: MARK_DUPLICATE}
    assert session.undo() == "sim:0"
    assert session.marks("sim:0") == {}
    assert session.undo() is None
    assert session.can_undo is False
    assert session.unprocessed_keys() == ("sim:0", "sim:1")

    # Making a marked file the primary clears its mark in the same undoable step.
    session.set_primary("sim:0", b)
    session.set_mark("sim:0", a, MARK_DUPLICATE)
    session.set_primary("sim:0", a)
    assert session.primary("sim:0") == a
    assert session.marks("sim:0") == {}
    assert session.undo() == "sim:0"
    assert session.primary("sim:0") == b
    assert session.marks("sim:0") == {a: MARK_DUPLICATE}


def test_mark_group_unrelated_keeps_primary_and_is_idempotent(two_groups) -> None:
    first, _second = two_groups
    session = DecisionSession(KIND_SIMILAR, (first,))
    a, b, c = (record.path for record in first.files)

    assert session.mark_group_unrelated("sim:0") is True
    assert session.primary("sim:0") == a
    assert session.marks("sim:0") == {b: MARK_UNRELATED, c: MARK_UNRELATED}
    assert session.mark_group_unrelated("sim:0") is False
    assert session.counts().unrelated == 2
    assert session.cleanup_candidates() == ()
    assert session.undo() == "sim:0"
    assert session.is_processed("sim:0") is False

    session.set_primary("sim:0", c)
    session.mark_group_unrelated("sim:0")
    assert session.primary("sim:0") == c
    assert session.marks("sim:0") == {a: MARK_UNRELATED, b: MARK_UNRELATED}


def test_cleanup_list_contains_only_duplicate_marks_and_flags_missing_files(tmp_path: Path) -> None:
    keep = _write(tmp_path / "keep.png", b"k")
    duplicate = _write(tmp_path / "dup.png", b"duplicate-bytes")
    alternative = _write(tmp_path / "alt.png", b"a")
    missing = tmp_path / "gone.png"
    session = DecisionSession(
        KIND_DUPLICATE,
        (_spec("dup:1", keep, duplicate), _spec("dup:2", alternative, missing)),
    )
    k, d = str(keep), str(duplicate)
    alt, gone = str(alternative), str(missing)

    session.set_primary("dup:1", k)
    session.set_mark("dup:1", d, MARK_DUPLICATE)
    session.set_mark("dup:2", alt, MARK_ALTERNATIVE)
    session.set_mark("dup:2", gone, MARK_DUPLICATE)
    session.set_mark("dup:2", alt, MARK_UNRELATED)

    candidates = session.cleanup_candidates()
    assert [entry.path for entry in candidates] == [d, gone]
    assert candidates[0] == CleanupEntry(
        group_key="dup:1",
        path=d,
        relative_path="album/dup.png",
        size_bytes=len(b"duplicate-bytes"),
        available=True,
    )
    assert candidates[1].available is False
    assert session.cleanup_paths() == (d,)
    assert session.copy_text() == d

    counts = session.counts()
    assert counts.groups == 2
    assert counts.processed == 2
    assert counts.unprocessed == 0
    assert counts.primary_chosen == 1
    assert counts.duplicate == 2
    assert counts.alternative == 0
    assert counts.unrelated == 1
    assert counts.unmarked == 0

    exported = session.build_export()
    assert exported["format"] == EXPORT_FORMAT
    assert exported["version"] == EXPORT_VERSION
    assert exported["kind"] == KIND_DUPLICATE
    assert exported["read_only"] is True
    assert exported["summary"] == {
        "groups": 2,
        "processed": 2,
        "unprocessed": 0,
        "primary_chosen": 1,
        "duplicate": 2,
        "alternative": 0,
        "unrelated": 1,
        "unmarked": 0,
    }
    first_export = exported["groups"][0]
    assert first_export["key"] == "dup:1"
    assert first_export["primary"] == k
    assert first_export["processed"] is True
    assert first_export["files"] == [
        {
            "path": k,
            "relative_path": "album/keep.png",
            "size_bytes": 1,
            "decision": ROLE_PRIMARY,
            "available": True,
        },
        {
            "path": d,
            "relative_path": "album/dup.png",
            "size_bytes": len(b"duplicate-bytes"),
            "decision": MARK_DUPLICATE,
            "available": True,
        },
    ]
    second_export = exported["groups"][1]
    assert [file["decision"] for file in second_export["files"]] == [
        MARK_UNRELATED,
        MARK_DUPLICATE,
    ]
    assert [file["available"] for file in second_export["files"]] == [True, False]
    assert exported["cleanup_candidates"] == [
        {
            "group_key": "dup:1",
            "path": d,
            "relative_path": "album/dup.png",
            "size_bytes": len(b"duplicate-bytes"),
            "available": True,
        },
        {
            "group_key": "dup:2",
            "path": gone,
            "relative_path": "album/gone.png",
            "size_bytes": 64,
            "available": False,
        },
    ]
    assert exported["copy_paths"] == [d]


def test_unmarked_files_export_with_their_role(two_groups) -> None:
    first, _second = two_groups
    session = DecisionSession(KIND_SIMILAR, (first,))
    exported = session.build_export()
    assert [file["decision"] for file in exported["groups"][0]["files"]] == [ROLE_UNMARKED] * 3
    assert exported["groups"][0]["primary"] is None
    assert exported["groups"][0]["processed"] is False
    assert exported["cleanup_candidates"] == []
    assert session.copy_text() == ""


def test_export_json_writes_only_the_chosen_file_and_leaves_media_untouched(tmp_path: Path) -> None:
    first = _write(tmp_path / "media" / "a.png", b"alpha")
    duplicate = _write(tmp_path / "media" / "a_copy.png", b"alpha")
    session = DecisionSession(KIND_DUPLICATE, (_spec("dup:1", first, duplicate),))
    session.set_primary("dup:1", str(first))
    session.set_mark("dup:1", str(duplicate), MARK_DUPLICATE)
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (first, duplicate)}
    target = tmp_path / "exports" / "cleanup-decisions.json"
    target.parent.mkdir()

    written = session.export_json(target)

    assert written == target
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload == session.build_export()
    assert payload["cleanup_candidates"][0]["path"] == str(duplicate)
    assert sorted(
        p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()
    ) == [
        "exports/cleanup-decisions.json",
        "media/a.png",
        "media/a_copy.png",
    ]
    after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (first, duplicate)}
    assert after == before


def test_review_flow_never_writes_deletes_or_renames_files(tmp_path: Path, monkeypatch) -> None:
    first = _write(tmp_path / "media" / "a.png", b"first")
    second = _write(tmp_path / "media" / "a_copy.png", b"first")
    third = _write(tmp_path / "media" / "alt.png", b"alt")
    session = DecisionSession(KIND_DUPLICATE, (_spec("dup:1", first, second, third),))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("decision review must never touch the filesystem for writing")

    for name in ("remove", "unlink", "rename", "replace", "rmdir"):
        monkeypatch.setattr(os, name, forbidden)
    for name in ("move", "rmtree", "copy", "copy2", "copytree"):
        monkeypatch.setattr(shutil, name, forbidden)
    for name in (
        "write_text",
        "write_bytes",
        "unlink",
        "rename",
        "replace",
        "mkdir",
        "rmdir",
        "touch",
    ):
        monkeypatch.setattr(Path, name, forbidden)

    session.set_primary("dup:1", str(first))
    session.set_mark("dup:1", str(second), MARK_DUPLICATE)
    session.set_mark("dup:1", str(second), MARK_ALTERNATIVE)
    session.set_mark("dup:1", str(third), MARK_UNRELATED)
    session.mark_group_unrelated("dup:1")
    session.cleanup_candidates()
    session.copy_text()
    session.build_export()
    session.undo()
    session.counts()
    assert len(session.unprocessed_keys()) == 0
    assert first.read_bytes() == b"first"


def test_factories_build_stable_keys_from_scan_reports(tmp_path: Path) -> None:
    first = _record(_write(tmp_path / "a.png", b"same"))
    second = _record(_write(tmp_path / "a_copy.png", b"same"))
    strict = _record(_write(tmp_path / "strict.png", b"other"))
    duplicate_report = DuplicateReport(
        scanned_files=2,
        candidate_groups=1,
        groups=(
            DuplicateGroup(
                size_bytes=4,
                digest="ab" * 32,
                evidence=EVIDENCE_FULL_SHA256,
                files=(first, second),
            ),
        ),
        errors=(),
        cancelled=False,
    )
    duplicate_specs = duplicate_group_specs(duplicate_report)
    assert [spec.key for spec in duplicate_specs] == [f"dup:{'ab' * 32}:4"]
    assert duplicate_specs[0].evidence == "ab" * 32
    assert [file.path for file in duplicate_specs[0].files] == [str(first.path), str(second.path)]
    duplicate = duplicate_session(duplicate_report)
    assert duplicate.kind == KIND_DUPLICATE
    assert duplicate.unprocessed_keys() == (duplicate_specs[0].key,)

    similar_report = SimilarImageReport(
        scanned_files=3,
        image_files=3,
        hashed_images=3,
        groups=(
            SimilarImageGroup(
                files=(first, second), max_distance=2, same_root=True, same_size=True
            ),
            SimilarImageGroup(
                files=(second, strict), max_distance=5, same_root=False, same_size=False
            ),
        ),
        errors=(),
        cancelled=False,
    )
    similar_specs = similar_group_specs(similar_report)
    assert [spec.key for spec in similar_specs] == ["sim:1", "sim:2"]
    assert similar_specs[0].evidence == "max_distance=2"
    assert similar_specs[1].evidence == "max_distance=5"
    similar = similar_session(similar_report)
    assert similar.kind == KIND_SIMILAR
    assert similar.unprocessed_keys() == ("sim:1", "sim:2")
    assert DecisionSession(KIND_DUPLICATE, ()).counts().groups == 0


def test_session_rejects_invalid_definitions(tmp_path: Path) -> None:
    good = _spec("sim:1", _write(tmp_path / "a.png"), _write(tmp_path / "b.png", b"b"))
    with pytest.raises(ValueError):
        DecisionSession("other", (good,))
    with pytest.raises(ValueError):
        DecisionSession(KIND_SIMILAR, (good, good))
    with pytest.raises(ValueError):
        DecisionSession(KIND_SIMILAR, (DecisionGroupSpec(key="empty", files=()),))
    duplicate_path = DecisionGroupSpec(key="sim:dup", files=(good.files[0], good.files[0]))
    with pytest.raises(ValueError):
        DecisionSession(KIND_SIMILAR, (duplicate_path,))
    session = DecisionSession(KIND_SIMILAR, (good,))
    with pytest.raises(ValueError):
        session.set_mark("sim:1", good.files[0].path, "not-a-mark")
    assert DECISION_MARKS == (MARK_DUPLICATE, MARK_ALTERNATIVE, MARK_UNRELATED)


def test_batch_marking_many_groups_stays_fast(tmp_path: Path) -> None:
    import time

    specs = []
    for index in range(300):
        files = tuple(
            DecisionFile(
                path=str(tmp_path / f"g{index:03d}_{member}.png"),
                relative_path=f"album/g{index:03d}_{member}.png",
                size_bytes=1024,
            )
            for member in range(4)
        )
        specs.append(DecisionGroupSpec(key=f"sim:{index}", files=files))
    session = DecisionSession(KIND_SIMILAR, specs)
    started = time.perf_counter()
    for spec in specs:
        session.set_primary(spec.key, spec.files[0].path)
        for file in spec.files[1:]:
            session.set_mark(spec.key, file.path, MARK_DUPLICATE)
    elapsed = time.perf_counter() - started
    counts = session.counts()
    assert counts.groups == 300
    assert counts.processed == 300
    assert counts.duplicate == 900
    assert counts.unmarked == 0
    assert len(session.cleanup_candidates()) == 900
    assert session.unprocessed_keys() == ()
    assert elapsed < 2.0, f"batch marking took {elapsed:.2f}s"
    undone = 0
    while session.undo() is not None:
        undone += 1
    assert undone == 1200
    assert session.counts().processed == 0
    assert session.unprocessed_keys() == tuple(spec.key for spec in specs)
