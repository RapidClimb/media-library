"""Regression tests for local metadata, cover path, and index rollback hardening."""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

import pytest

from media_library import search_index
from media_library.database import Database
from media_library.metadata import covers as covers_module
from media_library.metadata import local_sources


def _ogg_page(payload: bytes, segments: bytes) -> bytes:
    header = b"OggS" + b"\x00" * 22 + bytes([len(segments)]) + segments
    return header + payload


def test_oversized_zip_member_is_rejected(tmp_path: Path) -> None:
    archive_path = tmp_path / "sample.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("ComicInfo.xml", b"0123456789")
    with zipfile.ZipFile(archive_path) as archive:
        info = archive.getinfo("ComicInfo.xml")
        assert local_sources._read_zip_member(archive, info, limit=4) is None
        assert local_sources._read_zip_member(archive, info, limit=10) == b"0123456789"


def test_ogg_comment_packet_respects_byte_cap(tmp_path: Path, monkeypatch) -> None:
    comment = b"TITLE=Example"
    comment_packet = (
        b"\x03vorbis"
        + (0).to_bytes(4, "little")
        + (1).to_bytes(4, "little")
        + len(comment).to_bytes(4, "little")
        + comment
    )
    ogg_path = tmp_path / "sample.ogg"
    ogg_path.write_bytes(
        _ogg_page(b"a" * 255, bytes([255, 0]))
        + _ogg_page(comment_packet, bytes([len(comment_packet)]))
    )
    assert local_sources.parse_audio_file(ogg_path) is not None
    monkeypatch.setattr(local_sources, "MAX_AUDIO_TAG_BYTES", 100)
    assert local_sources._parse_ogg_tags(ogg_path) is None


def test_local_cover_path_and_stored_manual_name_reject_traversal(tmp_path: Path) -> None:
    item_dir = tmp_path / "library" / "item"
    item_dir.mkdir(parents=True)
    (tmp_path / "outside.jpg").write_bytes(b"x")
    with pytest.raises(ValueError):
        local_sources.resolve_local_cover_path(item_dir, is_folder=False, relative="../outside.jpg")
    with pytest.raises(ValueError):
        local_sources.resolve_local_cover_path(item_dir, is_folder=True, relative="sub/cover.jpg")

    covers_dir = tmp_path / "covers"
    covers_dir.mkdir()
    (covers_dir / "manual_1.jpg").write_bytes(b"x")
    assert covers_module._safe_stored_filename("../outside.jpg") is None
    state = covers_module.resolve_cover_source(
        covers_dir,
        manual_filename="../outside.jpg",
        provider_id=None,
        provider_item_id=None,
        local_relative="../outside.jpg",
        item_path=item_dir,
        is_folder=False,
        available=True,
    )
    assert state.source == "none"


def test_search_index_rolls_back_failed_rebuild(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "library.sqlite")
    database.initialize()
    with database.connection() as connection:
        connection.execute("DELETE FROM app_meta WHERE key = ?", (search_index.INDEX_VERSION_KEY,))
        connection.commit()

        def failing_rebuild(conn: sqlite3.Connection) -> None:
            conn.execute(search_index._INSERT_COLLECTION)
            raise sqlite3.OperationalError("simulated rebuild failure")

        monkeypatch.setattr(search_index, "rebuild", failing_rebuild)
        assert search_index.ensure(connection) is False
        assert not connection.in_transaction
        assert connection.execute("SELECT COUNT(*) FROM library_search").fetchone()[0] == 0


def test_search_entity_ids_rolls_back_failed_query(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "library.sqlite")
    database.initialize()
    with database.connection() as connection:
        connection.execute(
            "INSERT INTO collections(name, description, created_at, updated_at) "
            "VALUES('atlas', '', '2026-01-01', '2026-01-01')"
        )
        connection.commit()

        def failing_plan(conn, plan, entity_type, *, include_text):
            del plan, entity_type, include_text
            conn.execute(search_index._INSERT_COLLECTION)
            raise sqlite3.OperationalError("simulated query failure")

        monkeypatch.setattr(search_index, "ensure", lambda conn: True)
        monkeypatch.setattr(search_index, "_run_plan", failing_plan)
        monkeypatch.setattr(search_index, "_metadata_index_needs_rebuild", lambda conn: False)
        assert search_index.search_entity_ids(connection, "atlas", "collection") is None
        assert not connection.in_transaction
        assert connection.execute("SELECT COUNT(*) FROM library_search").fetchone()[0] == 0
