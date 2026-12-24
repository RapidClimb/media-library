from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QWidget
from ui_layout_audit import audit_layout

from media_library.app import bootstrap
from media_library.ui.endfield_widgets import ElidedLabel
from media_library.ui.main_window import ALL_VIEW, MainWindow
from media_library.ui.paint_kit import text_width
from media_library.ui.theme import apply_app_style


def _make_deep_dir(base: Path, leaf: str) -> Path:
    folder = (
        base
        / "游戏资源归档库2026年度完整收藏合集"
        / "Independent_Tactics_Collection_Archive_2026"
        / leaf
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _painted_text(label: QLabel) -> str:
    """Return the actual string handed to QLabel, not an overridden text()."""
    return QLabel.text(label)


def _assert_unwrapped_per_line(label: QLabel) -> None:
    """Each painted line maps in order to one source line, never overflowing."""
    full_lines = label.text().split("\n")
    visible_full = full_lines[:4]
    painted_lines = _painted_text(label).split("\n")
    assert len(painted_lines) == len(visible_full), (full_lines, painted_lines)
    limit = label.contentsRect().width() + 1.0
    for full_line, painted_line in zip(visible_full, painted_lines, strict=True):
        assert text_width(painted_line, label.font()) <= limit, (
            f"painted line wider than label: {text_width(painted_line, label.font())} > {limit}"
        )
        assert len(painted_line.strip()) >= 2, f"orphan / empty fragment line: {painted_line!r}"
        if painted_line == full_line:
            continue
        # Fragments separated by ellipsis must appear in order in the source line.
        pos = 0
        for part in painted_line.split("…"):
            part = part.rstrip()
            if not part:
                continue
            found = full_line.find(part, pos)
            assert found >= pos, (full_line, painted_line)
            pos = found + len(part)


@pytest.mark.parametrize("lang", ["zh_CN", "en", "ja"])
@pytest.mark.parametrize("size", [(1120, 680), (1280, 800)])
@pytest.mark.parametrize("theme", ["default", "dark"])
def test_empty_roots_long_path_matrix(
    qapp, tmp_path: Path, wait_for_scan, lang: str, size: tuple[int, int], theme: str
) -> None:
    """RV-35: a deep CJK/ASCII drive path never wraps onto a single-char orphan line."""
    context = bootstrap(tmp_path / "home", console_log=False)
    long_dir = _make_deep_dir(tmp_path / "external_roots", "超深嵌套目录最终精选版游戏盘")
    context.library.add_root("games", long_dir)
    window = MainWindow(context)
    try:
        window.resize(*size)
        window.show()
        assert wait_for_scan(window) is True
        if lang != "zh_CN":
            assert window.set_language(lang) is True
        apply_app_style(qapp, theme, lang)
        window._nav_buttons["games"].click()
        window.resize(*size)
        qapp.processEvents()
        qapp.processEvents()

        roots: QWidget = window._empty_roots
        deep_records = [
            r
            for r in context.library.list_roots()
            if r.category == "games" and "external_roots" in str(r.last_known_path)
        ]
        assert len(deep_records) == 1
        record = deep_records[0]
        full_path = (
            str(record.resolved_root)
            if record.online and record.resolved_root is not None
            else record.last_known_path
        )
        assert roots.isHidden() is False
        assert isinstance(roots, ElidedLabel)
        assert roots.wordWrap() is False
        assert full_path in roots.text()
        assert roots.toolTip() == roots.text()
        assert roots.accessibleDescription() == roots.text()
        assert full_path in roots.toolTip()

        _assert_unwrapped_per_line(roots)
        full_lines = roots.text().split("\n")
        source_index = next(i for i, line in enumerate(full_lines) if full_path in line)
        source_line = full_lines[source_index]
        assert text_width(source_line, roots.font()) > roots.contentsRect().width()
        painted_deep = _painted_text(roots).split("\n")[source_index]
        assert "…" in painted_deep

        assert roots.width() <= min(600, roots.parentWidget().contentsRect().width())
        assert roots.width() <= window.width()
        assert roots.height() >= roots.heightForWidth(roots.width())
        assert audit_layout(window) == []

        # Round-trip ALL_VIEW (capped 4 lines) -> games (fewer lines) must shrink
        # the roots label height instead of sticking at a stale fixed height.
        all_height = 0
        window._nav_buttons[ALL_VIEW].click()
        qapp.processEvents()
        qapp.processEvents()
        all_height = roots.height()
        assert audit_layout(window) == []

        window._nav_buttons["games"].click()
        qapp.processEvents()
        qapp.processEvents()
        assert roots.height() < all_height
        assert roots.height() <= roots.heightForWidth(roots.width()) + 2
        assert audit_layout(window) == []
    finally:
        window.close()
        window.deleteLater()
        apply_app_style(qapp, "default", "zh_CN")
        qapp.processEvents()


@pytest.mark.parametrize("lang", ["zh_CN", "en"])
def test_empty_roots_all_view_multi_directory_one_line_each(
    qapp, tmp_path: Path, wait_for_scan, lang: str
) -> None:
    """RV-35: ALL_VIEW keeps every configured directory on its own elided line."""
    context = bootstrap(tmp_path / "home", console_log=False)
    paths = {
        "games": _make_deep_dir(tmp_path / "roots_a", "动作冒险独立游戏精选合集目录"),
        "videos": _make_deep_dir(tmp_path / "roots_b", "蓝光原盘超高清剧集收藏目录"),
        "images": _make_deep_dir(tmp_path / "roots_c", "高清插画与壁纸资源归档目录"),
    }
    for category, folder in paths.items():
        context.library.add_root(category, folder)

    window = MainWindow(context)
    try:
        window.resize(1120, 680)
        window.show()
        assert wait_for_scan(window) is True
        if lang != "zh_CN":
            assert window.set_language(lang) is True
        apply_app_style(qapp, "default", lang)
        window._nav_buttons[ALL_VIEW].click()
        qapp.processEvents()
        qapp.processEvents()

        roots = window._empty_roots
        full_text = roots.text()
        for folder in paths.values():
            assert str(folder.resolve()) in full_text or str(folder) in full_text

        assert roots.toolTip() == full_text
        assert roots.accessibleDescription() == full_text
        assert roots.wordWrap() is False
        # Every configured directory source line maps to exactly one painted line.
        _assert_unwrapped_per_line(roots)
        assert len(_painted_text(roots).split("\n")) == 4
        assert _painted_text(roots).split("\n")[-1].endswith("…")
        assert roots.height() >= roots.heightForWidth(roots.width()) - 2
        assert audit_layout(window) == []
    finally:
        window.close()
        window.deleteLater()
        apply_app_style(qapp, "default", "zh_CN")
        qapp.processEvents()
