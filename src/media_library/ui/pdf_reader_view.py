"""Read-only PDF view backed by PySide6 QtPdf / QtPdfWidgets.

The view deliberately exposes no editing, annotation or link navigation: left
clicks inside the page are swallowed, the document is only loaded from a local
path, and JavaScript is never executed by QtPdf.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QMargins, QPointF, Qt, QTimer, Signal
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .endfield_widgets import ChamferButton

PDF_ZOOM_PRESETS = ("fit_page", "fit_width", "100", "125", "150")
DEFAULT_PDF_ZOOM = "fit_page"
PDF_AVAILABLE = True


class PdfReaderView(QWidget):
    """Continuous-scroll read-only PDF canvas with compact page / zoom controls."""

    ready = Signal()
    error = Signal(str)
    page_changed = Signal(int, int)
    view_changed = Signal()

    def __init__(self, tr: Callable[..., str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._path: Path | None = None
        self._document = QPdfDocument(self)
        self._document.statusChanged.connect(self._on_status_changed)
        self._document.passwordRequired.connect(self._on_password_required)
        self._ready = False
        self._announced_ready = False
        self._password_required = False
        self._error_text: str | None = None
        self._zoom_key = DEFAULT_PDF_ZOOM
        self._restore_pending = False
        self._restore_page = 0
        self._restore_ratio = 0.0
        self._restore_attempts = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._controls = QWidget(self)
        controls_bar = QHBoxLayout(self._controls)
        controls_bar.setContentsMargins(0, 0, 0, 0)
        controls_bar.setSpacing(8)
        self._prev_button = self._button(self._tr("reader.prev_page"), self._controls)
        self._prev_button.clicked.connect(lambda: self.go_to_page(self.current_page - 1))
        self._page_label = QLabel(self._controls)
        self._page_label.setObjectName("readerProgress")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setMinimumWidth(110)
        self._page_label.setAccessibleName(self._tr("reader.progress_accessible"))
        self._next_button = self._button(self._tr("reader.next_page"), self._controls)
        self._next_button.clicked.connect(lambda: self.go_to_page(self.current_page + 1))
        self._zoom_combo = QComboBox(self._controls)
        self._zoom_combo.setAccessibleName(self._tr("reader.pdf.zoom_accessible"))
        self._zoom_combo.setToolTip(self._tr("reader.pdf.zoom_accessible"))
        for key in PDF_ZOOM_PRESETS:
            self._zoom_combo.addItem(self._tr(f"reader.pdf.zoom.{key}"), key)
        self._zoom_combo.currentIndexChanged.connect(self._on_zoom_selected)
        controls_bar.addWidget(self._prev_button)
        controls_bar.addWidget(self._page_label)
        controls_bar.addWidget(self._next_button)
        controls_bar.addStretch(1)
        controls_bar.addWidget(self._zoom_combo)
        layout.addWidget(self._controls)

        self._stack = QStackedWidget(self)
        self._view = QPdfView(self._stack)
        self._view.setObjectName("readerPdfView")
        self._view.setPageMode(QPdfView.PageMode.MultiPage)
        self._view.setPageSpacing(8)
        self._view.setDocumentMargins(QMargins(0, 0, 0, 0))
        self._view.setDocument(self._document)
        self._view.setAccessibleName(self._tr("reader.pdf.accessible"))
        self._view.viewport().installEventFilter(self)
        self._view.pageNavigator().currentPageChanged.connect(self._on_current_page_changed)
        self._view.verticalScrollBar().valueChanged.connect(self._on_view_changed)
        self._message_label = QLabel(self._stack)
        self._message_label.setObjectName("readerMessage")
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message_label.setWordWrap(True)
        self._message_label.setMinimumSize(420, 320)
        self._stack.addWidget(self._view)
        self._stack.addWidget(self._message_label)
        layout.addWidget(self._stack, 1)

        self._controls.hide()
        self._stack.setCurrentWidget(self._message_label)
        self._message_label.setText("")

    # ------------------------------------------------------------------ public state
    @property
    def document(self) -> QPdfDocument:
        return self._document

    @property
    def view(self) -> QPdfView:
        return self._view

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def page_count(self) -> int:
        if not self._ready:
            return 0
        return max(0, int(self._document.pageCount()))

    @property
    def current_page(self) -> int:
        if not self._ready or self.page_count <= 0:
            return 0
        page = int(self._view.pageNavigator().currentPage())
        return max(0, min(page, self.page_count - 1))

    @property
    def scroll_ratio(self) -> float:
        bar = self._view.verticalScrollBar()
        maximum = bar.maximum()
        if maximum <= 0:
            return 0.0
        return max(0.0, min(1.0, bar.value() / maximum))

    @property
    def zoom_key(self) -> str:
        return self._zoom_key

    @property
    def error_text(self) -> str | None:
        return self._error_text

    @property
    def progress_percent(self) -> float:
        total = self.page_count
        if total <= 0:
            return 0.0
        return min(100.0, max(0.0, (self.current_page + 1) / total * 100.0))

    # ------------------------------------------------------------------ opening
    def open_path(self, path: Path | str) -> None:
        self._path = Path(path)
        self._ready = False
        self._announced_ready = False
        self._password_required = False
        self._error_text = None
        self._restore_pending = False
        self._controls.hide()
        self._message_label.setText(self._tr("reader.pdf.loading"))
        self._stack.setCurrentWidget(self._message_label)
        self._document.close()
        self._document.load(str(self._path))
        QTimer.singleShot(0, self._apply_status)

    def restore_position(self, page: int, scroll_ratio: float) -> None:
        self._restore_page = max(0, min(int(page), max(0, self.page_count - 1)))
        try:
            ratio = float(scroll_ratio)
        except (TypeError, ValueError):
            ratio = 0.0
        self._restore_ratio = max(0.0, min(1.0, ratio))
        self._restore_pending = True
        self._restore_attempts = 0
        QTimer.singleShot(0, self._apply_restore)

    # ------------------------------------------------------------------ actions
    def go_to_page(self, page: int) -> None:
        if not self._ready or self.page_count <= 0:
            return
        target = max(0, min(int(page), self.page_count - 1))
        self._view.pageNavigator().jump(target, QPointF(0.0, 0.0))
        self._update_page_controls()

    def set_zoom_preset(self, key: str) -> None:
        if key not in PDF_ZOOM_PRESETS:
            return
        self._zoom_key = key
        if key == "fit_page":
            self._view.setZoomMode(QPdfView.ZoomMode.FitInView)
        elif key == "fit_width":
            self._view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        else:
            self._view.setZoomMode(QPdfView.ZoomMode.Custom)
            self._view.setZoomFactor(int(key) / 100.0)
        index = self._zoom_combo.findData(key)
        if index >= 0 and self._zoom_combo.currentIndex() != index:
            self._zoom_combo.blockSignals(True)
            self._zoom_combo.setCurrentIndex(index)
            self._zoom_combo.blockSignals(False)
        if self._ready:
            self.view_changed.emit()

    # ------------------------------------------------------------------ internals
    def _button(self, text: str, parent: QWidget) -> ChamferButton:
        button = ChamferButton(text, parent)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.setDefault(False)
        return button

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self._view.viewport() and event.type() in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
        ):
            if event.button() == Qt.MouseButton.LeftButton:
                # Links and annotations must never trigger navigation or forms.
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._restore_pending:
            self._apply_restore()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._restore_pending:
            self._apply_restore()

    def _on_status_changed(self, _status: object) -> None:
        self._apply_status()

    def _on_password_required(self) -> None:
        self._password_required = True
        self._set_error(self._tr("reader.pdf.error_encrypted"))

    def _apply_status(self) -> None:
        status = self._document.status()
        if status == QPdfDocument.Status.Ready:
            if self._document.pageCount() <= 0:
                self._set_error(self._tr("reader.pdf.error_corrupt"))
                return
            if self._ready:
                return
            self._ready = True
            self._error_text = None
            self._controls.show()
            self._stack.setCurrentWidget(self._view)
            self.set_zoom_preset(self._zoom_key)
            self._update_page_controls()
            if not self._announced_ready:
                self._announced_ready = True
                self.ready.emit()
        elif status == QPdfDocument.Status.Error:
            if self._password_required:
                self._set_error(self._tr("reader.pdf.error_encrypted"))
            elif not self._ready:
                self._set_error(self._tr("reader.pdf.error_corrupt"))
        elif status == QPdfDocument.Status.Loading and not self._ready:
            self._message_label.setText(self._tr("reader.pdf.loading"))

    def _set_error(self, detail: str) -> None:
        if not self._ready and self._error_text == detail:
            return
        self._ready = False
        self._error_text = detail
        self._controls.hide()
        self._message_label.setText(self._tr("reader.pdf.error_message", detail=detail))
        self._stack.setCurrentWidget(self._message_label)
        self.error.emit(detail)

    def _on_current_page_changed(self, _page: int) -> None:
        self._update_page_controls()
        if self._ready:
            self.page_changed.emit(self.current_page, self.page_count)

    def _on_zoom_selected(self, index: int) -> None:
        if index < 0:
            return
        key = self._zoom_combo.itemData(index)
        if isinstance(key, str) and key != self._zoom_key:
            self.set_zoom_preset(key)

    def _on_view_changed(self, _value: int) -> None:
        if self._ready:
            self.view_changed.emit()

    def _update_page_controls(self) -> None:
        count = self.page_count
        if count <= 0:
            self._page_label.setText(self._tr("reader.page_counter", index=0, total=0))
            self._prev_button.setEnabled(False)
            self._next_button.setEnabled(False)
            return
        page = self.current_page
        self._page_label.setText(self._tr("reader.page_counter", index=page + 1, total=count))
        self._prev_button.setEnabled(page > 0)
        self._next_button.setEnabled(page < count - 1)

    def _apply_restore(self) -> None:
        if not self._ready or not self._restore_pending:
            return
        navigator = self._view.pageNavigator()
        navigator.jump(self._restore_page, QPointF(0.0, 0.0))
        self._restore_attempts = 0
        QTimer.singleShot(0, self._apply_restore_scroll)

    def _apply_restore_scroll(self) -> None:
        if not self._ready or not self._restore_pending:
            return
        bar = self._view.verticalScrollBar()
        maximum = bar.maximum()
        if maximum <= 0 and self._restore_attempts < 6:
            self._restore_attempts += 1
            QTimer.singleShot(20, self._apply_restore_scroll)
            return
        bar.setValue(round(self._restore_ratio * maximum))
        self._restore_pending = False
        self._update_page_controls()
