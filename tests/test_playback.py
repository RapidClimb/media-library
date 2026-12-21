from __future__ import annotations

import importlib.util
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from media_library.playback.engine import MpvEngine
from media_library.playback.runtime import (
    ENV_LIBMPV_DIR,
    PlaybackError,
    find_libmpv_dir,
)
from media_library.playback.sample_media import (
    ASS_CUE_TWO,
    ASS_DOCUMENT,
    SRT_CUE_TWO,
    generate_validation_media,
)


def wait_until(predicate: Callable[[], bool], timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return True
        except (AttributeError, KeyError, TypeError):
            pass
        time.sleep(0.03)
    return False


@pytest.fixture(scope="session")
def validation_media(tmp_path_factory: pytest.TempPathFactory):
    if importlib.util.find_spec("imageio_ffmpeg") is None:
        pytest.skip("imageio-ffmpeg is not installed")
    return generate_validation_media(tmp_path_factory.mktemp("validation-media"))


@pytest.fixture
def mpv_engine():
    if find_libmpv_dir() is None:
        pytest.skip("libmpv runtime is not installed in .local/libmpv")
    engine = MpvEngine(extra_options={"vo": "null", "ao": "null", "volume": 0})
    try:
        yield engine
    finally:
        engine.close()


def test_synthetic_samples_are_complete(validation_media) -> None:
    for path in (
        validation_media.video,
        validation_media.audio_mp3,
        validation_media.audio_flac,
        validation_media.srt,
        validation_media.ass,
    ):
        assert path.is_file()
        assert path.stat().st_size > 0
    srt = validation_media.srt.read_text(encoding="utf-8")
    assert "-->" in srt
    assert SRT_CUE_TWO in srt
    assert validation_media.ass.read_text(encoding="utf-8") == ASS_DOCUMENT

    # Calling again without overwrite keeps binary fixtures untouched.
    before = validation_media.video.stat().st_mtime_ns
    generate_validation_media(validation_media.directory)
    assert validation_media.video.stat().st_mtime_ns == before


def test_runtime_directory_can_be_overridden(monkeypatch, tmp_path: Path) -> None:
    directory = tmp_path / "custom-libmpv"
    directory.mkdir()
    (directory / "libmpv-2.dll").write_bytes(b"placeholder for path discovery test")
    monkeypatch.setenv(ENV_LIBMPV_DIR, str(directory))

    assert find_libmpv_dir() == directory.resolve()


def test_missing_media_raises_before_touching_playback(mpv_engine, validation_media) -> None:
    with pytest.raises(PlaybackError):
        mpv_engine.load(validation_media.video.with_name("missing-file.mp4"))
    assert mpv_engine.media_path is None


def test_volume_and_mute_controls(mpv_engine: MpvEngine) -> None:
    engine = mpv_engine
    assert engine.volume == 0
    assert engine.set_volume(150) == 100
    assert engine.volume == 100
    assert engine.set_volume(42) == 42
    assert engine.volume == 42
    engine.set_volume(-5)
    assert engine.volume == 0
    assert engine.muted is False
    assert engine.toggle_mute() is True
    assert engine.muted is True
    engine.set_muted(False)
    assert engine.muted is False


def test_video_play_pause_seek_end_and_external_srt(
    mpv_engine: MpvEngine, validation_media
) -> None:
    engine = mpv_engine
    engine.load(validation_media.video, [validation_media.srt])

    assert engine.media_path == validation_media.video.resolve()
    assert engine.subtitle_paths == (validation_media.srt.resolve(),)
    assert wait_until(lambda: (engine.time_pos or 0.0) > 0.25, timeout=4.0)
    assert engine.duration == pytest.approx(8.0, abs=0.15)

    video_tracks = engine.selected_tracks("video")
    assert len(video_tracks) == 1
    assert video_tracks[0]["codec"] == "h264"
    assert (video_tracks[0]["demux-w"], video_tracks[0]["demux-h"]) == (960, 540)
    audio_tracks = engine.selected_tracks("audio")
    assert len(audio_tracks) == 1
    assert audio_tracks[0]["codec"] == "aac"
    subtitle_tracks = engine.selected_tracks("sub")
    assert len(subtitle_tracks) == 1
    assert subtitle_tracks[0]["codec"] == "subrip"
    assert subtitle_tracks[0]["external"] is True

    engine.pause()
    assert engine.paused is True
    time.sleep(0.12)
    before = engine.time_pos
    time.sleep(0.4)
    after = engine.time_pos
    assert before is not None and after is not None
    assert after - before == pytest.approx(0.0, abs=0.12)

    engine.seek(4.6)
    assert wait_until(
        lambda: engine.time_pos is not None and abs(engine.time_pos - 4.6) <= 0.3, timeout=2.0
    )
    assert wait_until(lambda: SRT_CUE_TWO in (engine.subtitle_text or ""), timeout=2.0)
    assert engine.paused is True

    engine.play()
    assert wait_until(lambda: not engine.paused and (engine.time_pos or 0.0) > 4.9, timeout=2.0)

    engine.seek(7.7)
    assert wait_until(lambda: engine.ended, timeout=4.0)
    assert wait_until(lambda: engine.core_idle, timeout=1.0)


def test_external_ass_subtitles_are_selected_and_decode(
    mpv_engine: MpvEngine, validation_media
) -> None:
    engine = mpv_engine
    engine.load(validation_media.video, [validation_media.ass])
    assert wait_until(lambda: engine.time_pos is not None, timeout=2.0)

    subtitle_tracks = engine.selected_tracks("sub")
    assert len(subtitle_tracks) == 1
    assert subtitle_tracks[0]["codec"] == "ass"
    assert subtitle_tracks[0]["external"] is True
    assert Path(subtitle_tracks[0]["external-filename"]).name == validation_media.ass.name

    engine.pause()
    engine.seek(4.7)
    assert wait_until(lambda: ASS_CUE_TWO in (engine.subtitle_text or ""), timeout=2.0)
    assert "external subtitle is active" in (engine.subtitle_text or "")


def test_mp3_and_flac_audio_samples_play_and_seek(mpv_engine: MpvEngine, validation_media) -> None:
    engine = mpv_engine
    for media_path, expected_codec in (
        (validation_media.audio_mp3, "mp3"),
        (validation_media.audio_flac, "flac"),
    ):
        engine.load(media_path)
        assert wait_until(lambda: engine.duration is not None, timeout=2.0)
        assert engine.duration == pytest.approx(6.0, abs=0.15)
        assert wait_until(lambda: (engine.time_pos or 0.0) > 0.12, timeout=2.0)
        tracks = engine.tracks
        assert [track["type"] for track in tracks] == ["audio"]
        assert tracks[0]["selected"] is True
        assert tracks[0]["codec"] == expected_codec
        assert engine.subtitle_paths == ()
        assert engine.selected_tracks("video") == []

        engine.pause()
        engine.seek(3.0)
        assert wait_until(
            lambda: engine.time_pos is not None and abs(engine.time_pos - 3.0) <= 0.3,
            timeout=2.0,
        )
        engine.play()
        assert wait_until(lambda: (engine.time_pos or 0.0) > 3.2, timeout=2.0)
        # Leaving the previous clip paused must not pause the next explicit load.
        engine.pause()
        assert engine.paused is True


def test_reloading_without_subtitles_clears_external_tracks(
    mpv_engine: MpvEngine, validation_media
) -> None:
    engine = mpv_engine
    engine.load(validation_media.video, [validation_media.srt])
    assert engine.selected_tracks("sub")
    engine.pause()
    assert engine.paused is True
    engine.load(validation_media.video)

    assert not any(track.get("type") == "sub" for track in engine.tracks)
    assert engine.subtitle_paths == ()
    assert not engine.subtitle_text
    assert engine.paused is False
    assert wait_until(lambda: (engine.time_pos or 0.0) > 0.1, timeout=2.0)


def test_subtitle_adjustments_and_replaygain(mpv_engine: MpvEngine) -> None:
    engine = mpv_engine
    assert engine.set_sub_delay(2.5) == 2.5
    assert engine.sub_delay == pytest.approx(2.5, abs=0.01)
    assert engine.set_sub_delay(-90.0) == -60.0
    assert engine.sub_delay == pytest.approx(-60.0, abs=0.01)
    assert engine.set_sub_delay(90.0) == 60.0
    assert engine.set_sub_delay(0.0) == 0.0
    with pytest.raises(ValueError, match="finite"):
        engine.set_sub_delay(float("nan"))
    with pytest.raises(ValueError, match="finite"):
        engine.set_sub_delay(float("inf"))

    assert engine.set_subtitle_font_size(52.0) == 52.0
    assert engine.subtitle_font_size == pytest.approx(52.0, abs=0.01)
    assert engine.set_subtitle_font_size(500.0) == 120.0
    assert engine.set_subtitle_font_size(1.0) == 16.0
    assert engine.set_subtitle_font_size(44.0) == 44.0
    with pytest.raises(ValueError, match="finite"):
        engine.set_subtitle_font_size(float("nan"))

    assert engine.set_subtitle_outline(3.5) == 3.5
    assert engine.subtitle_outline == pytest.approx(3.5, abs=0.01)
    assert engine.set_subtitle_outline(99.0) == 12.0
    assert engine.set_subtitle_outline(0.0) == 0.0
    assert engine.set_subtitle_outline(2.0) == 2.0
    with pytest.raises(ValueError, match="finite"):
        engine.set_subtitle_outline(float("inf"))

    assert engine.replaygain in ("off", "track", "album")
    for mode in ("track", "album", "off"):
        assert engine.set_replaygain(mode) == mode
        assert engine.replaygain == mode
    with pytest.raises(ValueError, match="Unsupported ReplayGain mode"):
        engine.set_replaygain("clip")


def test_save_screenshot_writes_unique_png_files(
    mpv_engine: MpvEngine, validation_media, tmp_path: Path
) -> None:
    engine = mpv_engine
    with pytest.raises(PlaybackError):
        engine.save_screenshot(tmp_path / "before-load")

    engine.load(validation_media.video)
    assert wait_until(lambda: (engine.time_pos or 0.0) > 0.3, timeout=4.0)
    engine.pause()

    target_dir = tmp_path / "screenshots"
    first = engine.save_screenshot(target_dir)
    assert first.parent == target_dir
    assert first.suffix == ".png"
    assert first.name.startswith(validation_media.video.stem + "_")
    assert first.is_file() and first.stat().st_size > 1000
    assert first.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    second = engine.save_screenshot(target_dir)
    assert second != first
    assert second.is_file() and second.stat().st_size > 1000
    assert len(list(target_dir.glob("*.png"))) == 2


def test_mkv_chapters_are_listed_and_selectable(
    mpv_engine: MpvEngine, validation_media, tmp_path: Path
) -> None:
    if importlib.util.find_spec("imageio_ffmpeg") is None:
        pytest.skip("imageio-ffmpeg is not installed")
    import subprocess

    import imageio_ffmpeg

    metadata = tmp_path / "chapters.txt"
    metadata.write_text(
        ";FFMETADATA1\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=3000\ntitle=Opening\n\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=3000\nEND=6000\ntitle=Middle Act\n\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=6000\nEND=8000\ntitle=Ending\n",
        encoding="utf-8",
    )
    chaptered = tmp_path / "chaptered.mkv"
    result = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(validation_media.video),
            "-i",
            str(metadata),
            "-map_metadata",
            "1",
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-c",
            "copy",
            "-f",
            "matroska",
            str(chaptered),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or not chaptered.is_file():
        pytest.skip(f"ffmpeg could not build chaptered mkv: {result.stderr[-200:]}")

    engine = mpv_engine
    engine.load(chaptered)
    assert wait_until(lambda: len(engine.chapters) == 3, timeout=3.0)
    chapters = engine.chapters
    assert [chapter.index for chapter in chapters] == [0, 1, 2]
    assert [chapter.title for chapter in chapters] == ["Opening", "Middle Act", "Ending"]
    assert [round(chapter.time) for chapter in chapters] == [0, 3, 6]

    engine.pause()
    engine.set_chapter(2)
    assert wait_until(lambda: engine.time_pos is not None and engine.time_pos >= 5.8, timeout=2.0)
    assert wait_until(lambda: engine.chapter_index == 2, timeout=1.0)
    engine.set_chapter(0)
    assert wait_until(lambda: engine.chapter_index == 0, timeout=1.0)
    with pytest.raises(ValueError, match="out of range"):
        engine.set_chapter(3)
    with pytest.raises(ValueError, match="out of range"):
        engine.set_chapter(-1)
