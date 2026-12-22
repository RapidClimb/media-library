"""Full-text index entry: enable search, run incremental / rebuild, clear cache."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .dialog_base import ToolDialog
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield
from .endfield_widgets import ChamferButton
from .paint_kit import SPACE_SCALE as S

if TYPE_CHECKING:
    from ..app import AppContext

logger = logging.getLogger(__name__)


class FullTextIndexDialog(ToolDialog):
    """Small host-bound dialog for the rebuildable local full-text index."""

    def __init__(
        self,
        context: AppContext,
        host: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._host = host
        self._t = context.translator.tr
        self.setObjectName("fullTextIndexDialog")
        self.setWindowTitle(self._t("fulltext.index.title"))
        self.setModal(True)
        self.setMinimumSize(560, 400)
        self.resize(620, 440)
        self._build_ui()
        polish_endfield(self)
        signal = getattr(host, "text_index_changed", None)
        if signal is not None:
            signal.connect(self._refresh)
        self._refresh()
        self.fit_to_available_screen()

    def _button(self, object_name: str, handler, parent: QWidget) -> ChamferButton:
        button = ChamferButton(parent)
        button.setObjectName(object_name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: handler())
        return button

    def _build_ui(self) -> None:
        t = self._t
        outer = QVBoxLayout(self)
        outer.setContentsMargins(S["xl"], S["xl"], S["xl"], S["xl"])
        outer.setSpacing(S["sm"])
        self._toggle_button = self._button("secondaryButton", self._toggle_enabled, self)
        header = DialogHeader(
            self,
            eyebrow=t("fulltext.index.badge"),
            title=t("fulltext.index.title"),
            description=t("fulltext.index.description"),
            trailing=self._toggle_button,
        )
        header.add_to(outer)
        outer.addSpacing(S["sm"])

        self._state_label = QLabel("", self)
        self._state_label.setObjectName("metadataStatus")
        self._state_label.setWordWrap(True)
        outer.addWidget(self._state_label)
        outer.addSpacing(S["xs"])

        self._stats_label = QLabel("", self)
        self._stats_label.setObjectName("metadataStatus")
        self._stats_label.setWordWrap(True)
        outer.addWidget(self._stats_label)

        self._progress_label = QLabel("", self)
        self._progress_label.setObjectName("metadataProgressLabel")
        self._progress_label.setWordWrap(True)
        outer.addWidget(self._progress_label)
        self._progress_bar = QProgressBar(self)
        self._progress_bar.setObjectName("metadataProgress")
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(8)
        self._progress_bar.setRange(0, 1)
        self._progress_bar.setValue(0)
        outer.addWidget(self._progress_bar)
        outer.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(S["sm"])
        self._start_button = self._button(
            "primaryButton", lambda: self._host.start_text_index(force=False), self
        )
        self._start_button.setText(t("fulltext.index.start"))
        self._start_button.setToolTip(t("fulltext.index.start_tooltip"))
        actions.addWidget(self._start_button)
        self._rebuild_button = self._button(
            "secondaryButton", lambda: self._host.start_text_index(force=True), self
        )
        self._rebuild_button.setText(t("fulltext.index.rebuild"))
        self._rebuild_button.setToolTip(t("fulltext.index.rebuild_tooltip"))
        actions.addWidget(self._rebuild_button)
        self._clear_button = self._button("secondaryButton", self._clear_index, self)
        self._clear_button.setText(t("fulltext.index.clear"))
        actions.addWidget(self._clear_button)
        self._cancel_button = self._button(
            "secondaryButton", lambda: self._host.cancel_text_index(), self
        )
        self._cancel_button.setText(t("fulltext.cancel_index"))
        actions.addWidget(self._cancel_button)
        actions.addStretch(1)
        self._close_button = self._button("secondaryButton", self.accept, self)
        self._close_button.setText(t("fulltext.close"))
        actions.addWidget(self._close_button)
        outer.addLayout(actions)
        for button in (
            self._toggle_button,
            self._start_button,
            self._rebuild_button,
            self._clear_button,
            self._cancel_button,
            self._close_button,
        ):
            button.setAccessibleName(button.text())

    def _enabled(self) -> bool:
        try:
            return bool(self._host._settings.fulltext_search_enabled)
        except Exception:
            return False

    def _refresh(self) -> None:
        t = self._t
        enabled = self._enabled()
        active = bool(self._host.text_index_active())
        self._toggle_button.setText(
            t("fulltext.index.disable_button") if enabled else t("fulltext.index.enable_button")
        )
        self._toggle_button.setAccessibleName(self._toggle_button.text())
        state_text = t("fulltext.index.enabled") if enabled else t("fulltext.index.disabled")
        error = self._host.text_index_error()
        if not active and error:
            state_text = f"{state_text} │ {t('fulltext.index.status.failed')}"
        elif not active and self._host.text_index_was_cancelled():
            state_text = f"{state_text} │ {t('fulltext.index.status.cancelled')}"
        self._state_label.setText(state_text)
        try:
            stats = self._context.text_index.stats()
        except Exception:
            logger.exception("Could not read full-text index stats")
            stats = None
        if stats is None:
            self._stats_label.setText(t("fulltext.index.unavailable"))
        elif stats.indexed <= 0 and stats.chunks <= 0:
            self._stats_label.setText(t("fulltext.index.not_built"))
        else:
            self._stats_label.setText(
                t(
                    "fulltext.index.summary",
                    indexed=stats.indexed,
                    chunks=stats.chunks,
                    skipped=stats.skipped,
                )
            )
        self._progress_label.setVisible(active)
        self._progress_bar.setVisible(active)
        if active:
            done, total = self._host.text_index_progress() or (0, 0)
            if total > 0:
                self._progress_label.setText(t("fulltext.progress", done=done, total=total))
            else:
                self._progress_label.setText(t("fulltext.preparing"))
            self._progress_bar.setRange(0, max(1, total))
            self._progress_bar.setValue(min(max(0, done), max(1, total)))
        self._start_button.setEnabled(enabled and not active)
        self._rebuild_button.setEnabled(enabled and not active)
        self._clear_button.setEnabled(not active)
        self._cancel_button.setEnabled(active)

    def _toggle_enabled(self) -> None:
        self._host.set_fulltext_search_enabled(not self._enabled())
        self._refresh()

    def _clear_index(self) -> None:
        answer = QMessageBox.question(
            self,
            self._t("fulltext.index.clear_confirm_title"),
            self._t("fulltext.index.clear_confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._host.clear_text_index()
        self._refresh()


__all__ = ["FullTextIndexDialog"]
