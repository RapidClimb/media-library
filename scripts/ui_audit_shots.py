"""Capture the UI audit screenshot set (Stage 0) into an isolated home.

Usage (from the project root):
    .\\.venv\\Scripts\\python.exe scripts\\ui_audit_shots.py --output .local\\ui_audit\\shots

The script seeds a synthetic library under ``--home`` (default: ``<output>/home``;
if that path already exists, a fresh ``home-<run>`` sibling is used, and an
existing explicit ``--home`` is rejected instead of deleted), runs the scan /
text index, then grabs each surface with ``QWidget.grab()``.
It never touches real media, the real installation or the user's data folder.
Set ``QT_QPA_PLATFORM=windows`` (optionally with ``QT_SCALE_FACTOR=1.5``) to
capture the same surfaces on the real Windows platform.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
import uuid
import zipfile
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from PIL import Image, ImageDraw  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from ui_layout_audit import audit_layout  # noqa: E402

from media_library.app import bootstrap  # noqa: E402
from media_library.media_files import MediaFile, discover_media_files  # noqa: E402
from media_library.metadata import MetadataCandidate  # noqa: E402
from media_library.metadata.covers import cover_filename  # noqa: E402
from media_library.reader import ReadingPositions, text_locator  # noqa: E402
from media_library.ui.main_window import MainWindow  # noqa: E402
from media_library.ui.theme import apply_app_style  # noqa: E402

PALETTE = [
    ((24, 34, 42), (255, 250, 0)),
    ((20, 61, 72), (255, 138, 122)),
    ((58, 40, 62), (255, 250, 0)),
    ((30, 52, 40), (163, 230, 53)),
    ((70, 44, 28), (255, 200, 87)),
    ((28, 36, 78), (125, 211, 252)),
]

CHAPTER_BODY = (
    "夜里落过一场雨，甲板上的灯影被水汽揉成一片模糊的黄。船从旧码头缓缓离岸，"
    "岸上的人声像退潮一样低下去，只剩轮机在舱底不停地数着节拍。临行前，老船长把"
    "一只铁皮匣交给我，说里面装着半张航图和三封没有寄出的信，等过了第三道峡口再打开。\n\n"
    "我靠在栏边，看远处的灯塔一明一灭。它每一次亮起，都照见水面上一条细长的白线，"
    "像是有人用粉笔在黑板上划下的记号；等光暗下去，那条白线又悄悄挪动了一寸。"
    "同行的人说，这是潮在替我们数日子，数到第一百次，船就该靠岸了。\n\n"
    "舱里很静，只听得见纸页翻动的声音。我把航图摊在膝上，用手指一寸一寸量过去，"
    "发现图上标着名字的港口，有一半早已从新的海图里消失。也许这就是老船长留给我的"
    "功课：记住那些不再被标注的地方，也记住它们曾经有过灯、有过人声、有过等待。\n\n"
)


def _make_image(
    path: Path,
    width: int,
    height: int,
    base: tuple[int, int, int],
    accent: tuple[int, int, int],
    label: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), base)
    draw = ImageDraw.Draw(img)
    for row in range(height):
        k = row / max(1, height - 1)
        draw.line([(0, row), (width, row)], fill=tuple(int(c * (0.65 + 0.5 * k)) for c in base))
    cx, cy, radius = int(width * 0.62), int(height * 0.42), int(min(width, height) * 0.26)
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=accent)
    draw.rectangle((0, int(height * 0.82), width, height), fill=tuple(int(c * 0.45) for c in base))
    draw.text((int(width * 0.06), int(height * 0.06)), label, fill=(240, 240, 240))
    img.save(path)


def _make_quadrant_image(path: Path, width: int, height: int) -> None:
    """Four saturated quadrants (red/green/blue/yellow) for crop/order visibility."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), (220, 30, 30))
    draw = ImageDraw.Draw(img)
    mid_x, mid_y = width // 2, height // 2
    draw.rectangle((0, 0, mid_x - 1, mid_y - 1), fill=(220, 30, 30))
    draw.rectangle((mid_x, 0, width - 1, mid_y - 1), fill=(30, 190, 50))
    draw.rectangle((0, mid_y, mid_x - 1, height - 1), fill=(30, 60, 220))
    draw.rectangle((mid_x, mid_y, width - 1, height - 1), fill=(230, 200, 20))
    img.save(path)


