"""Behavioural mixin extracted from SettingsDialog (settings_dialog.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

from .dialog_scaffold import WrappedLabel
from .endfield_widgets import ChamferButton as QPushButton
from .endfield_widgets import Hairline


class SettingsWidgetsMixin(QDialog):
    """Methods of SettingsDialog moved here unchanged (N-19 split)."""

    if TYPE_CHECKING:
        _current_section: Any
        _disk_usage_panel: Any
        _intro_label: Any
        _nav_buttons: dict[str, QPushButton]
        _page_title: Any
        _section_eyebrows: dict[str, QLabel]
        _section_frames: dict[str, QWidget]
        _t: Any

    def _new_label(self, parent: QWidget, object_name: str, *, text: str = "") -> QLabel:
        label = QLabel(parent)
        label.setObjectName(object_name)
        if text:
            label.setText(text)
        return label

    def _new_hint_label(self, parent: QWidget) -> WrappedLabel:
        """Capped, word-wrapped helper copy whose height follows its real width."""
        label = WrappedLabel("", parent)
        label.setObjectName("settingsHint")
        return label

    def _new_button(self, parent: QWidget, object_name: str, handler) -> QPushButton:
        button = QPushButton(parent)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def _new_section(
        self,
        parent: QWidget,
        title_attr: str,
        hint_attr: str | None,
        *,
        show_title: bool = True,
    ) -> tuple[QWidget, QVBoxLayout]:
        """Create a flat settings section.

        ``show_title=False`` keeps the title label on the dialog (retranslation
        still updates it) but leaves it out of the layout, used when the
        section title would repeat the page title directly above it.
        """
        section, layout = self._make_section(parent)
        title = self._new_label(section, "settingsSectionTitle")
        setattr(self, title_attr, title)
        if show_title:
            layout.addWidget(title)
        else:
            title.setVisible(False)
        if hint_attr is not None:
            hint = self._new_label(section, "settingsHint")
            hint.setWordWrap(True)
            layout.addWidget(hint)
            setattr(self, hint_attr, hint)
        return section, layout

    def _new_section_group(self, parent: QWidget, key: str, builders) -> QWidget:
        """One catalogue group: running head eyebrow plus flat sections."""
        frame = QWidget(parent)
        frame.setObjectName("settingsGroup")
        frame.setProperty("sectionKey", key)
        group_layout = QVBoxLayout(frame)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(0)
        eyebrow = self._new_label(frame, "eyebrow", text=self._t(f"settings.eyebrow.{key}"))
        group_layout.addWidget(eyebrow)
        self._section_eyebrows[key] = eyebrow
        group_layout.addSpacing(8)
        for index, builder in enumerate(builders):
            if index:
                group_layout.addSpacing(16)
                group_layout.addWidget(Hairline(frame))
                group_layout.addSpacing(16)
            group_layout.addWidget(builder(frame))
        return frame

    def _show_section(self, section: str) -> None:
        """Show exactly one catalogue group and scroll it to the top."""
        if section not in self._section_frames:
            return
        self._current_section = section
        for key, frame in self._section_frames.items():
            frame.setVisible(key == section)
        button = self._nav_buttons.get(section)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        self._page_title.setText(self._section_label(section))
        if section == "storage":
            self._disk_usage_panel.ensure_refreshed()
        # The old intro sentence is specific to the interface options.
        self._intro_label.setVisible(section == "interface")
        scroll = getattr(self, "_scroll", None)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(0)

    def _section_label(self, section: str) -> str:
        return self._t(f"settings.nav.{section}")

    def _make_section(self, parent: QWidget) -> tuple[QWidget, QVBoxLayout]:
        """A square, flat settings section (no cut-corner card, no fill)."""
        section = QWidget(parent)
        section.setObjectName("settingsSection")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(8)
        return section, section_layout
