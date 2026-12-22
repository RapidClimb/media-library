from __future__ import annotations

import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from media_library.app import bootstrap
from media_library.metadata import (
    CoverError,
    MetadataCandidate,
    MetadataValidationError,
)
from media_library.metadata.local_sources import (
    discover_local_cover,
    parse_audio_file,
    parse_comic_archive,
    parse_comic_info,
    parse_epub_file,
    parse_epub_opf,
    parse_lrc,
    parse_nfo,
)
from media_library.metadata_health import collect_metadata_health, required_issues_for


def _write_png(path: Path, color: tuple[int, int, int] = (180, 40, 40)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 48), color).save(path, format="PNG")


def _scan_item(context, category: str, name: str) -> object:
    folder = (
        context.paths.home
        / {"voice": "音声", "videos": "视频", "games": "游戏", "anime": "番剧", "images": "图片"}[
            category
        ]
    )
    folder.mkdir(parents=True, exist_ok=True)
    context.library.scan(categories=[category])
    return next(item for item in context.library.list_items(category) if item.name == name)


# --------------------------------------------------------------------------- parsers


def test_parse_nfo_xml_and_plain_text() -> None:
    data = b"""<?xml version="1.0" encoding="utf-8"?>
    <movie>
      <title>Night Signal</title>
      <originaltitle>Night Signal Original</originaltitle>
      <studio>Orbit Works</studio>
      <developer>Orbit Dev</developer>
      <releasedate>2024-05-01</releasedate>
      <plot>  A   quiet   town.  </plot>
      <artist>Illustrator A</artist>
      <artist>Illustrator B</artist>
      <actor><name>Voice One</name><role>Lead</role></actor>
      <actor><name>Voice Two</name></actor>
    </movie>"""
    candidate = parse_nfo(data, "work.nfo")
    assert candidate is not None
    assert candidate.source_id == "nfo"
    assert candidate.fields["title"] == "Night Signal"
    assert candidate.fields["creator"] == "Orbit Works / Orbit Dev"
    assert candidate.fields["release_date"] == "2024-05-01"
    assert candidate.fields["description"] == "A quiet town."
    assert candidate.fields["artists"] == "Illustrator A, Illustrator B"
    assert candidate.fields["voice_actors"] == "Voice One, Voice Two"

    plain = parse_nfo(b"Just a short plot description.", "note.nfo")
    assert plain is not None
    assert plain.fields == {"description": "Just a short plot description."}
    assert parse_nfo(b"   ", "empty.nfo") is None


def test_parse_comic_info_loose_and_archive(tmp_path: Path) -> None:
    xml = b"""<ComicInfo>
      <Title>Issue One</Title>
      <Series>Signal Series</Series>
      <Writer>Writer A</Writer>
      <Penciller>Artist B</Penciller>
      <Year>2023</Year><Month>4</Month><Day>9</Day>
      <Summary>Short summary</Summary>
    </ComicInfo>"""
    candidate = parse_comic_info(xml, "ComicInfo.xml")
    assert candidate is not None
    assert candidate.fields["title"] == "Issue One"
    assert candidate.fields["original_title"] == "Signal Series"
    assert candidate.fields["creator"] == "Writer A"
    assert candidate.fields["artists"] == "Artist B"
    assert candidate.fields["release_date"] == "2023-04-09"
    assert parse_comic_info(b"<broken", "ComicInfo.xml") is None

    archive_path = tmp_path / "book.cbz"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("ComicInfo.xml", xml)
        archive.writestr("001.jpg", b"not an image")
    archive_candidate = parse_comic_archive(archive_path)
    assert archive_candidate is not None
    assert archive_candidate.source_ref == "book.cbz!/ComicInfo.xml"
    assert archive_candidate.fields["title"] == "Issue One"