def _make_white_image(path: Path, width: int, height: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), (255, 255, 255)).save(path)


def _seed(home: Path, work: Path) -> None:
    def put(rel: str, size: int) -> Path:
        path = home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    put("待整理/未归档样片.mp4", 1_200_000)
    put("游戏/Orbit Foundry/Game.exe", 4_200_000)
    put("游戏/夜行档案.exe", 2_100_000)
    put("游戏/Clockwork Harbor/ClockworkHarbor.exe", 1_800_000)
    put("番剧/Starlight Chronicle/episode01.mkv", 8_300_000)
    put("番剧/Starlight Chronicle/episode02.mkv", 3_100_000)
    put("番剧/白昼夢の記録/episode02.mkv", 3_100_000)
    put("视频/Design Archive 2026.mp4", 6_400_000)
    put("视频/城市漫游 · 秋日篇.mp4", 2_400_000)
    put("图片/Field Sketches/plate-01.png", 130_000)
    put("图片/Field Sketches/plate-02.png", 210_000)
    put("音声/RJ01123467 夜の作品/track01.mp3", 2_300_000)
    put("音声/RJ01123467 夜の作品/track02.mp3", 1_900_000)
    put("音声/雨音と珈琲 — ASMR.mp3", 2_800_000)
    put(
        "音声/这是一个非常非常长的音声作品标题用于测试卡片省略显示是否正确.mp3",
        1_100_000,
    )
    put("音声/Album/01 first.mp3", 3_300_000)
    put("音声/Album/02 second.mp3", 3_100_000)

    for index, name in enumerate(
        [
            "图片/Field Sketches/plate-01.png",
            "图片/Field Sketches/plate-02.png",
            "图片/雨后的车站.png",
        ]
    ):
        base, accent = PALETTE[index % len(PALETTE)]
        _make_image(home / name, 1280, 860, base, accent, f"PLATE {index + 1:02d}")

    sample_video = ROOT / ".local" / "validation-media" / "stage2_video.mp4"
    if sample_video.exists():
        clip = home / "视频" / "Synthetic Clip"
        clip.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_video, clip / "episode 1.mp4")
        shutil.copy2(sample_video, clip / "episode 2.mp4")

    # Full-text sources: book text and subtitle inside a library item.
    chronicle = home / "番剧" / "Starlight Chronicle"
    chapters = [
        f"第{['一', '二', '三'][index - 1]}章 启航之{index}\n\n" + CHAPTER_BODY * 4
        for index in range(1, 4)
    ]
    (chronicle / "story.txt").write_text("\n\n".join(chapters), encoding="utf-8")
    (chronicle / "episode01.srt").write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n灯塔在雾里亮起\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\n潮水漫过旧码头\n",
        encoding="utf-8",
    )
    (home / "游戏" / "Orbit Foundry" / "notes.nfo").write_text(
        "<title>Orbit Foundry</title><plot>一座漂浮在云海上的铸造厂。</plot>",
        encoding="utf-8",
    )
    (home / "视频" / "Design Archive 2026.lrc").write_text(
        "[00:01.00]设计档案开场\n[00:04.50]灯塔与潮汐的对话\n",
        encoding="utf-8",
    )

    # Reader fixtures (outside the library roots, standalone paths).
    reader = home / "阅读"
    reader.mkdir(parents=True, exist_ok=True)
    (reader / "夜航船.txt").write_text("\n\n".join(chapters), encoding="utf-8")
    comic = reader / "短篇漫画.cbz"
    # Stage 9C-4 (RV-36): mix quadrants, pure-white pages and wide/narrow pages so
    # crop, direction and border blending are visible directly in screenshots.
    page_specs = (
        ("quad", 900, 1300),
        ("white", 900, 1300),
        ("quad_wide", 1800, 900),
        ("quad_narrow", 500, 1800),
        ("white_tall", 800, 1400),
        ("palette", 900, 1300),
    )
    with zipfile.ZipFile(comic, "w") as archive:
        for index, (kind, pw, ph) in enumerate(page_specs):
            tmp = work / f"_page{index}.png"
            if kind.startswith("quad"):
                _make_quadrant_image(tmp, pw, ph)
            elif kind.startswith("white"):
                _make_white_image(tmp, pw, ph)
            else:
                base, accent = PALETTE[0]
                _make_image(tmp, pw, ph, base, accent, f"PAGE {index + 1}")
            archive.write(tmp, f"{index + 1:02d}.png")
            tmp.unlink()

    # Standalone viewer plates live outside library roots so scanning is unaffected.
    viewer_dir = work / "viewer_fixtures"
    _make_white_image(viewer_dir / "white_plate.png", 1200, 700)
    _make_quadrant_image(viewer_dir / "quad_plate.png", 1400, 900)


