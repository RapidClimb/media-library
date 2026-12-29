"""Parse ``.lrc`` lyric sidecar files that sit next to audio tracks.

The parser is intentionally forgiving: metadata tags, blank lines, malformed
lines and timestamps without text are skipped, while valid lines with several
timestamps are expanded into one entry per timestamp and sorted by time.
"""

from __future__ import annotations

import logging
import re
from bisect import bisect_right
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger(__name__)

# ``[mm:ss.xx]``, ``[mm:ss.xxx]`` and ``[mm:ss]``; a colon may also separate
# the fractional part, as some writers emit ``[mm:ss:xx]``.
_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
# ``[offset:+500]`` is a whole-file timing correction in milliseconds. Per the
# LRC convention a positive offset shows lyrics earlier, so parsing subtracts
# it from every timestamp.
_OFFSET_TAG = re.compile(r"\[\s*offset\s*:\s*([+-]?\d+)\s*\]", re.IGNORECASE)
_OFFSET_LIMIT_MS = 3_600_000
# Tried in order; UTF-8 (with or without BOM) first, then GB18030.
_TEXT_ENCODINGS = ("utf-8-sig", "gb18030")

LrcLine = tuple[float, str]


def decode_lrc_bytes(data: bytes) -> str | None:
    """Decode lyric bytes with the supported encodings, or return None."""
    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def parse_lrc_offset(text: str) -> int:
    """Return the ``[offset:]`` adjustment in milliseconds (last tag wins).

    Positive values make lyrics appear earlier, matching the LRC convention
    "+ shifts time up". Missing or malformed tags yield ``0``.
    """
    if not text:
        return 0
    offset = 0
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("\ufeff")
        match = _OFFSET_TAG.fullmatch(line)
        if match is not None:
            try:
                offset = int(match.group(1))
            except ValueError:
                continue
    return max(-_OFFSET_LIMIT_MS, min(_OFFSET_LIMIT_MS, offset))


def parse_lrc(text: str) -> list[LrcLine]:
    """Return ``(seconds, text)`` lines ordered by timestamp (stable for ties).

    A leading ``[offset:+/-ms]`` tag shifts every timestamp: positive values
    subtract from the timestamp so the lyric appears earlier, negative values
    add to it. Shifted timestamps never fall below zero.
    """
    if not text:
        return []
    offset_seconds = parse_lrc_offset(text) / 1000.0
    entries: list[tuple[float, str, int]] = []
    order = 0
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("\ufeff")
        if not line:
            continue
        position = 0
        timestamps: list[float] = []
        while True:
            match = _TIMESTAMP.match(line, position)
            if match is None:
                break
            position = match.end()
            minutes, seconds, fraction = match.groups()
            whole_seconds = int(seconds)
            if whole_seconds >= 60:
                continue
            value = int(minutes) * 60 + whole_seconds
            if fraction:
                value += int(fraction) / (10 ** len(fraction))
            timestamp = round(max(0.0, float(value) - offset_seconds), 3)
            if timestamp not in timestamps:
                # A duplicated tag such as [00:01.00][00:01.00] is one cue.
                timestamps.append(timestamp)
        if not timestamps:
            # Plain text, [ti:...]/[ar:...]/[offset:...] metadata and other
            # malformed lines carry no leading timestamp and are ignored.
            continue
        lyrics = line[position:].strip()
        if not lyrics:
            continue
        for timestamp in timestamps:
            entries.append((timestamp, lyrics, order))
            order += 1
    entries.sort(key=lambda entry: (entry[0], entry[2]))
    return [(seconds, text) for seconds, text, _ in entries]


def parse_lrc_bytes(data: bytes) -> list[LrcLine]:
    """Decode and parse lyric bytes; undecodable input yields no lines."""
    if not data:
        return []
    text = decode_lrc_bytes(data)
    if text is None:
        logger.warning("Skipping lyric file that is not UTF-8 or GB18030 text")
        return []
    return parse_lrc(text)


def find_lrc_file(media_path: str | Path) -> Path | None:
    """Find the ``.lrc`` sidecar with the same stem in the media's directory.

    Windows already matches names case-insensitively; the directory scan also
    covers case-sensitive filesystems and sidecars with a differently-cased
    suffix. The exact ``<stem>.lrc`` name wins when several candidates exist.
    """
    path = Path(media_path)
    try:
        direct = path.with_suffix(".lrc")
    except ValueError:
        direct = None
    if direct is not None:
        try:
            if direct.is_file():
                return direct
        except OSError:
            pass
    stem = path.stem.casefold()
    try:
        entries = sorted(path.parent.iterdir(), key=lambda entry: entry.name.casefold())
    except OSError:
        return None
    for entry in entries:
        try:
            if (
                entry.is_file()
                and entry.suffix.casefold() == ".lrc"
                and entry.stem.casefold() == stem
            ):
                return entry
        except OSError:
            continue
    return None


def read_lrc(path: str | Path) -> list[LrcLine]:
    """Read and parse one lyric file in the W1 worker; failures yield []."""
    from ..media_parse import read_lrc_isolated
    from ..media_worker_client import MediaWorkerError

    try:
        return read_lrc_isolated(path)
    except OSError, ValueError, MediaWorkerError:
        logger.warning("Could not read lyric file %s", path, exc_info=True)
        return []


def load_lrc_for(media_path: str | Path) -> list[LrcLine]:
    """Find the sidecar for ``media_path`` and return its parsed lines."""
    sidecar = find_lrc_file(media_path)
    if sidecar is None:
        return []
    return read_lrc(sidecar)


class LyricsTimeline:
    """Parsed lyric lines with fast lookup of the line active at a position."""

    def __init__(self, lines: Sequence[LrcLine] = ()) -> None:
        self._lines: tuple[LrcLine, ...] = tuple((float(start), str(text)) for start, text in lines)
        self._times: tuple[float, ...] = tuple(start for start, _ in self._lines)

    def __len__(self) -> int:
        return len(self._lines)

    @property
    def lines(self) -> tuple[LrcLine, ...]:
        return self._lines

    def active_index(self, position: float | None) -> int:
        """Index of the last line whose timestamp is at or before ``position``."""
        if position is None or not self._lines:
            return -1
        try:
            seconds = float(position)
        except TypeError, ValueError:
            return -1
        if seconds < self._times[0]:
            return -1
        return bisect_right(self._times, seconds) - 1