def test_parse_epub_opf_and_file(tmp_path: Path) -> None:
    opf = b"""<?xml version="1.0"?>
    <package xmlns="http://www.idpf.org/2007/opf">
      <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
        <dc:title>Quiet Book</dc:title>
        <dc:creator>Author A</dc:creator>
        <dc:creator>Author B</dc:creator>
        <dc:date>2022-07-01</dc:date>
        <dc:description>&lt;p&gt;Book &lt;b&gt;summary&lt;/b&gt;&lt;/p&gt;</dc:description>
      </metadata>
    </package>"""
    candidate = parse_epub_opf(opf, "book.epub")
    assert candidate is not None
    assert candidate.fields["title"] == "Quiet Book"
    assert candidate.fields["creator"] == "Author A, Author B"
    assert candidate.fields["release_date"] == "2022-07-01"
    assert candidate.fields["description"] == "Book summary"

    epub_path = tmp_path / "book.epub"
    with zipfile.ZipFile(epub_path, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
        )
        archive.writestr("OEBPS/content.opf", opf)
    file_candidate = parse_epub_file(epub_path)
    assert file_candidate is not None
    assert file_candidate.source_ref == "book.epub"
    assert file_candidate.fields["title"] == "Quiet Book"


def test_parse_audio_tags_mp3_flac_m4a_wav(tmp_path: Path) -> None:
    def syncsafe(value: int) -> bytes:
        return bytes(
            [
                (value >> 21) & 0x7F,
                (value >> 14) & 0x7F,
                (value >> 7) & 0x7F,
                value & 0x7F,
            ]
        )

    def id3_frame(frame_id: bytes, payload: bytes) -> bytes:
        return frame_id + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload

    frames = b"".join(
        [
            id3_frame(b"TIT2", b"\x03Voice Title"),
            id3_frame(b"TPE1", b"\x03Performer"),
            id3_frame(b"TPE2", b"\x03Circle A"),
            id3_frame(b"TDRC", b"\x032024-02-03"),
            id3_frame(b"COMM", b"\x03eng\x00A comment"),
        ]
    )
    mp3_path = tmp_path / "track.mp3"
    mp3_path.write_bytes(b"ID3\x03\x00\x00" + syncsafe(len(frames)) + frames + b"\xff\xfb")
    mp3 = parse_audio_file(mp3_path)
    assert mp3 is not None
    assert mp3.fields["title"] == "Voice Title"
    assert mp3.fields["creator"] == "Circle A"
    assert mp3.fields["voice_actors"] == "Performer"
    assert mp3.fields["release_date"] == "2024-02-03"
    assert mp3.fields["description"] == "A comment"

    def vorbis_comment(comments: list[str]) -> bytes:
        vendor = b"test"
        block = len(vendor).to_bytes(4, "little") + vendor
        block += len(comments).to_bytes(4, "little")
        for item in comments:
            raw = item.encode("utf-8")
            block += len(raw).to_bytes(4, "little") + raw
        return block

    comment_block = vorbis_comment(
        [
            "TITLE=Flac Title",
            "ARTIST=Flac Voice",
            "ALBUMARTIST=Flac Circle",
            "DATE=2021",
            "VOICE_ACTOR=Flac Voice",
        ]
    )
    flac_path = tmp_path / "track.flac"
    flac_path.write_bytes(
        b"fLaC" + bytes([0x84, 0, 0, 0])[:1] + len(comment_block).to_bytes(3, "big") + comment_block
    )
    flac = parse_audio_file(flac_path)
    assert flac is not None
    assert flac.fields["title"] == "Flac Title"
    assert flac.fields["creator"] == "Flac Circle"
    assert flac.fields["release_date"] == "2021"
    assert flac.fields["voice_actors"] == "Flac Voice"

    def atom(atom_type: bytes, payload: bytes) -> bytes:
        return (8 + len(payload)).to_bytes(4, "big") + atom_type + payload

    def data_atom(value: str) -> bytes:
        return atom(b"data", b"\x00\x00\x00\x01\x00\x00\x00\x00" + value.encode("utf-8"))

    ilst = atom(
        b"ilst",
        atom(b"\xa9nam", data_atom("M4A Title"))
        + atom(b"aART", data_atom("M4A Circle"))
        + atom(b"\xa9ART", data_atom("M4A Voice"))
        + atom(b"\xa9day", data_atom("2020-01-02"))
        + atom(b"\xa9cmt", data_atom("M4A comment")),
    )
    m4a_path = tmp_path / "track.m4a"
    m4a_path.write_bytes(
        atom(b"ftyp", b"M4A \x00\x00\x00\x00")
        + atom(b"moov", atom(b"udta", atom(b"meta", b"\x00\x00\x00\x00" + ilst)))
    )
    m4a = parse_audio_file(m4a_path)
    assert m4a is not None
    assert m4a.fields["title"] == "M4A Title"
    assert m4a.fields["creator"] == "M4A Circle"
    assert m4a.fields["voice_actors"] == "M4A Voice"
    assert m4a.fields["release_date"] == "2020-01-02"
    assert m4a.fields["description"] == "M4A comment"

    def info_chunk(tag: bytes, text: str) -> bytes:
        payload = text.encode("utf-8") + b"\x00"
        return (
            tag
            + len(payload).to_bytes(4, "little")
            + payload
            + (b"\x00" if len(payload) % 2 else b"")
        )

    info = b"INFO" + info_chunk(b"INAM", "Wav Title") + info_chunk(b"IART", "Wav Artist")
    wav_path = tmp_path / "track.wav"
    wav_path.write_bytes(
        b"RIFF"
        + (4 + 8 + len(info)).to_bytes(4, "little")
        + b"WAVE"
        + b"LIST"
        + len(info).to_bytes(4, "little")
        + info
    )
    wav = parse_audio_file(wav_path)
    assert wav is not None
    assert wav.fields["title"] == "Wav Title"
    assert wav.fields["creator"] == "Wav Artist"


