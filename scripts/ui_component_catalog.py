#!/usr/bin/env python3
"""Offscreen component catalog and layout-audit baseline for U3.

Development/audit tool only; never imported by the application.  It renders the
core controls (dialog header, panels, cards, empty state, progress/status and
buttons) from the real ui modules and the shared ThemeSpec tokens for:

    3 languages x 2 themes x 3 UI scales (100% / 125% / 150%)

Each combination is checked with ``tests/ui_layout_audit.py`` and saved as a
PNG baseline under ``--output`` together with a deterministic ``manifest.json``
(scale, theme, language, dimensions, sha256, findings).

Usage:
    python scripts/ui_component_catalog.py --output .local/component-catalog
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCALES = "1,1.25,1.5"
DEFAULT_THEMES = "default,dark"
DEFAULT_LANGUAGES = "zh_CN,en,ja"


def _csv(raw: str) -> list[str]:
    values = [part.strip() for part in raw.split(",") if part.strip()]
    if not values:
        raise SystemExit("expected a non-empty comma-separated list")
    return values


def _scales(raw: str) -> list[float]:
    values: list[float] = []
    for part in _csv(raw):
        try:
            value = float(part)
        except ValueError as exc:
            raise SystemExit(f"invalid scale: {part!r}") from exc
        if value <= 0:
            raise SystemExit(f"scale must be positive: {part!r}")
        if value not in values:
            values.append(value)
    return values


def _run_parent(args: argparse.Namespace) -> int:
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    scales = _scales(args.scales)
    themes = _csv(args.themes)
    languages = _csv(args.languages)
    entries: list[dict[str, object]] = []
    for scale in scales:
        report_path = output / f".report-{scale:g}.json"
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--child",
            "--scale",
            f"{scale:g}",
            "--shots-dir",
            str(output),
            "--report",
            str(report_path),
            "--themes",
            ",".join(themes),
            "--languages",
            ",".join(languages),
        ]
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONUTF8"] = "1"
        env["MEDIA_LIBRARY_DISABLE_DLSITE_ONLINE"] = "1"
        env["QT_SCALE_FACTOR"] = f"{scale:g}"
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        if result.returncode != 0:
            sys.stderr.write(result.stdout)
            sys.stderr.write(result.stderr)
            return result.returncode or 1
        payload = json.loads(report_path.read_text(encoding="utf-8"))
        report_path.unlink(missing_ok=True)
        entries.extend(payload["entries"])
    entries.sort(key=lambda entry: (entry["scale"], entry["theme"], entry["language"]))
    finding_count = sum(len(entry["findings"]) for entry in entries)
    src_dir = str(ROOT / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from media_library.ui.features.theme import DEFAULT_BREAKPOINTS, DEFAULT_LAYOUT_SPEC

    layout_tokens = asdict(DEFAULT_LAYOUT_SPEC)
    layout_tokens.update(asdict(DEFAULT_BREAKPOINTS))
    manifest = {
        "schema": 1,
        "scales": scales,
        "themes": themes,
        "languages": languages,
        "layout_tokens": layout_tokens,
        "finding_count": finding_count,
        "entries": entries,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    for entry in entries:
        for finding in entry["findings"]:
            print(f"[{entry['scale_percent']}% {entry['theme']} {entry['language']}] {finding}")
    print(
        f"component catalog: {len(entries)} screenshots, {finding_count} findings, output={output}"
    )
    return 1 if finding_count else 0


def _settle(app, seconds: float = 0.08) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def _run_child(args: argparse.Namespace) -> int:
    for entry in (str(ROOT / "src"), str(ROOT / "tests")):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    from PySide6.QtCore import QAbstractListModel, Qt
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import (
        QApplication,
        QHBoxLayout,
        QLabel,
        QProgressBar,
        QSizePolicy,
        QStyle,
        QStyleOptionViewItem,
        QVBoxLayout,
        QWidget,
    )
    from ui_layout_audit import audit_layout

    from media_library.i18n import Translator
    from media_library.library.models import LibraryItem
    from media_library.ui.dialog_scaffold import DialogHeader, EmptyState, WrappedLabel
    from media_library.ui.endfield import is_theme_name
    from media_library.ui.endfield_chrome import CornerPanel, EmptyCanvas, ToneFrame
    from media_library.ui.endfield_labels import BadgeLabel
    from media_library.ui.endfield_polish import polish_endfield, set_text_tone
    from media_library.ui.endfield_style import endfield_palette
    from media_library.ui.endfield_telemetry import SignalBar
    from media_library.ui.endfield_widgets import ChamferButton
    from media_library.ui.features.theme import DEFAULT_LAYOUT_SPEC, DEFAULT_THEME_REGISTRY
    from media_library.ui.library_grid_view import (
        CELL_HEIGHT,
        CELL_WIDTH,
        ITEM_ROLE,
        LibraryCardDelegate,
    )
    from media_library.ui.paint_kit import widget_token
    from media_library.ui.theme import (
        apply_app_language,
        apply_app_style,
        set_active_theme,
        theme_manager,
    )

    scale = float(args.scale)
    themes = _csv(args.themes)
    languages = _csv(args.languages)
    unknown = [name for name in themes if not is_theme_name(name)]
    if unknown:
        raise SystemExit(f"unknown themes: {unknown!r}")
    shots_dir = args.shots_dir.resolve()
    shots_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([sys.argv[0]])
    apply_app_style(app, DEFAULT_THEME_REGISTRY.default_name, "zh_CN")

    class CatalogSurface(QWidget):
        def paintEvent(self, event) -> None:  # Qt override
            del event
            painter = QPainter(self)
            painter.fillRect(self.rect(), widget_token(self, "paper"))
            painter.end()

        def apply_theme(self) -> None:
            polish_endfield(self)
            for widget in self.findChildren(QWidget):
                widget.update()
            self.update()

    class CardModel(QAbstractListModel):
        def __init__(self, item: LibraryItem, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self._item = item

        def rowCount(self, parent=None) -> int:  # Qt override
            return 0 if parent is not None and parent.isValid() else 1

        def data(self, index, role=Qt.ItemDataRole.DisplayRole):  # Qt override
            if index.isValid() and index.row() == 0 and role == ITEM_ROLE:
                return self._item
            return None

    class CatalogCard(QWidget):
        def __init__(
            self,
            item: LibraryItem,
            texts: dict[str, object],
            *,
            selected: bool,
            parent: QWidget | None = None,
        ) -> None:
            super().__init__(parent)
            self.setFixedSize(CELL_WIDTH, CELL_HEIGHT)
            self._selected = selected
            self._model = CardModel(item, self)
            self._delegate = LibraryCardDelegate(self)
            self._delegate.set_texts(**texts)

        def paintEvent(self, event) -> None:  # Qt override
            del event
            painter = QPainter(self)
            option = QStyleOptionViewItem()
            option.initFrom(self)
            option.rect = self.rect()
            option.widget = self
            if self._selected:
                option.state |= QStyle.StateFlag.State_Selected
            self._delegate.paint(painter, option, self._model.index(0, 0))
            painter.end()

    def build_catalog(language: str) -> CatalogSurface:
        translator = Translator(language)
        tr = translator.tr
        root = CatalogSurface()
        root.setObjectName("componentCatalog")
        root.setWindowTitle(tr("settings.theme.title"))
        root.setFixedSize(DEFAULT_LAYOUT_SPEC.min_window_width, 760)
        root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(SignalBar(root))

        badges = QWidget(root)
        badges_layout = QHBoxLayout(badges)
        badges_layout.setContentsMargins(0, 0, 0, 0)
        badges_layout.setSpacing(8)
        default_badge = BadgeLabel(tr("settings.theme.default"), badges)
        default_badge.setObjectName("availabilityBadge")
        default_badge.setProperty("state", "staged")
        dark_badge = BadgeLabel(tr("settings.theme.dark"), badges)
        dark_badge.setObjectName("availabilityBadge")
        dark_badge.setProperty("state", "missing")
        badges_layout.addWidget(default_badge)
        badges_layout.addWidget(dark_badge)

        header = DialogHeader(
            root,
            eyebrow=tr("settings.eyebrow.interface"),
            title=tr("settings.theme.title"),
            description=tr("settings.theme.default_hint"),
            trailing=badges,
        )
        header.add_to(layout)

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(12)
        right = QVBoxLayout()
        right.setSpacing(12)

        panel = CornerPanel(root, cut=DEFAULT_LAYOUT_SPEC.cut_panel)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 16, 16, 16)
        panel_layout.setSpacing(8)
        section_label = QLabel(tr("settings.nav.interface"), panel)
        section_label.setObjectName("sectionHeading")
        panel_layout.addWidget(section_label)
        title_label = QLabel(tr("settings.theme.title"), panel)
        title_label.setObjectName("listRowPrimary")
        panel_layout.addWidget(title_label)
        desc_label = QLabel(tr("settings.theme.default_hint"), panel)
        desc_label.setObjectName("listRowSecondary")
        panel_layout.addWidget(desc_label)
        progress = QProgressBar(panel)
        progress.setRange(0, 100)
        progress.setValue(64)
        progress.setTextVisible(False)
        progress.setFixedHeight(12)
        progress.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        panel_layout.addWidget(progress)
        status_label = QLabel(tr("settings.network.saved"), panel)
        status_label.setObjectName("scanStatus")
        set_text_tone(status_label, "attention")
        panel_layout.addWidget(status_label)
        panel_layout.addStretch(1)
        left.addWidget(panel)

        item = LibraryItem(
            id=1,
            root_id=1,
            category="games",
            relative_path="Orbit Foundry/Game.exe",
            name="Game.exe",
            title=tr("settings.storage.title"),
            kind="game",
            size_bytes=1024,
            modified_ns=None,
            indexed_at="2026-12-29T00:00:00",
            is_missing=False,
            availability="available",
            root_path="C:/Library",
            full_path="C:/Library/games/Orbit Foundry/Game.exe",
        )
        card_texts: dict[str, object] = {
            "category_labels": {"games": tr("settings.nav.interface")},
            "cover_labels": {"games": tr("settings.theme.title")},
            "status_labels": {"available": tr("settings.theme.default")},
            "folder_label": tr("settings.nav.interface"),
        }
        cards = QHBoxLayout()
        cards.setSpacing(12)
        cards.addWidget(CatalogCard(item, card_texts, selected=False, parent=root))
        cards.addWidget(CatalogCard(item, card_texts, selected=True, parent=root))
        cards.addStretch(1)
        left.addLayout(cards)
        left.addStretch(1)

        alert = ToneFrame(root, alert=True)
        alert_layout = QVBoxLayout(alert)
        alert_layout.setContentsMargins(16, 12, 16, 12)
        alert_layout.setSpacing(6)
        alert_title = QLabel(tr("settings.theme.dark_hint"), alert)
        alert_title.setObjectName("dropHintLabel")
        alert_layout.addWidget(alert_title)
        alert_hint = QLabel(tr("settings.theme.default_hint"), alert)
        alert_hint.setObjectName("hintLabel")
        alert_layout.addWidget(alert_hint)
        right.addWidget(alert)

        muted = ToneFrame(root, alert=False)
        muted_layout = QVBoxLayout(muted)
        muted_layout.setContentsMargins(16, 12, 16, 12)
        muted_layout.setSpacing(6)
        muted_title = QLabel(tr("settings.scan_rules.title"), muted)
        muted_title.setObjectName("sectionHeading")
        muted_layout.addWidget(muted_title)
        muted_text = WrappedLabel(tr("settings.theme.dark_hint"), muted, max_width=480)
        muted_text.setObjectName("dialogDescription")
        muted_layout.addWidget(muted_text)
        right.addWidget(muted)

        empty_canvas = EmptyCanvas(root)
        empty_layout = QVBoxLayout(empty_canvas)
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.setSpacing(0)
        empty_layout.addWidget(
            EmptyState(
                tr("settings.storage.title"), tr("settings.theme.default_hint"), empty_canvas
            )
        )
        right.addWidget(empty_canvas, 1)

        body.addLayout(left, 1)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        button_specs = (
            ("primaryButton", "action.play", True),
            ("", "action.view", True),
            ("dangerButton", "settings.roots.remove", True),
            ("miniButton", "settings.fulltext.rebuild", True),
            ("", "settings.network.test", False),
        )
        for object_name, key, enabled in button_specs:
            button = ChamferButton(tr(key), root)
            if object_name:
                button.setObjectName(object_name)
            button.setEnabled(enabled)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        polish_endfield(root)
        return root

    entries: list[dict[str, object]] = []
    for theme_name in themes:
        for language in languages:
            apply_app_language(app, language)
            catalog = build_catalog(language)
            catalog.show()
            dispose_theme = theme_manager.register(catalog, catalog.apply_theme)
            set_active_theme(theme_name)
            app.setPalette(endfield_palette(theme_name))
            _settle(app, 0.08)
            _settle(app, 0.02)
            findings = [str(finding) for finding in audit_layout(catalog)]
            percent = int(round(scale * 100))
            filename = f"catalog_{theme_name}_{language}_{percent}.png"
            target = shots_dir / filename
            pixmap = catalog.grab()
            if not pixmap.save(str(target), "PNG"):
                raise RuntimeError(f"could not save screenshot {target}")
            payload = target.read_bytes()
            entries.append(
                {
                    "scale": scale,
                    "scale_percent": percent,
                    "theme": theme_name,
                    "language": language,
                    "screenshot": filename,
                    "width": pixmap.width(),
                    "height": pixmap.height(),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "findings": findings,
                }
            )
            dispose_theme()
            catalog.close()
            catalog.deleteLater()
            _settle(app, 0.02)

    report = {"entries": entries}
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / ".local" / "component-catalog",
        help="directory for PNG baselines and manifest.json",
    )
    parser.add_argument("--scales", default=DEFAULT_SCALES, help="comma-separated scale factors")
    parser.add_argument("--themes", default=DEFAULT_THEMES, help="comma-separated theme names")
    parser.add_argument(
        "--languages", default=DEFAULT_LANGUAGES, help="comma-separated locale names"
    )
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scale", type=float, default=1.0, help=argparse.SUPPRESS)
    parser.add_argument("--shots-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--report", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        if args.shots_dir is None or args.report is None:
            parser.error("--child requires --shots-dir and --report")
        return _run_child(args)
    return _run_parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
