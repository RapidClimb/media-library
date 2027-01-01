"""PDF view adapter for the in-app reader.

Mixin extracted from :mod:`media_library.ui.reader_dialog`; the QtPdf widget
itself lives in :mod:`media_library.ui.pdf_reader_view`.
"""

from __future__ import annotations

from ..reader import pdf_locator
from .pdf_reader_view import PDF_AVAILABLE
from .reader_view_base import ReaderViewMixinBase, coerce_index, coerce_ratio


class ReaderPdfViewMixin(ReaderViewMixinBase):
    """PDF open / restore / progress hooks behind ``PdfReaderView``."""

    def _setup_pdf(self) -> None:
        if not PDF_AVAILABLE or self._pdf_view is None:
            self._show_error(self._t("reader.pdf.error_corrupt"))
            return
        saved = self._parse_saved_position()
        page = 0
        ratio = 0.0
        if saved is not None and saved.get("kind") == "pdf":
            page = coerce_index(saved.get("page"))
            parsed_ratio = coerce_ratio(saved.get("ratio"))
            ratio = 0.0 if parsed_ratio is None else parsed_ratio
        self._pdf_pending_page = page
        self._pdf_pending_ratio = ratio
        self._message_kind = None
        self._text_settings.hide()
        self._text_controls.hide()
        self._comic_controls.hide()
        self._toc_button.hide()
        self._set_toc_visible(False)
        self._enable_comic_shortcuts(False)
        self._stack.setCurrentWidget(self._pdf_view)
        self._pdf_view.open_path(self._path)

    def _on_pdf_ready(self) -> None:
        if self._pdf_view is None:
            return
        self._pdf_ready = True
        self._message_kind = None
        self._pdf_view.restore_position(self._pdf_pending_page, self._pdf_pending_ratio)
        self._update_progress()

    def _on_pdf_error(self, detail: str) -> None:
        self._pdf_ready = False
        self._show_error(detail)

    def _on_pdf_page_changed(self, _page: int, _total: int) -> None:
        self._update_progress()

    def _save_pdf_position(self) -> None:
        if self._pdf_view is None or not self._pdf_ready:
            return
        page = self._pdf_view.current_page
        ratio = self._pdf_view.scroll_ratio
        percent = self._pdf_view.progress_percent
        self._progress_percent = percent
        self._persist(pdf_locator(page, ratio), percent)