def test_parse_audio_tags_skips_id3v23_extended_header_and_wav_padding(tmp_path: Path) -> None:
    def syncsafe(value: int) -> bytes:
        return bytes(
            [
                (value >> 21) & 0x7F,
                (value >> 14) & 0x7F,
                (value >> 7) & 0x7F,
                value & 0x7F,
            ]
        )

    frame = b"TIT2" + len(b"\x03Ext Title").to_bytes(4, "big") + b"\x00\x00" + b"\x03Ext Title"
    # ID3v2.3 extended header: 4-byte big-endian size (excluding itself) + 6 bytes.
    extended = (6).to_bytes(4, "big") + b"\x00\x00" + b"\x00" * 4
    body = extended + frame
    mp3_path = tmp_path / "extended.mp3"
    mp3_path.write_bytes(b"ID3\x03\x00\x40" + syncsafe(len(body)) + body)
    mp3 = parse_audio_file(mp3_path)
    assert mp3 is not None
    assert mp3.fields["title"] == "Ext Title"

    # An odd-sized LIST chunk (payload without the subchunk pad) is followed by
    # a RIFF pad byte; parsing must skip it before reading the next LIST chunk.
    info_payload = b"INFOINAM" + (3).to_bytes(4, "little") + b"ABC"  # 15 bytes, odd
    second_subchunk = b"IART" + (7).to_bytes(4, "little") + b"Artist\x00"
    second_info = b"INFO" + second_subchunk
    following = b"LIST" + len(second_info).to_bytes(4, "little") + second_info
    wav_path = tmp_path / "odd-list.wav"
    wav_path.write_bytes(
        b"RIFF"
        + (4 + 8 + len(info_payload) + 1 + len(following)).to_bytes(4, "little")
        + b"WAVE"
        + b"LIST"
        + len(info_payload).to_bytes(4, "little")
        + info_payload
        + b"\x00"
        + following
    )
    wav = parse_audio_file(wav_path)
    assert wav is not None
    assert wav.fields["title"] == "ABC"
    assert wav.fields["creator"] == "Artist"