def _seed_metadata(context) -> list:
    items = context.library.list_items()
    metadata_specs = {
        "夜の作品": ("夜の作品 — 雨の記憶", "Studio Kagerou", "2026-10-30"),
        "雨音と珈琲 — ASMR": ("雨音と珈琲", "Kissa Records", "2026-09-12"),
        "Album": ("Album — Three Sketches", "Quiet Room", "2026-07-18"),
        "Starlight Chronicle": ("Starlight Chronicle", "North Pier", "2026-04-02"),
        "白昼夢の記録": ("白昼夢の記録", "Daydream Works", "2026-03-11"),
        "Design Archive 2026": ("Design Archive 2026", "Field Studio", "2026-02-20"),
        "城市漫游 · 秋日篇": ("城市漫游 · 秋日篇", "漫游社", "2026-01-15"),
        "Orbit Foundry": ("Orbit Foundry", "Foundry Team", "2026-11-05"),
        "夜行档案": ("夜行档案", "夜行工作室", "2026-10-02"),
        "Clockwork Harbor": ("Clockwork Harbor", "Harbor Works", "2026-09-21"),
        "Field Sketches": ("Field Sketches", "Plate Archive", "2026-06-06"),
    }
    cover_index = 0
    for item in items:
        for key, (title, creator, date) in metadata_specs.items():
            if item.name.startswith(key) or key in item.name:
                rid = f"RJ{120000 + cover_index}"
                cover_index += 1
                try:
                    context.metadata.apply_candidate(
                        item.id,
                        MetadataCandidate(
                            "dlsite",
                            rid,
                            100,
                            "preview",
                            title=title,
                            creator=creator,
                            release_date=date,
                            description="Preview fixture metadata for the UI audit.",
                        ),
                    )
                    base, accent = PALETTE[cover_index % len(PALETTE)]
                    img = Image.new("RGB", (560, 420), base)
                    draw = ImageDraw.Draw(img)
                    draw.rectangle((0, 0, 140, 420), fill=(255, 250, 0))
                    draw.rectangle((140, 0, 560, 420), fill=base)
                    draw.ellipse((250, 70, 520, 340), fill=accent)
                    draw.rectangle((0, 380, 560, 420), fill=tuple(int(c * 0.5) for c in base))
                    draw.text((170, 30), f"ARCHIVE {cover_index:02d}", fill=(237, 237, 237))
                    img.save(
                        context.paths.covers_dir / cover_filename("dlsite", rid),
                        "JPEG",
                        quality=90,
                    )
                except Exception:
                    traceback.print_exc()
                break
    try:
        asmr = context.tags.create_tag("ASMR", "highlights", "#5ad5c6")
        heal = context.tags.create_tag("癒し", "highlights", "#f5c56b")
        rain = context.tags.create_tag("雨音", "situations", "#7fc8ff")
        for name, tag_ids in {
            "雨音と珈琲 — ASMR": [asmr.id, heal.id, rain.id],
            "Orbit Foundry": [heal.id],
            "夜の作品": [heal.id, rain.id],
            "Starlight Chronicle": [heal.id],
        }.items():
            target = next((it for it in items if it.name.startswith(name)), None)
            if target is not None:
                context.tags.set_manual_tags(target.id, tag_ids)
    except Exception:
        traceback.print_exc()
    try:
        context.bookmarks.create_bookmark(
            "https://example.org/field-notes",
            "Field Notes — 设计参考",
            "长期收藏的工业设计与字体资料。",
            favorite=True,
            tag_ids=[],
        )
    except Exception:
        traceback.print_exc()
    return items


