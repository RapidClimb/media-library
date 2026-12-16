"""Generate synthetic media used only for the stage-2 playback validation.

The generated files stay under the ignored ``.local/validation-media`` folder.
No personal media is read or written by this module.
"""

from __future__ import annotations

import argparse
import subprocess
from dataclasses import dataclass
from pathlib import Path

VIDEO_FILENAME = "stage2_video.mp4"
AUDIO_MP3_FILENAME = "stage2_voice.mp3"
AUDIO_FLAC_FILENAME = "stage2_voice.flac"
SRT_FILENAME = "stage2_zh_en.srt"
ASS_FILENAME = "stage2_styled.ass"

VIDEO_DURATION_SECONDS = 8.0
AUDIO_DURATION_SECONDS = 6.0

SRT_CUE_ONE = "SRT 外挂字幕：播放、暂停、跳转都正常"
SRT_CUE_TWO = "Second SRT cue · 第二句中文字幕"
ASS_CUE_ONE = "ASS 字幕：黄色描边样式"
ASS_CUE_TWO = "ASS 第二段：外挂字幕已加载"

SRT_DOCUMENT = f"""1
00:00:00,200 --> 00:00:03,600
{SRT_CUE_ONE}

2
00:00:04,000 --> 00:00:07,600
{SRT_CUE_TWO}
"""

ASS_DOCUMENT = (
    "[Script Info]\n"
    "Title: Stage 2 synthetic subtitle sample\n"
    "ScriptType: v4.00+\n"
    "PlayResX: 960\n"
    "PlayResY: 540\n"
    "ScaledBorderAndShadow: yes\n"
    "WrapStyle: 0\n"
    "\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
    "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    "Style: StageTwo,Microsoft YaHei,38,&H0000E8FF,&H000000FF,&H00101010,&H80000000,"
    "1,0,0,0,100,100,0,0,1,3,1,2,60,60,38,1\n"
    "\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    r"Dialogue: 0,0:00:00.20,0:00:03.60,StageTwo,,0,0,0,,{\fad(150,150)}"
    + ASS_CUE_ONE
    + r"\NASS subtitle · styled by libass"
    + "\n"
    + r"Dialogue: 0,0:00:04.00,0:00:07.60,StageTwo,,0,0,0,,{\fad(150,150)}"
    + ASS_CUE_TWO
    + r"\NAssertion two · external subtitle is active"
    + "\n"
)


@dataclass(frozen=True, slots=True)
class ValidationMedia:
    """Paths to the locally generated validation clips and subtitles."""

    directory: Path
    video: Path
    audio_mp3: Path
    audio_flac: Path
    srt: Path
    ass: Path


def default_media_dir() -> Path:
    """Return the ignored development-folder location for synthetic media."""
    return Path(__file__).resolve().parents[3] / ".local" / "validation-media"


def _ffmpeg_executable(ffmpeg_exe: str | Path | None) -> str:
    if ffmpeg_exe is not None:
        return str(ffmpeg_exe)
    try:
        import imageio_ffmpeg
    except ImportError as exc:  # pragma: no cover - depends on dev extras
        raise RuntimeError(
            "imageio-ffmpeg is required to generate synthetic validation media. "
            "Install the dev extras: python -m pip install -e '.[dev]'"
        ) from exc
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run_ffmpeg(ffmpeg: str, arguments: list[str], *, timeout: int = 120) -> None:
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *arguments]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        details = (result.stderr or result.stdout or "").strip()[-1200:]
        raise RuntimeError(f"FFmpeg failed with exit code {result.returncode}: {details}")


def generate_validation_media(
    output_dir: Path | str | None = None,
    *,
    ffmpeg_exe: str | Path | None = None,
    overwrite: bool = False,
) -> ValidationMedia:
    """Create the synthetic MP4, MP3, FLAC, SRT, and ASS validation files."""
    directory = Path(output_dir) if output_dir is not None else default_media_dir()
    directory = directory.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    media = ValidationMedia(
        directory=directory,
        video=directory / VIDEO_FILENAME,
        audio_mp3=directory / AUDIO_MP3_FILENAME,
        audio_flac=directory / AUDIO_FLAC_FILENAME,
        srt=directory / SRT_FILENAME,
        ass=directory / ASS_FILENAME,
    )

    media.srt.write_text(SRT_DOCUMENT, encoding="utf-8", newline="\n")
    media.ass.write_text(ASS_DOCUMENT, encoding="utf-8", newline="\n")

    binary_paths = (media.video, media.audio_mp3, media.audio_flac)
    if not overwrite and all(path.is_file() and path.stat().st_size > 0 for path in binary_paths):
        return media
    ffmpeg = _ffmpeg_executable(ffmpeg_exe)

    if overwrite or not media.video.is_file():
        _run_ffmpeg(
            ffmpeg,
            [
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size=960x540:rate=30:duration={VIDEO_DURATION_SECONDS}",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:sample_rate=48000:duration={VIDEO_DURATION_SECONDS}",
                "-filter:a",
                "volume=0.08",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                "-movflags",
                "+faststart",
                "-metadata",
                "title=Media Library stage 2 synthetic clip",
                str(media.video),
            ],
        )
    if overwrite or not media.audio_mp3.is_file():
        _run_ffmpeg(
            ffmpeg,
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=523.25:sample_rate=48000:duration={AUDIO_DURATION_SECONDS}",
                "-filter:a",
                "volume=0.08",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "128k",
                "-metadata",
                "title=Media Library stage 2 synthetic voice sample",
                str(media.audio_mp3),
            ],
        )
    if overwrite or not media.audio_flac.is_file():
        _run_ffmpeg(
            ffmpeg,
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=659.25:sample_rate=48000:duration={AUDIO_DURATION_SECONDS}",
                "-filter:a",
                "volume=0.08",
                "-c:a",
                "flac",
                "-metadata",
                "title=Media Library stage 2 synthetic lossless voice sample",
                str(media.audio_flac),
            ],
        )
    return media


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None, help="Directory for synthetic samples")
    parser.add_argument(
        "--overwrite", action="store_true", help="Regenerate files that already exist"
    )
    arguments = parser.parse_args()
    media = generate_validation_media(arguments.output, overwrite=arguments.overwrite)
    for name in ("video", "audio_mp3", "audio_flac", "srt", "ass"):
        print(f"{name}: {getattr(media, name)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