def test_parse_lrc_headers() -> None:
    data = b"[ti:Voice Title]\n[ar:Circle A]\n[au:Voice B]\n[00:01.20]lyrics\n"
    candidate = parse_lrc(data, "track.lrc")
    assert candidate is not None
    assert candidate.fields == {
        "title": "Voice Title",
        "creator": "Circle A",
        "artists": "Voice B",
    }
    assert parse_lrc(b"[00:01.00]no tags\n", "track.lrc") is None


def test_discover_local_cover_priority_and_fallbacks(tmp_path: Path) -> None:
    folder = tmp_path / "album"
    folder.mkdir()
    _write_png(folder / "poster.jpg")
    _write_png(folder / "folder.png")
    _write_png(folder / "cover.webp")
    assert discover_local_cover(folder, is_folder=True) == "cover.webp"
    (folder / "cover.webp").unlink()
    assert discover_local_cover(folder, is_folder=True) == "folder.png"
    (folder / "folder.png").unlink()
    assert discover_local_cover(folder, is_folder=True) == "poster.jpg"

    images = tmp_path / "images"
    images.mkdir()
    _write_png(images / "10.png")
    _write_png(images / "2.png")
    assert discover_local_cover(images, is_folder=True, category="images") == "2.png"

    single = tmp_path / "single" / "scene.png"
    _write_png(single)
    assert discover_local_cover(single, is_folder=False, category="images") == "scene.png"

    video = tmp_path / "side" / "Clip.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video")
    _write_png(video.parent / "Clip-poster.png")
    assert discover_local_cover(video, is_folder=False, category="videos") == "Clip-poster.png"


# ------------------------------------------------------------------- derivation rules