def _seed_positions(context, home: Path) -> None:
    positions = ReadingPositions(context.database)
    try:
        positions.save(home / "阅读" / "夜航船.txt", text_locator(1, 200), 38.0)
        items = context.library.list_items()
        chronicle = next((it for it in items if it.name == "Starlight Chronicle"), None)
        if chronicle is not None:
            positions.save_for_item(
                chronicle.id,
                "story.txt",
                Path(chronicle.full_path) / "story.txt",
                text_locator(0, 320),
                12.0,
            )
    except Exception:
        traceback.print_exc()


def _wait_scan(app: QApplication, window: MainWindow, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if window._scan_started_once and not window._scanning:
            app.processEvents()
            return
        time.sleep(0.01)


def _capture(app: QApplication, argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=".local/v1.17.0/ui_audit/shots")
    parser.add_argument("--home", default="")
    parser.add_argument("--lang", default="zh_CN", choices=("zh_CN", "en", "ja"))
    parser.add_argument("--theme", default="default", choices=("default", "dark"))
    parser.add_argument(
        "--quick",
        action="store_true",
        help="main / settings / reader / fulltext / new dialogs only",
    )
    parser.add_argument("--tag", default="", help="filename suffix, e.g. light / dark / 150")
    parser.add_argument(
        "--strict-audit",
        action="store_true",
        help="exit with status 1 when any captured shot's audit_layout reports findings",
    )
    parser.add_argument(
        "--only",
        default="",
        help="comma-separated shot names to capture (default: all)",
    )
    args = parser.parse_args(argv)

    out = (
        (ROOT / args.output) if not Path(args.output).is_absolute() else Path(args.output)
    ).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.home:
        requested_home = Path(args.home)
        home = (requested_home if requested_home.is_absolute() else ROOT / requested_home).resolve()
        local_root = (ROOT / ".local").resolve()
        if not (home.is_relative_to(out) or home.is_relative_to(local_root)):
            raise ValueError(f"--home must be inside --output or {local_root}: {home}")
        if home.exists():
            raise ValueError(
                f"--home already exists; choose a fresh directory instead of deleting it: {home}"
            )
    else:
        home = out / "home"
        if home.exists():
            home = out / f"home-{uuid.uuid4().hex[:8]}"
    home.mkdir(parents=True, exist_ok=True)
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)

    apply_app_style(app, args.theme, args.lang)
    context = bootstrap(home, console_log=False)
    # Construct the window in the requested language/theme, matching a real
    # startup with those settings.  Runtime language switches keep already
    # cached Qt labels on the previous font stack in the offscreen backend.
    if context.settings.language != args.lang or context.settings.theme != args.theme:
        context.settings = replace(context.settings, language=args.lang, theme=args.theme)
    if context.translator.language != args.lang:
        context.translator.set_language(args.lang)
    _seed(home, work)
    context.library.scan()
    items = _seed_metadata(context)
    # Stage 6 needs representative virtual and mixed collections in the
    # unified workspace screenshots.
    try:
        seed_items = list(context.library.list_items("all"))
        if seed_items:
            virtual = context.collections.create_collection("周末清单", "留到周末慢慢看的作品")
            context.collections.add_items(virtual.id, [it.id for it in seed_items[:2]])
            mixed = context.mixed.create_collection("夜航主题")
            context.mixed.add_library_items(mixed.id, [it.id for it in seed_items[:3]])
    except Exception:
        traceback.print_exc()
    try:
        context.text_index.refresh()
    except Exception:
        traceback.print_exc()
    _seed_positions(context, home)

    suffix = f"__{args.lang}__{args.theme}"
    if args.tag:
        suffix += f"__{args.tag}"
    only_names = {part.strip() for part in args.only.split(",") if part.strip()} or None
    audit_records: list[dict] = []

    def settle(count: int = 20, delay: float = 0.005) -> None:
        for _ in range(count):
            app.processEvents()
            time.sleep(delay)

    def shot(name: str, widget) -> None:
        if only_names is not None and name not in only_names:
            return
        settle(24)
        findings = list(audit_layout(widget))
        filename = f"{name}{suffix}.png"
        ok = widget.grab().save(str(out / filename))
        audit_records.append(
            {
                "shot": name,
                "file": filename,
                "ok": bool(ok),
                "width": widget.width(),
                "height": widget.height(),
                "finding_count": len(findings),
                "findings": [str(item) for item in findings],
            }
        )
        print(
            f"SHOT {filename} ok={ok} size={widget.width()}x{widget.height()} "
            f"audit_findings={len(findings)}",
            flush=True,
        )
        for finding in findings:
            print(f"AUDIT_DETAIL {filename} {finding}", flush=True)

    def guard(name: str, factory, *, shot_names: tuple[str, ...] = ()) -> None:
        if (
            only_names is not None
            and name not in only_names
            and not any(item in only_names for item in shot_names)
        ):
            return
        try:
            widget = factory()
        except Exception:
            print(f"FAIL {name}", flush=True)
            traceback.print_exc()
            return
        if widget is None:
            return
        try:
            if hasattr(widget, "show"):
                widget.show()
            shot(name, widget)
        except Exception:
            print(f"FAIL {name} (render)", flush=True)
            traceback.print_exc()
        finally:
            try:
                widget.close()
            except Exception:
                pass
            settle(4)

    window = MainWindow(context)
    window.set_theme(args.theme)
    settle(20)
    window.resize(1280, 800)
    window.show()
    _wait_scan(app, window)
    window.resize(1280, 800)
    settle(30)
    if window._model.rowCount() > 0:
        window._list_view.setCurrentIndex(window._model.index(0, 0))
        settle(30)
    shot("main_default_detail", window)
    window.resize(1120, 680)
    settle(40)
    shot("main_min_detail", window)
    window.resize(1280, 800)
    settle(20)
    if args.theme != "default":
        window.set_theme("default")
        settle(20)
        shot("main_light_detail", window)
        window.set_theme(args.theme)
        settle(20)
    for category in ("games", "voice", "images", "bookmarks"):
        try:
            window._nav_buttons[category].click()
            settle(30)
            shot(f"main_{category}", window)
        except Exception:
            traceback.print_exc()
    window._nav_buttons["all"].click()
    settle(30)

    # Stage 6: unified collections workspace, command palette, shortcut help
    # and the shared card command menu at the minimum window size.
    from media_library.ui.command_palette import CommandPaletteDialog
    from media_library.ui.command_registry import SURFACE_CARD, CommandContext
    from media_library.ui.shortcut_help_dialog import ShortcutHelpDialog

    window.resize(1120, 680)
    settle(30)
    window._nav_buttons["mixed"].click()
    settle(40)
    shot("collections_virtual", window)
    workspace = window._collections_workspace
    workspace.set_tab("mixed")
    settle(40)
    shot("collections_mixed", window)
    workspace.set_tab("virtual")
    settle(20)
    palette_context = CommandContext(item=items[0] if items else None, source="palette")
    guard(
        "command_palette",
        lambda: CommandPaletteDialog(
            window._commands,
            window._t,
            context=palette_context,
            parent=window,
        ),
    )
    guard(
        "shortcut_help",
        lambda: ShortcutHelpDialog(window._commands, window._t, window, parent=window),
    )

    def capture_card_menu():
        if not items:
            return None
        menu = window._build_item_command_menu(SURFACE_CARD, items[0])
        menu.show()
        settle(20)
        return menu

    guard("card_command_menu", capture_card_menu)
    window._nav_buttons["all"].click()
    window.resize(1280, 800)
    settle(30)

    book = home / "阅读" / "夜航船.txt"
    comic = home / "阅读" / "短篇漫画.cbz"

    def capture_reader() -> None:
        from media_library.ui.reader_dialog import ReaderDialog

        dialog = ReaderDialog(context, book, window)
        dialog.show()
        settle(40)
        shot("reader_text", dialog)
        dialog.close()
        settle(6)
        dialog = ReaderDialog(context, comic, window)
        dialog.show()
        settle(50, 0.01)
        shot("reader_comic", dialog)
        dialog.close()
        settle(6)

        # Stage 9C-4 (RV-36): non-immersive paged + Webtoon wide/narrow/quadrant shots.
        reader_shot_names = {
            "reader_comic_standard",
            "reader_comic_webtoon",
            "reader_comic_webtoon_wide_narrow",
        }
        if only_names is None or (reader_shot_names & only_names):
            dialog = ReaderDialog(context, comic, window)
            dialog.show()
            settle(50, 0.01)
            dialog._immersive_button.setChecked(False)
            settle(50, 0.01)
            shot("reader_comic_standard", dialog)
            if dialog._comic_fit != "width":
                dialog._set_comic_fit("width")
                settle(30, 0.01)
            dialog._set_comic_webtoon(True)
            settle(90, 0.01)
            shot("reader_comic_webtoon", dialog)
            view = dialog._comic_webtoon_view
            view.scroll_to_page(2)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and not {2, 3}.issubset(view.loaded_indices()):
                settle(50, 0.01)
            settle(80, 0.01)
            shot("reader_comic_webtoon_wide_narrow", dialog)
            dialog.close()
            settle(6)

    guard(
        "reader",
        capture_reader,
        shot_names=(
            "reader_text",
            "reader_comic",
            "reader_comic_standard",
            "reader_comic_webtoon",
            "reader_comic_webtoon_wide_narrow",
        ),
    )

    def capture_image_viewer() -> None:
        from media_library.ui.image_viewer import ImageViewerDialog

        viewer_dir = work / "viewer_fixtures"
        files = [
            MediaFile(viewer_dir / "white_plate.png", "white_plate.png"),
            MediaFile(viewer_dir / "quad_plate.png", "quad_plate.png"),
        ]
        dialog = ImageViewerDialog(context, None, files, window, title="Audit plates")
        dialog.show()
        settle(40, 0.01)
        dialog.resize(1120, 680)
        settle(50, 0.01)
        shot("image_viewer", dialog)
        dialog.resize(640, 420)
        settle(50, 0.01)
        shot("image_viewer_min", dialog)
        dialog.close()
        settle(6)

    guard(
        "image_viewer",
        capture_image_viewer,
        shot_names=("image_viewer", "image_viewer_min"),
    )

    from media_library.ui.continue_reading_dialog import ContinueReadingDialog

    def capture_continue_reading() -> None:
        dialog = ContinueReadingDialog(context, window)
        dialog.show()
        settle(20)
        shot("continue_reading", dialog)
        dialog.close()
        settle(6)

    guard("continue_reading", capture_continue_reading)

    from media_library.ui.fulltext_search_dialog import FullTextSearchDialog

    def capture_fulltext() -> None:
        dialog = FullTextSearchDialog(context, window, initial_query="灯塔")
        dialog.show()
        settle(40)
        shot("fulltext_search", dialog)
        dialog.close()
        settle(6)
        dialog = FullTextSearchDialog(context, window, initial_query="雾")
        dialog.show()
        settle(80, 0.01)
        shot("fulltext_search_short_query", dialog)
        dialog.close()
        settle(6)

    guard("fulltext", capture_fulltext)

    from media_library.ui.settings_dialog import SettingsDialog

    def capture_settings() -> None:
        dialog = SettingsDialog(context, window)
        dialog.show()
        settle(20)
        shot("settings_interface", dialog)
        for section in ("network", "sources", "storage", "about"):
            dialog._show_section(section)
            settle(15)
            shot(f"settings_{section}", dialog)
        dialog._show_section("interface")
        if args.theme != "default":
            window.set_theme("default")
            settle(20)
            dialog._show_section("interface")
            settle(10)
            shot("settings_interface_light", dialog)
            window.set_theme(args.theme)
            settle(20)
        dialog.close()
        settle(4)

    guard("settings", capture_settings)

    if not args.quick:
        from media_library.ui.bookmark_dialog import BookmarkDialog
        from media_library.ui.collections_dialog import CollectionsDialog
        from media_library.ui.continue_watching_dialog import ContinueWatchingDialog
        from media_library.ui.game_history_dialog import GameHistoryDialog
        from media_library.ui.import_preview_dialog import ImportPreviewDialog
        from media_library.ui.local_metadata_dialog import LocalMetadataDialog
        from media_library.ui.maintenance_dialog import MaintenanceDialog
        from media_library.ui.metadata_batch_dialog import MetadataBatchDialog
        from media_library.ui.metadata_derivation_dialog import MetadataDerivationDialog
        from media_library.ui.metadata_dialog import MetadataDialog
        from media_library.ui.metadata_health_dialog import MetadataHealthDialog
        from media_library.ui.move_dialog import MoveDialog
        from media_library.ui.move_history_dialog import MoveHistoryDialog
        from media_library.ui.roots_dialog import RootsDialog
        from media_library.ui.tag_manager_dialog import TagManagerDialog
        from media_library.ui.tag_picker_dialog import TagAssignmentDialog, TagFilterDialog

        voice_item = next(
            (it for it in items if it.name.startswith("雨音と珈琲")),
            items[0],
        )
        game_item = next(
            (it for it in items if it.name.startswith("Orbit Foundry")),
            items[0],
        )
        inbox_item = next((it for it in items if it.category == "inbox"), None)
        guard("metadata", lambda: MetadataDialog(context, voice_item, window))
        guard(
            "metadata_batch",
            lambda: MetadataBatchDialog(context, items[:5], window),
        )
        guard("metadata_derivation", lambda: MetadataDerivationDialog(context, game_item, window))
        guard("local_metadata", lambda: LocalMetadataDialog(context, game_item, window))
        guard("tag_assignment", lambda: TagAssignmentDialog(context, [voice_item], window))
        guard("tag_filter", lambda: TagFilterDialog(context, [], "any", window))
        guard("tag_manager", lambda: TagManagerDialog(context, window))
        guard("bookmark", lambda: BookmarkDialog(context, None, window))
        if inbox_item is not None:
            guard("move", lambda: MoveDialog(context, inbox_item.full_path, window))
        guard("roots", lambda: RootsDialog(context.library, context.translator, window))
        guard("collections", lambda: CollectionsDialog(context, window))
        guard("metadata_health", lambda: MetadataHealthDialog(context, window))
        guard("maintenance", lambda: MaintenanceDialog(context, window))
        guard("import_preview", lambda: ImportPreviewDialog(context, window))
        guard("move_history", lambda: MoveHistoryDialog(context, window))
        guard("continue_watching", lambda: ContinueWatchingDialog(context, window))
        guard(
            "game_history",
            lambda: GameHistoryDialog(context.games, game_item, context.translator, window),
        )

        def capture_player() -> None:
            from media_library.ui.player_dialog import PlayerDialog

            video_item = next(
                (it for it in context.library.list_items("videos") if it.name == "Synthetic Clip"),
                None,
            )
            if video_item is None:
                return
            files = discover_media_files(video_item)
            dialog = PlayerDialog(context, video_item, files)
            try:
                dialog._volume_slider.setValue(0)
                dialog._engine.set_muted(True)
            except Exception:
                traceback.print_exc()
            dialog.show()
            settle(160, 0.02)
            shot("player", dialog)
            dialog.close()
            settle(10)

        guard("player", capture_player)

    try:
        window.close()
    except Exception:
        pass
    settle(10)
    try:
        context.close()
    except Exception:
        pass
    total_findings = sum(record["finding_count"] for record in audit_records)
    summary = {
        "lang": args.lang,
        "theme": args.theme,
        "tag": args.tag,
        "platform": app.platformName(),
        "strict_audit": bool(args.strict_audit),
        "shots": len(audit_records),
        "finding_count": total_findings,
        "shots_with_findings": sum(1 for record in audit_records if record["finding_count"]),
        "records": audit_records,
    }
    summary_path = out / f"audit_summary{suffix}.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"AUDIT_SUMMARY file={summary_path.name} shots={len(audit_records)} "
        f"finding_count={total_findings} strict_audit={int(bool(args.strict_audit))}",
        flush=True,
    )
    print("DONE", flush=True)
    if args.strict_audit and total_findings > 0:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication(["ui-audit"])
    try:
        return _capture(app, argv)
    except SystemExit as exc:  # argparse --help
        return int(exc.code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
