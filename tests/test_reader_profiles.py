"""Reader profile memory (N-03): series keys, sparse overrides and write-back rules."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from media_library.database import Database
from media_library.reader_profiles import (
    READER_PROFILE_FIELDS,
    ReaderProfileService,
    series_key_for_title,
)

DEFAULTS = {
    "direction": "ltr",
    "layout": "single",
    "fit": "height",
    "webtoon": False,
    "immersive": True,
}


def _database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "library.db")
    assert database.initialize() == 25
    with database.connection() as connection:
        connection.execute(
            """
            INSERT INTO library_roots (
                id, category, volume_serial, volume_label, relative_path,
                last_known_path, is_default, created_at
            ) VALUES (1, 'images', '', '', '', ?, 1, 'now')
            """,
            (str(tmp_path / "图片"),),
        )
        connection.commit()
    return database


def _add_item(database: Database, item_id: int, title: str, *, name: str | None = None) -> None:
    entry_name = title if name is None else name
    with database.connection() as connection:
        connection.execute(
            """
            INSERT INTO library_items (
                id, root_id, relative_path, name, title, category, kind, indexed_at
            ) VALUES (?, 1, ?, ?, ?, 'images', 'folder', 'now')
            """,
            (item_id, entry_name, entry_name, title),
        )
        connection.commit()


def _rows(database: Database) -> list[sqlite3.Row]:
    with database.connection() as connection:
        return list(connection.execute("SELECT * FROM reader_profiles ORDER BY id"))


def _raw_profile(database: Database, *, item_id: int | None, series_key: str | None) -> dict:
    with database.connection() as connection:
        if item_id is not None:
            row = connection.execute(
                "SELECT profile_json FROM reader_profiles WHERE item_id = ?", (item_id,)
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT profile_json FROM reader_profiles WHERE item_id IS NULL AND series_key = ?",
                (series_key,),
            ).fetchone()
    assert row is not None
    data = json.loads(row["profile_json"])
    assert isinstance(data, dict)
    return data


# ------------------------------------------------------------------ series keys


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("某作品 第1卷", "某作品"),
        ("某作品 第２話", "某作品"),
        ("某作品 - 第03回", "某作品"),
        ("某作品 Vol.02", "某作品"),
        ("某作品 Volume 3", "某作品"),
        ("Ｍｏｂ Ｐｓｙｃｈｏ 第2話", "mob psycho"),
        ("Mob Psycho 100", "mob psycho"),
        ("某作品（2）", "某作品"),
        ("某作品 #12", "某作品"),
        ("某作品 第1卷 上册", "某作品 第1卷 上册"),
        ("1984", "1984"),
        ("第1卷", "第1卷"),
        ("  某作品  ", "某作品"),
        ("某作品 - ", "某作品"),
    ],
)
def test_series_key_strips_volume_markers_and_normalizes(title: str, expected: str) -> None:
    assert series_key_for_title(title) == expected


@pytest.mark.parametrize("title", ["", "   ", "\u3000"])
def test_series_key_blank_titles_have_no_key(title: str) -> None:
    assert series_key_for_title(title) is None


def test_series_key_for_item_reads_library_title_and_falls_back_to_name(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第02卷")
    _add_item(database, 2, "   ", name="备用名 第1卷")
    service = ReaderProfileService(database)
    assert service.series_key_for_item(1) == "某作品"
    assert service.series_key_for_item(2) == "备用名"
    assert service.series_key_for_item(999) is None


# ------------------------------------------------------------------ effective profile


def test_effective_profile_merges_item_over_series_over_defaults_per_field(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    service = ReaderProfileService(database)
    assert (
        service.write_preference(item_id=1, series_key="某作品", field="direction", value="rtl")
        == "series"
    )
    assert (
        service.write_preference(item_id=1, series_key="某作品", field="fit", value="width")
        == "series"
    )
    assert (
        service.write_preference(
            item_id=1, series_key="某作品", field="fit", value="original", item_only=True
        )
        == "item"
    )

    merged = service.effective_profile(DEFAULTS, item_id=1, series_key="某作品")
    assert merged == {
        "direction": "rtl",
        "layout": "single",
        "fit": "original",
        "webtoon": False,
        "immersive": True,
    }
    assert tuple(merged) == READER_PROFILE_FIELDS


def test_effective_profile_ignores_corrupt_or_invalid_rows(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    with database.connection() as connection:
        connection.execute(
            "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
            "VALUES (1, NULL, 'not json', 'now')"
        )
        connection.execute(
            "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
            "VALUES (NULL, '某作品', ?, 'now')",
            (
                json.dumps(
                    {
                        "direction": "ttb",
                        "layout": "double",
                        "fit": 3,
                        "webtoon": "yes",
                        "immersive": 1,
                        "unknown": "x",
                    }
                ),
            ),
        )
        connection.commit()
    service = ReaderProfileService(database)
    assert service.get_item_profile(1) == {}
    assert service.get_series_profile("某作品") == {"layout": "double"}
    merged = service.effective_profile(DEFAULTS, item_id=1, series_key="某作品")
    assert merged == {**DEFAULTS, "layout": "double"}


def test_effective_profile_ignores_non_object_json(tmp_path: Path) -> None:
    database = _database(tmp_path)
    with database.connection() as connection:
        connection.execute(
            "INSERT INTO reader_profiles (item_id, series_key, profile_json, updated_at) "
            "VALUES (NULL, '某作品', '[\"rtl\"]', 'now')"
        )
        connection.commit()
    service = ReaderProfileService(database)
    assert service.get_series_profile("某作品") == {}


# ------------------------------------------------------------------ write-back rules


def test_write_preference_defaults_to_series_and_keeps_only_changed_fields(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    service = ReaderProfileService(database)

    assert (
        service.write_preference(item_id=1, series_key="某作品", field="direction", value="rtl")
        == "series"
    )
    assert _raw_profile(database, item_id=None, series_key="某作品") == {"direction": "rtl"}
    assert [row["item_id"] for row in _rows(database)] == [None]

    assert (
        service.write_preference(item_id=1, series_key="某作品", field="fit", value="width")
        == "series"
    )
    assert _raw_profile(database, item_id=None, series_key="某作品") == {
        "direction": "rtl",
        "fit": "width",
    }


def test_existing_item_override_field_is_updated_in_place(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    _add_item(database, 2, "某作品 第2卷")
    service = ReaderProfileService(database)
    assert (
        service.write_preference(
            item_id=1, series_key="某作品", field="layout", value="double", item_only=True
        )
        == "item"
    )

    assert (
        service.write_preference(item_id=1, series_key="某作品", field="layout", value="single")
        == "item"
    )
    assert _raw_profile(database, item_id=1, series_key=None) == {"layout": "single"}
    assert service.get_series_profile("某作品") == {}

    # A different field without an item override still joins the series layer.
    assert (
        service.write_preference(item_id=1, series_key="某作品", field="direction", value="rtl")
        == "series"
    )
    merged = service.effective_profile(DEFAULTS, item_id=1, series_key="某作品")
    assert (merged["layout"], merged["direction"]) == ("single", "rtl")
    sibling = service.effective_profile(DEFAULTS, item_id=2, series_key="某作品")
    assert (sibling["layout"], sibling["direction"]) == ("single", "rtl")


def test_item_only_toggle_and_missing_series_key_write_item_row(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    service = ReaderProfileService(database)
    assert (
        service.write_preference(
            item_id=1, series_key="某作品", field="webtoon", value=True, item_only=True
        )
        == "item"
    )
    assert _raw_profile(database, item_id=1, series_key=None) == {"webtoon": True}
    assert service.get_series_profile("某作品") == {}

    assert (
        service.write_preference(item_id=1, series_key=None, field="immersive", value=False)
        == "item"
    )
    assert _raw_profile(database, item_id=1, series_key=None) == {
        "webtoon": True,
        "immersive": False,
    }


def test_write_preference_without_item_id_stays_session_only(tmp_path: Path) -> None:
    database = _database(tmp_path)
    service = ReaderProfileService(database)
    assert (
        service.write_preference(item_id=None, series_key="某作品", field="direction", value="rtl")
        == "session"
    )
    assert _rows(database) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("bogus", "x"),
        ("direction", "ttb"),
        ("layout", "triple"),
        ("fit", "cover"),
        ("webtoon", 1),
        ("webtoon", "yes"),
        ("immersive", "no"),
        ("immersive", 0),
    ],
)
def test_invalid_preferences_are_rejected_without_writes(
    tmp_path: Path, field: str, value: object
) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    service = ReaderProfileService(database)
    assert service.write_preference(item_id=1, series_key="某作品", field=field, value=value) == ""
    assert _rows(database) == []


# ------------------------------------------------------------------ inheritance and clearing


def test_series_profile_is_inherited_by_sibling_and_cleared(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    _add_item(database, 2, "某作品 第2卷")
    _add_item(database, 3, "别的作品 第1卷")
    service = ReaderProfileService(database)
    assert (
        service.write_preference(item_id=1, series_key="某作品", field="direction", value="rtl")
        == "series"
    )

    assert service.effective_profile(DEFAULTS, item_id=2, series_key="某作品")["direction"] == "rtl"
    assert (
        service.effective_profile(DEFAULTS, item_id=3, series_key="别的作品")["direction"] == "ltr"
    )
    assert service.has_series_profile("某作品") is True
    assert service.has_series_profile("别的作品") is False

    assert service.clear_series_profile("某作品") is True
    assert service.clear_series_profile("某作品") is False
    assert service.effective_profile(DEFAULTS, item_id=2, series_key="某作品")["direction"] == "ltr"
    assert service.has_series_profile("某作品") is False


def test_clear_item_profile_restores_series_layer(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    service = ReaderProfileService(database)
    service.write_preference(item_id=1, series_key="某作品", field="fit", value="width")
    service.write_preference(
        item_id=1, series_key="某作品", field="fit", value="original", item_only=True
    )
    assert service.has_item_profile(1) is True
    assert service.clear_item_profile(1) is True
    assert service.clear_item_profile(1) is False
    assert service.has_item_profile(1) is False
    merged = service.effective_profile(DEFAULTS, item_id=1, series_key="某作品")
    assert merged["fit"] == "width"


def test_deleting_item_cascades_item_profile_but_keeps_series_profile(tmp_path: Path) -> None:
    database = _database(tmp_path)
    _add_item(database, 1, "某作品 第1卷")
    _add_item(database, 2, "某作品 第2卷")
    service = ReaderProfileService(database)
    service.write_preference(
        item_id=1, series_key="某作品", field="direction", value="rtl", item_only=True
    )
    service.write_preference(item_id=1, series_key="某作品", field="fit", value="width")
    assert len(_rows(database)) == 2

    with closing(database.connect()) as connection:
        connection.execute("DELETE FROM library_items WHERE id = 1")
        connection.commit()

    rows = _rows(database)
    assert [row["item_id"] for row in rows] == [None]
    assert service.get_series_profile("某作品") == {"fit": "width"}
    # The surviving sibling inherits the series layer; a re-created item id starts clean.
    assert service.effective_profile(DEFAULTS, item_id=2, series_key="某作品")["fit"] == "width"


def test_series_lookup_normalizes_lookup_key(tmp_path: Path) -> None:
    database = _database(tmp_path)
    service = ReaderProfileService(database)
    service.write_preference(item_id=None, series_key="x", field="direction", value="rtl")
    assert _rows(database) == []
    assert (
        service.write_preference(item_id=None, series_key="某作品", field="direction", value="rtl")
        == "session"
    )
    assert service.get_series_profile("  某作品  ") == {}
    assert service.get_series_profile("") == {}
