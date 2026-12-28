from __future__ import annotations

import time
from pathlib import Path

from media_library.text_sources import extract_source

MAX_LINE = 8_192
MAX_CUE = 32_768


def _write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_bytes(text.encode(encoding))
    return path


def test_srt_unclosed_angle_noise_is_bounded(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "noise.srt",
        "1\n00:00:01,000 --> 00:00:02,000\n" + "<" * 100_000 + "\n",
    )
    started = time.perf_counter()
    extracted = extract_source(path, "subtitle")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert len(extracted) <= MAX_LINE


def test_ass_unclosed_override_noise_is_bounded(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "noise.ass",
        "[Events]\nFormat: Start, End, Text\nDialogue: 0,0,0,0," + "{" * 100_000 + "\n",
    )
    started = time.perf_counter()
    extracted = extract_source(path, "subtitle")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert len(extracted) <= MAX_LINE


def test_microdvd_unclosed_override_noise_is_bounded(tmp_path: Path) -> None:
    path = _write(tmp_path / "noise.sub", "{" * 100_000 + "\n")
    started = time.perf_counter()
    extracted = extract_source(path, "subtitle")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert len(extracted) <= MAX_LINE


def test_lrc_unclosed_angle_noise_is_bounded(tmp_path: Path) -> None:
    path = _write(tmp_path / "noise.lrc", "[00:01.00]" + "<" * 100_000 + "\n")
    started = time.perf_counter()
    extracted = extract_source(path, "lrc")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert len(extracted) <= MAX_LINE


def test_single_cue_total_length_is_bounded(tmp_path: Path) -> None:
    body = "\n".join("A" * 4_000 for _ in range(20))
    path = _write(
        tmp_path / "longcue.srt",
        "1\n00:00:01,000 --> 00:00:02,000\n" + body + "\n",
    )
    extracted = extract_source(path, "subtitle")
    assert len(extracted) <= MAX_CUE


def test_normal_subtitle_formats_preserve_existing_behavior(tmp_path: Path) -> None:
    srt = _write(
        tmp_path / "normal.srt",
        "\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\n<i>你好</i> {字幕}\r\nnext line\r\n",
    )
    assert extract_source(srt, "subtitle") == "你好\nnext line"

    vtt = _write(
        tmp_path / "normal.vtt",
        "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nVoice <c>cue</c>\n",
    )
    assert extract_source(vtt, "subtitle") == "Voice cue"

    ass = _write(
        tmp_path / "normal.ass",
        "[Script Info]\nTitle: Ignored\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}第一行\\NSecond\\hLine\n",
    )
    assert extract_source(ass, "subtitle") == "第一行\nSecond Line"

    ssa = _write(
        tmp_path / "normal.ssa",
        "[Events]\nDialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Old style\n",
    )
    assert extract_source(ssa, "subtitle") == "Old style"

    microdvd = _write(tmp_path / "normal.sub", "{10}{20}Micro|DVD line\n")
    assert extract_source(microdvd, "subtitle") == "Micro DVD line"

    lrc = _write(
        tmp_path / "normal.lrc",
        "[ti:Song]\n[ar:Artist]\n[00:01.00][00:02.00]Chorus <b>word</b>\nplain tail\n",
    )
    assert extract_source(lrc, "lrc") == "ti: Song\nar: Artist\nChorus word\nplain tail"