def test_derivation_rule_service_crud_validation_and_preview(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    rules = context.derivation_rules
    seeded = rules.list_rules()
    assert len(seeded) == 4
    assert all(rule.builtin_key for rule in seeded)
    assert all(rule.enabled for rule in seeded)

    preview = next(
        rule.preview(item_name="[Orbit] Night Signal", item_stem="[Orbit] Night Signal")
        for rule in seeded
        if rule.builtin_key == "bracket_creator_title"
    )
    assert preview is not None
    assert preview.fields["creator"] == "Orbit"
    assert preview.fields["title"] == "Night Signal"

    date_rule = next(rule for rule in seeded if rule.builtin_key == "date_prefix")
    date_preview = date_rule.preview(
        item_name="2024.1.2 Quiet Book", item_stem="2024.1.2 Quiet Book"
    )
    assert date_preview is not None
    assert date_preview.fields["release_date"] == "2024-01-02"
    assert date_preview.fields["title"] == "Quiet Book"

    created = rules.create_rule(
        name="Custom rule",
        target="stem",
        pattern=r"^(.+?)_(\d{4})$",
        fields={"title": "{1}", "release_date": "{2}"},
        priority=5,
    )
    assert created.builtin_key is None
    assert rules.get_rule(created.id or -1) is not None
    updated = rules.update_rule(
        created.id or -1,
        name="Custom rule v2",
        target="name",
        pattern=r"^(.+?)_(\d{4})\.[a-z]+$",
        fields={"title": "{1}", "release_date": "{2}"},
        priority=6,
        enabled=False,
    )
    assert updated.name == "Custom rule v2"
    assert updated.enabled is False

    with pytest.raises(MetadataValidationError):
        rules.create_rule(name="Bad", pattern="(", fields={"title": "{1}"})
    with pytest.raises(MetadataValidationError):
        rules.create_rule(name="Bad group", pattern=r"^(a)$", fields={"title": "{2}"})
    with pytest.raises(MetadataValidationError):
        rules.create_rule(name="Bad field", pattern=r"^(a)$", fields={"not_a_field": "{1}"})
    with pytest.raises(MetadataValidationError):
        rules.create_rule(name="Bad target", target="path", pattern="a", fields={"title": "{0}"})

    assert rules.delete_rule(created.id or -1) is True
    rules.delete_rule(seeded[0].id or -1)
    assert len(rules.list_rules()) == 3
    rules.restore_builtin_rules()
    assert len(rules.list_rules()) == 4


# --------------------------------------------------------- probe, merge, and covers


def test_local_metadata_probe_and_apply_precedence(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "音声" / "[Orbit] Night Signal [RJ123456]"
    folder.mkdir(parents=True)
    (folder / "track.mp3").write_bytes(b"not really audio")
    (folder / "note.lrc").write_text(
        "[ti:夜之信号]\n[ar:Orbit Works]\n[au:Voice A]\n", encoding="utf-8"
    )
    (folder / "work.nfo").write_text(
        "<movie><title>Night Signal</title><studio>Orbit Works</studio>"
        "<plot>Quiet town.</plot></movie>",
        encoding="utf-8",
    )
    _write_png(folder / "cover.png")
    context.library.scan(categories=["voice"])
    item = next(item for item in context.library.list_items("voice") if item.name == folder.name)
    assert item.cover_path == str(folder / "cover.png")
    assert (folder / "cover.png").is_file()

    probe = context.local_metadata.probe(item)
    assert probe.enabled is True
    assert probe.availability == "ok"
    assert probe.cover_relative == "cover.png"
    source_ids = [candidate.source_id for candidate in probe.candidates]
    assert "nfo" in source_ids
    assert "lrc" in source_ids
    assert "regex" in source_ids
    assert probe.candidates[0].source_id == "nfo"
    nfo = next(candidate for candidate in probe.candidates if candidate.source_id == "nfo")
    assert nfo.fields["title"] == "Night Signal"
    assert nfo.fields["creator"] == "Orbit Works"

    metadata = context.metadata
    provider = MetadataCandidate(
        provider_id="dlsite",
        provider_item_id="RJ123456",
        confidence=100,
        reason="rj_in_title",
        title="来源标题",
        creator="来源社团",
        release_date="2024-01-01",
        description="来源简介",
        source_url="https://example.test/RJ123456",
    )
    metadata.apply_candidate(item.id, provider)
    metadata.set_manual_fields(item.id, {"creator": "手填社团"})

    result = context.local_metadata.apply_candidate(item.id, nfo)
    assert result.applied_fields == ("title", "creator", "description")
    assert result.preserved_manual_fields == ("creator",)
    effective = metadata.effective(item.id)
    assert effective.fields["title"] == "Night Signal"
    assert effective.fields["creator"] == "手填社团"
    assert effective.fields["description"] == "Quiet town."
    assert effective.origins["title"] == "local"
    assert effective.origins["creator"] == "manual"
    assert effective.origins["description"] == "local"
    assert effective.source_details["title"] == "nfo: work.nfo"
    assert effective.fields["release_date"] == "2024-01-01"
    assert effective.origins["release_date"] == "provider"

    refreshed = next(item for item in context.library.list_items("voice") if item.id == item.id)
    assert refreshed.display_title == "Night Signal"
    assert [found.id for found in context.library.list_items("voice", query="Night Signal")] == [
        item.id
    ]
    assert [found.id for found in context.library.list_items("voice", query="Quiet town")] == [
        item.id
    ]

    # Default fill-only behaviour keeps an existing local value; explicit
    # overwrite replaces the local row while manual still wins.
    conflict = context.local_metadata.apply_candidate(
        item.id,
        type(nfo)(source_id="nfo", source_ref="other.nfo", fields={"title": "Other Title"}),
    )
    assert conflict.applied_fields == ()
    assert conflict.skipped_fields == ("title",)
    overwrite = context.local_metadata.apply_candidate(
        item.id,
        type(nfo)(source_id="nfo", source_ref="other.nfo", fields={"title": "Other Title"}),
        overwrite=True,
    )
    assert overwrite.applied_fields == ("title",)
    assert metadata.effective(item.id).fields["title"] == "Other Title"

    context.metadata.clear_local_fields(item.id)
    effective = metadata.effective(item.id)
    assert effective.fields["title"] == "来源标题"
    assert effective.fields["release_date"] == "2024-01-01"
    assert effective.origins.get("title") == "provider"
    assert context.library.list_items("voice", query="Quiet town") == []


def test_local_metadata_setting_disables_reading(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "音声" / "Work"
    folder.mkdir(parents=True)
    (folder / "work.nfo").write_text("<movie><title>X</title></movie>", encoding="utf-8")
    context.library.scan(categories=["voice"])
    item = next(item for item in context.library.list_items("voice") if item.name == "Work")
    updated = replace(context.settings, local_metadata_enabled=False)
    context.settings_store.save(updated)
    context.settings = updated
    probe = context.local_metadata.probe(item)
    assert probe.enabled is False
    assert probe.candidates == ()
    assert probe.cover_path is None


def test_cover_priority_manual_provider_local_and_clear(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "音声" / "Cover Work"
    folder.mkdir(parents=True)
    _write_png(folder / "poster.png", (10, 100, 10))
    context.library.scan(categories=["voice"])
    item = next(item for item in context.library.list_items("voice") if item.name == "Cover Work")
    assert item.cover_path == str(folder / "poster.png")
    assert context.metadata_covers.describe(item).source == "local"

    provider_cover = context.paths.covers_dir / "fake_F-1.jpg"
    provider_cover.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), (20, 20, 200)).save(provider_cover, format="JPEG")
    candidate = MetadataCandidate(
        provider_id="fake",
        provider_item_id="F-1",
        confidence=90,
        reason="test",
        title="Cover Work",
    )
    context.metadata.apply_candidate(item.id, candidate)
    item = context.library.get_items_by_ids([item.id])[item.id]
    assert item.cover_path == str(provider_cover)
    assert context.metadata_covers.describe(item).source == "provider"

    manual_source = tmp_path / "chosen.png"
    _write_png(manual_source, (200, 120, 10))
    stored = context.metadata_covers.set_manual_cover(item.id, manual_source)
    assert stored.is_file()
    assert context.metadata_covers.manual_cover_path(item.id) == stored
    item = context.library.get_items_by_ids([item.id])[item.id]
    assert item.cover_path == str(stored)
    assert context.metadata_covers.describe(item).source == "manual"
    assert manual_source.is_file()  # the chosen source is never moved

    with pytest.raises(CoverError):
        context.metadata_covers.set_manual_cover(item.id, tmp_path / "missing.png")
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(CoverError):
        context.metadata_covers.set_manual_cover(item.id, bad)

    assert context.metadata_covers.clear_manual_cover(item.id) is True
    assert not stored.exists()
    item = context.library.get_items_by_ids([item.id])[item.id]
    assert item.cover_path == str(provider_cover)
    assert context.metadata_covers.clear_manual_cover(item.id) is False


def test_scan_records_local_cover_without_copying(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    folder = context.paths.home / "图片" / "Album"
    folder.mkdir(parents=True)
    _write_png(folder / "10.png")
    _write_png(folder / "2.png")
    context.library.scan(categories=["images"])
    item = next(item for item in context.library.list_items("images") if item.name == "Album")
    assert item.cover_path == str(folder / "2.png")
    assert context.local_metadata.local_cover_relative(item.id) == "2.png"
    assert sorted(path.name for path in folder.iterdir()) == ["10.png", "2.png"]

    single = context.paths.home / "图片" / "Solo.png"
    _write_png(single)
    context.library.scan(categories=["images"])
    solo = next(item for item in context.library.list_items("images") if item.name == "Solo.png")
    assert solo.cover_path == str(single)


def test_metadata_health_uses_category_specific_requirements(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    voice = context.paths.home / "音声" / "Voice Work"
    voice.mkdir(parents=True)
    (voice / "track.mp3").write_bytes(b"x")
    game = context.paths.home / "游戏" / "Game Work"
    game.mkdir(parents=True)
    (game / "Game.exe").write_bytes(b"x")
    video = context.paths.home / "视频" / "Clip"
    video.mkdir(parents=True)
    (video / "clip.mp4").write_bytes(b"x")
    context.library.scan(categories=["voice", "games", "videos"])

    assert "artists" in required_issues_for("voice")
    assert "voice_actors" in required_issues_for("voice")
    assert "link" not in required_issues_for("videos")
    assert "voice_actors" in required_issues_for("anime")
    assert "voice_actors" not in required_issues_for("games")

    records = {
        record.item.name: record
        for record in collect_metadata_health(context.library, context.metadata, context.tags)
    }
    assert "artists" in records["Voice Work"].missing
    assert "voice_actors" in records["Voice Work"].missing
    assert records["Game Work"].missing == (
        "cover",
        "creator",
        "description",
        "tags",
        "link",
        "release_date",
    )
    assert "link" not in records["Clip"].missing
    assert records["Clip"].missing == ("cover", "creator", "description", "tags", "release_date")


def test_settings_schema_nine_and_local_metadata_toggle(tmp_path: Path) -> None:
    context = bootstrap(tmp_path / "home", console_log=False)
    assert context.settings.local_metadata_enabled is True
    context.settings_store.save(context.settings)
    raw = json.loads(context.paths.settings_path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 13
    assert raw["local_metadata_enabled"] is True
    disabled = replace(context.settings, local_metadata_enabled=False)
    context.settings_store.save(disabled)
    assert context.settings_store.load().local_metadata_enabled is False


# --------------------------------------------------------- v1.17.0 localized presets
def test_derivation_presets_store_canonical_names_and_localize_on_read(
    tmp_path: Path,
) -> None:
    from media_library.database import Database
    from media_library.metadata.derivation import MetadataRuleService, preset_display_name
    from media_library.paths import AppPaths

    paths = AppPaths.for_home(tmp_path / "raw-home")
    paths.ensure_runtime_dirs()
    database = Database(paths.database_path)
    database.initialize()
    service = MetadataRuleService(database)
    service.ensure_seeded("ja")
    rules = {rule.builtin_key: rule for rule in service.list_rules()}
    bracket = rules["bracket_creator_title"]
    assert bracket.name == "方括号社团 + 标题"
    assert service.localized_name(bracket, "zh_CN") == "方括号社团 + 标题"
    assert service.localized_name(bracket, "en") == "Bracket creator + title"
    assert service.localized_name(bracket, "ja") == "角かっこサークル + タイトル"
    assert service.localized_name(bracket, "fr") == "方括号社团 + 标题"
    assert preset_display_name("date_prefix", "ja") == "日付プレフィックス"
    assert preset_display_name("date_prefix", "unknown") == "日期前缀"
    assert preset_display_name("missing_key", "en") == "missing_key"

    # Legacy rows written with an English preset name still count as unrenamed.
    service.update_rule(
        int(bracket.id or 0),
        name="Bracket creator + title",
        target=bracket.target,
        pattern=bracket.pattern,
        fields=bracket.fields,
        priority=bracket.priority,
        enabled=bracket.enabled,
    )
    legacy = service.get_rule(int(bracket.id or 0))
    assert legacy is not None
    assert service.localized_name(legacy, "ja") == "角かっこサークル + タイトル"
    assert service.localized_name(legacy, "zh_CN") == "方括号社团 + 标题"

    # Saving a custom name detaches the rule from preset display names.
    service.update_rule(
        int(bracket.id or 0),
        name="我的自定义名称",
        target=bracket.target,
        pattern=bracket.pattern,
        fields=bracket.fields,
        priority=bracket.priority,
        enabled=bracket.enabled,
    )
    renamed = service.get_rule(int(bracket.id or 0))
    assert renamed is not None
    for language in ("zh_CN", "en", "ja"):
        assert service.localized_name(renamed, language) == "我的自定义名称"

    custom = service.create_rule(name="Custom only", pattern=r"^(a)$", fields={"title": "{1}"})
    assert service.localized_name(custom, "ja") == "Custom only"

    service.restore_builtin_rules("en")
    restored = next(
        rule for rule in service.list_rules() if rule.builtin_key == "bracket_creator_title"
    )
    assert restored.name == "方括号社团 + 标题"
    assert service.localized_name(restored, "en") == "Bracket creator + title"
