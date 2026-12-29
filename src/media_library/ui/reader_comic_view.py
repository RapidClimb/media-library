"""Comic page view, overlays and async page decoding for the reader.

Mixin plus the worker runtime classes extracted from
:mod:`media_library.ui.reader_dialog`.  N-02 adds RTL reading, single /
double / manga spreads, fit height / width / original and a lazy Webtoon
scroll view; spread pairing and fit arithmetic live in
:mod:`media_library.comic_layout`.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRunnable, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..comic_layout import (
    COMIC_DIRECTIONS,
    COMIC_FITS,
    COMIC_LAYOUTS,
    build_comic_spreads,
    comic_spread_index,
    fit_comic_size,
    normalize_comic_choice,
    visual_page_order,
)
from ..errors import sanitize_error_detail
from ..reader import ReaderError, comic_locator
from .endfield import token_color
from .endfield_menu import EndfieldMenu
from .paint_kit import ui_font, widget_token
from .reader_comic_profile import ReaderComicProfileMixin
from .reader_comic_webtoon import ComicWebtoonView
from .reader_comic_webtoon_view import ReaderComicWebtoonMixin
from .reader_view_base import coerce_index

logger = logging.getLogger(__name__)


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def read_comic_page(path: Path, name: str) -> bytes:
    """Return the worker-sanitised lossless PNG page (kept as a test patch seam)."""
    from ..media_parse import read_comic_page_isolated

    return read_comic_page_isolated(path, name)


def probe_comic_page_sizes(
    path: Path, pages: tuple[str, ...] | list[str]
) -> tuple[tuple[int, int] | None, ...]:
    """Probe comic page sizes in the W1 worker (kept as a test patch seam)."""
    from ..media_parse import probe_comic_pages_isolated

    return probe_comic_pages_isolated(path, pages).sizes


class _ComicPageLabel(QLabel):
    """Page label adding a 1 px ``rule`` frame without touching pixmap pixels.

    Loading / error states have a null pixmap and therefore draw no border.
    """

    def paintEvent(self, event) -> None:  # Qt override
        super().paintEvent(event)
        pm = self.pixmap()
        if pm is None or pm.isNull():
            return
        rect = self.contentsRect()
        pm_w, pm_h = pm.width(), pm.height()
        align = self.alignment()
        if align & Qt.AlignmentFlag.AlignHCenter:
            x = rect.left() + (rect.width() - pm_w) // 2
        elif align & Qt.AlignmentFlag.AlignRight:
            x = rect.right() - pm_w + 1
        else:
            x = rect.left()
        if align & Qt.AlignmentFlag.AlignVCenter:
            y = rect.top() + (rect.height() - pm_h) // 2
        elif align & Qt.AlignmentFlag.AlignBottom:
            y = rect.bottom() - pm_h + 1
        else:
            y = rect.top()
        painter = QPainter(self)
        painter.setPen(QPen(widget_token(self, "rule"), 1))
        painter.drawRect(x, y, pm_w - 1, pm_h - 1)
        painter.end()


class _DecodeToken:
    """Cancellation flag shared between the GUI and a decode worker."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


class _ComicDecodeBridge(QObject):
    """Queues worker results back onto the GUI thread."""

    finished = Signal(object)


def _compose_spread_images(images: list[QImage]) -> QImage:
    """Compose page images left-to-right at a shared pixel height."""
    if not images:
        return QImage()
    if len(images) == 1:
        return images[0]
    target_height = max(1, max(image.height() for image in images))
    widths = [
        max(1, round(image.width() * target_height / max(1, image.height()))) for image in images
    ]
    canvas = QImage(max(1, sum(widths)), target_height, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(QColor(0, 0, 0, 0))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    x = 0
    try:
        for image, width in zip(images, widths, strict=True):
            if (image.width(), image.height()) != (width, target_height):
                scaled = image.scaled(
                    QSize(width, target_height),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            else:
                scaled = image
            painter.drawImage(x, 0, scaled)
            x += width
    finally:
        painter.end()
    return canvas


class _ComicDecodeTask(QRunnable):
    """Decode / scale a comic page, a spread, or a Webtoon page off-thread."""

    def __init__(
        self,
        *,
        kind: str,
        generation: int,
        page_index: int,
        target: QSize,
        token: _DecodeToken,
        bridge: _ComicDecodeBridge,
        path: Path | None = None,
        page_name: str = "",
        page_names: tuple[str, ...] = (),
        page_indices: tuple[int, ...] = (),
        fit_mode: str = "exact",
        viewport: QSize | None = None,
        source_image: QImage | None = None,
    ) -> None:
        super().__init__()
        self._kind = kind
        self._generation = generation
        self._page_index = page_index
        self._target = QSize(target)
        self._token = token
        self._bridge = bridge
        self._path = path
        if page_names:
            self._page_names = tuple(page_names)
        elif page_name:
            self._page_names = (page_name,)
        else:
            self._page_names = ()
        self._page_indices = tuple(page_indices) or (page_index,)
        self._fit_mode = fit_mode
        self._viewport = QSize(viewport) if viewport is not None else QSize()
        self._source_image = source_image

    def run(self) -> None:  # QRunnable override
        original: QImage | None = None
        image: QImage | None = None
        failed_name = ""
        payload: tuple[str, int, int, QSize, QImage | None, QImage | None, str, str]
        try:
            if self._token.cancelled:
                return
            if self._kind in ("load", "webtoon"):
                if self._path is None:
                    raise ReaderError("missing comic path")
                decoded: list[QImage] = []
                for name in self._page_names:
                    failed_name = name
                    data = read_comic_page(self._path, name)
                    if self._token.cancelled:
                        return
                    # Only Qt-decode the clean PNG re-encoded by the isolated
                    # worker; raw archive member bytes never reach QImage.
                    if not data.startswith(_PNG_SIGNATURE):
                        raise ReaderError(f"invalid comic page payload for {name}")
                    page = QImage.fromData(data)
                    if page.isNull():
                        raise ReaderError(f"invalid image data for {name}")
                    decoded.append(page)
                if not decoded:
                    raise ReaderError("no comic pages requested")
                original = decoded[0] if len(decoded) == 1 else _compose_spread_images(decoded)
                image = original
            else:
                source_image = self._source_image
                if source_image is None or source_image.isNull():
                    raise ReaderError("no decoded comic page to scale")
                image = source_image
            if self._token.cancelled or image is None:
                return
            if self._fit_mode == "exact":
                target = self._target
                if target.width() > 1 and target.height() > 1:
                    scaled = image.scaled(
                        target,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                else:
                    scaled = image
                payload_target = target
            else:
                viewport = self._viewport
                width, height = fit_comic_size(
                    image.width(),
                    image.height(),
                    viewport.width(),
                    viewport.height(),
                    self._fit_mode,
                )
                payload_target = viewport
                if (width, height) == (image.width(), image.height()):
                    scaled = image
                elif width > 1 and height > 1:
                    scaled = image.scaled(
                        QSize(width, height),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                else:
                    scaled = image
            if self._token.cancelled:
                return
            payload = (
                self._kind,
                self._generation,
                self._page_index,
                payload_target,
                scaled,
                original,
                "",
                failed_name,
            )
        except Exception as exc:  # reported to the page UI
            if self._token.cancelled:
                return
            payload = (
                self._kind,
                self._generation,
                self._page_index,
                self._target,
                None,
                original,
                sanitize_error_detail(str(exc)) or type(exc).__name__,
                failed_name,
            )
        if self._token.cancelled:
            return
        try:
            self._bridge.finished.emit(payload)
        except RuntimeError:
            pass


class _OverlayBar(QWidget):
    """Header / control strip that paints a command surface while floating."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.overlay = False

    def set_overlay(self, overlay: bool) -> None:
        self.overlay = bool(overlay)
        self.update()

    def paintEvent(self, event) -> None:  # Qt override
        if self.overlay:
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(token_color("panel")))
            painter.setPen(QPen(QColor(token_color("rule")), 1.0))
            painter.drawLine(0, 0, self.width(), 0)
            painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        super().paintEvent(event)


class ReaderComicViewMixin(ReaderComicProfileMixin, ReaderComicWebtoonMixin):
    """Comic page canvas, immersive overlays and page navigation."""

    WEBTOON_CACHE_LIMIT = 8
    # Dual cache budget (page count + decoded byte size), mirroring image_viewer's
    # CACHE_BYTE_LIMIT approach: sum(sizeInBytes) never exceeds this budget.
    WEBTOON_CACHE_BYTE_LIMIT = 128 * 1024 * 1024

    def _build_comic_page(self) -> None:
        t = self._t
        self._comic_page = QWidget(self._stack)
        self._comic_page.setMouseTracking(True)
        self._comic_page.installEventFilter(self)
        comic_layout = QVBoxLayout(self._comic_page)
        comic_layout.setContentsMargins(0, 0, 0, 0)
        self._comic_scroll = QScrollArea(self._comic_page)
        self._comic_scroll.setObjectName("readerPageScroll")
        self._comic_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._comic_scroll.setWidgetResizable(False)
        self._comic_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._comic_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._comic_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._page_label = _ComicPageLabel(self._comic_scroll)
        self._page_label.setObjectName("readerPage")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setWordWrap(True)
        self._page_label.setMouseTracking(True)
        self._page_label.setMinimumSize(1, 1)
        self._page_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._page_label.setAccessibleName(t("reader.page_accessible"))
        # The label gets its final geometry only after the dialog is laid
        # out / shown, so rescale whenever the label or viewport resizes.
        self._page_label.installEventFilter(self)
        self._comic_scroll.setWidget(self._page_label)
        self._comic_scroll.viewport().installEventFilter(self)
        comic_layout.addWidget(self._comic_scroll)
        self._stack.addWidget(self._comic_page)

        self._comic_webtoon_view = ComicWebtoonView(self._stack)
        self._comic_webtoon_view.pageRequested.connect(self._on_webtoon_page_requested)
        self._comic_webtoon_view.anchorChanged.connect(self._on_webtoon_anchor_changed)
        self._comic_webtoon_view.userScrolled.connect(self._on_webtoon_user_scrolled)
        self._comic_webtoon_view.viewWidthChanged.connect(self._on_webtoon_view_width_changed)
        self._comic_webtoon_view.viewport().installEventFilter(self)
        self._comic_webtoon_view.canvas.installEventFilter(self)
        self._comic_webtoon_view.hide()
        self._stack.addWidget(self._comic_webtoon_view)

        self._comic_webtoon_save_timer = QTimer(self)
        self._comic_webtoon_save_timer.setSingleShot(True)
        self._comic_webtoon_save_timer.setInterval(400)
        self._comic_webtoon_save_timer.timeout.connect(self._save_position)

    def _install_comic_shortcuts(self) -> None:
        bindings: list[tuple[str, object]] = [
            ("Left", lambda: self._comic_arrow(-1)),
            ("PgUp", lambda: self._go_page(-1)),
            ("Right", lambda: self._comic_arrow(1)),
            ("PgDown", lambda: self._go_page(1)),
            ("Home", lambda: self._go_page_to(0)),
            ("End", lambda: self._go_page_to(len(self._content.pages) - 1 if self._content else 0)),
        ]
        self._comic_shortcuts: list[QShortcut] = []
        for sequence, slot in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.setEnabled(False)
            shortcut.activated.connect(slot)
            self._comic_shortcuts.append(shortcut)

    def _enable_comic_shortcuts(self, enabled: bool) -> None:
        for shortcut in self._comic_shortcuts:
            shortcut.setEnabled(enabled)

    def _comic_arrow(self, base: int) -> None:
        self._go_page(-base if self._comic_direction == "rtl" else base)

    # ------------------------------------------------------------------ loading

    def _setup_comic(
        self,
        saved: dict[str, object] | None,
        page_sizes: tuple[tuple[int, int] | None, ...] | None = None,
    ) -> None:
        content = self._content
        if content is None or not content.pages:
            self._show_message(self._t("reader.empty"), kind="empty")
            return
        page_index = 0
        if saved is not None and saved.get("kind") == "comic":
            page_index = min(coerce_index(saved.get("index")), len(content.pages) - 1)
        self._page_index = page_index
        if page_sizes is None:
            page_sizes = probe_comic_page_sizes(self._path, content.pages)
        self._comic_page_sizes = tuple(page_sizes)
        self._comic_webtoon_cache: OrderedDict[int, QImage] = OrderedDict()
        self._comic_webtoon_pending: dict[int, _DecodeToken] = {}
        self._comic_webtoon_failed: set[int] = set()
        self._comic_webtoon_generation = 0
        self._comic_webtoon_anchor = page_index
        self._comic_webtoon_page_sizes: list[QSize] = []
        self._comic_webtoon_layout_ready = False
        self._comic_webtoon_restore_anchor: int | None = None
        self._comic_webtoon_restore_ratio: float | None = None
        self._comic_pending_webtoon_ratio: float | None = None
        self._comic_webtoon_last_config: tuple[int, int, str] | None = None
        if saved is not None and saved.get("kind") == "comic":
            raw_ratio = saved.get("scroll_ratio")
            if (
                isinstance(raw_ratio, (int, float))
                and not isinstance(raw_ratio, bool)
                and raw_ratio == raw_ratio
            ):
                self._comic_pending_webtoon_ratio = max(0.0, min(1.0, float(raw_ratio)))
        self._message_kind = None
        self._title_label.setObjectName("readerComicTitle")
        self._title_label.setFont(ui_font(18, 800))
        self._text_settings.hide()
        self._text_controls.hide()
        self._toc_button.hide()
        self._set_toc_visible(False)
        self._immersive_button.blockSignals(True)
        self._immersive_button.setChecked(self._comic_immersive)
        self._immersive_button.blockSignals(False)
        self._rebuild_comic_spreads(preserve_page=page_index)
        self._update_comic_hint()
        self._apply_comic_layout_mode()
        self._enable_comic_shortcuts(True)
        if self._comic_webtoon:
            self._enter_webtoon(
                restore_anchor=self._page_index,
                ratio=self._comic_pending_webtoon_ratio,
            )
            self._comic_pending_webtoon_ratio = None
        else:
            self._stack.setCurrentWidget(self._comic_page)
            self._load_comic_page()
        QTimer.singleShot(0, self._after_comic_layout_changed)

    def _rebuild_comic_spreads(self, *, preserve_page: int | None = None) -> None:
        content = self._content
        if content is None:
            self._comic_spreads = ()
            self._comic_group = ()
            return
        anchor = self._page_index if preserve_page is None else preserve_page
        anchor = max(0, min(int(anchor), max(0, len(content.pages) - 1)))
        self._comic_spreads = build_comic_spreads(
            len(content.pages), self._comic_page_sizes, self._comic_layout
        )
        spread_index = comic_spread_index(self._comic_spreads, anchor)
        self._comic_spread_index = spread_index
        self._comic_group = self._comic_spreads[spread_index] if self._comic_spreads else (anchor,)
        self._page_index = self._comic_group[0] if self._comic_group else anchor

    # ------------------------------------------------------------------ comic layout / overlays

    def _apply_comic_layout_mode(self, immersive: bool | None = None) -> None:
        if not self.is_comic or self._message_kind is not None:
            return
        mode = self._comic_immersive if immersive is None else bool(immersive)
        self._update_comic_hint()
        layout = self._root_layout
        margin = self.COMIC_EDGE_MARGIN
        layout.setContentsMargins(margin, margin, margin, margin)
        self._badge_label.hide()
        self._text_settings.hide()
        self._text_controls.hide()
        self._toc_panel.hide()
        if mode:
            if layout.indexOf(self._header_widget) != -1:
                layout.removeWidget(self._header_widget)
            if layout.indexOf(self._comic_controls) != -1:
                layout.removeWidget(self._comic_controls)
            self._header_widget.setParent(self._root)
            self._comic_controls.setParent(self._root)
            self._header_widget.set_overlay(True)
            self._comic_controls.set_overlay(True)
            self._comic_hint_label.hide()
            self._header_spacer.changeSize(
                1, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
            )
            self._stack_spacer.changeSize(
                1, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
            )
            self._show_comic_overlays()
        else:
            self._comic_overlay_timer.stop()
            self._header_widget.set_overlay(False)
            self._comic_controls.set_overlay(False)
            self._update_comic_hint_visibility(immersive=mode)
            self._header_spacer.changeSize(
                1,
                self.COMIC_HEADER_GAP,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Fixed,
            )
            self._stack_spacer.changeSize(
                1,
                self.COMIC_STACK_GAP,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Fixed,
            )
            if layout.indexOf(self._header_widget) == -1:
                layout.insertWidget(0, self._header_widget)
            # Dock standard-mode controls below the canvas: [_stack (stretch 1),
            # _stack_spacer (gap), _comic_controls].  Re-appending in a fixed
            # order is idempotent and normalizes the initial build order (where
            # controls were originally added above _stack) on both entry paths.
            layout.removeWidget(self._stack)
            if layout.indexOf(self._stack_spacer) != -1:
                layout.removeItem(self._stack_spacer)
            if layout.indexOf(self._comic_controls) != -1:
                layout.removeWidget(self._comic_controls)
            layout.addWidget(self._stack, 1)
            layout.addItem(self._stack_spacer)
            layout.addWidget(self._comic_controls)
            self._header_widget.show()
            self._comic_controls.show()
        layout.invalidate()
        layout.activate()
        self._position_comic_overlays()
        QTimer.singleShot(0, self._after_comic_layout_changed)

    def _after_comic_layout_changed(self) -> None:
        # Normal loaded comic state has _message_kind is None (non-None means a
        # loading/error/empty message page).  Run the deferred layout refresh
        # after _apply_comic_layout_mode settles _stack geometry.
        if not self.is_comic or self._message_kind is not None:
            return
        self._root_layout.invalidate()
        self._root_layout.activate()
        self._update_comic_hint_visibility()
        self._position_comic_overlays()
        if self._comic_webtoon:
            self._configure_webtoon_layout(preserve_ratio=True)
        else:
            self._rescale_page()

    def _update_comic_hint_visibility(self, immersive: bool | None = None) -> None:
        if not self.is_comic:
            return
        from .paint_kit import text_width
        from .reader_comic_options import comic_hint_display_mode

        hint = self._comic_hint_label
        immersive_now = self._comic_immersive if immersive is None else immersive
        bar_widget = getattr(self, "_comic_controls", None)
        bar = bar_widget.layout() if bar_widget is not None else None
        if immersive_now or self._message_kind is not None:
            hint.hide()
            return
        if bar is None or bar_widget is None or bar_widget.width() <= 0:
            hint.setVisible(True)
            return

        root_layout = getattr(self, "_root_layout", None)
        if root_layout is not None:
            root_layout.activate()
        full_text = hint.text()
        full_w = text_width(full_text, hint.font())
        fixed_width = 0
        non_hint_slots = 0
        for index in range(bar.count()):
            item = bar.itemAt(index)
            if item is None or item.widget() is hint:
                continue
            non_hint_slots += 1
            widget = item.widget()
            if widget is not None and not widget.isHidden():
                fixed_width += max(widget.minimumWidth(), widget.sizeHint().width())
        left_margin, _, right_margin, _ = bar.getContentsMargins()
        available = (
            bar_widget.contentsRect().width()
            - left_margin
            - right_margin
            - fixed_width
            - bar.spacing() * non_hint_slots
        )
        mode = comic_hint_display_mode(available, full_w)
        hint.setToolTip(full_text)
        hint.setAccessibleDescription(full_text)
        hint.setVisible(mode != "hide")
        bar.activate()

    def _position_comic_overlays(self) -> None:
        if not self.is_comic or not self._comic_immersive:
            return
        root = getattr(self, "_root", None)
        if root is None or root.width() <= 0 or root.height() <= 0:
            return
        margin = self.COMIC_EDGE_MARGIN
        width = max(1, root.width() - 2 * margin)
        header_height = max(32, self._header_widget.sizeHint().height())
        controls_height = max(32, self._comic_controls.sizeHint().height())
        self._header_widget.setGeometry(margin, margin, width, header_height)
        self._comic_controls.setGeometry(
            margin,
            max(margin, root.height() - margin - controls_height),
            width,
            controls_height,
        )
        self._header_widget.raise_()
        self._comic_controls.raise_()

    def _show_comic_overlays(self) -> None:
        if not self.is_comic or self._message_kind is not None:
            return
        if not self._comic_immersive:
            self._header_widget.show()
            self._comic_controls.show()
            self._comic_overlay_timer.stop()
            return
        self._header_widget.show()
        self._comic_controls.show()
        self._position_comic_overlays()
        self._comic_overlay_timer.start()

    def _hide_comic_overlays(self) -> None:
        if not self._comic_immersive:
            return
        self._comic_overlay_timer.stop()
        self._header_widget.hide()
        self._comic_controls.hide()

    def _on_comic_immersive_toggled(self, checked: bool, *, persist: bool = True) -> None:
        self._comic_immersive = bool(checked)
        if self.is_comic and self._message_kind is None:
            self._apply_comic_layout_mode()
        if persist:
            self._persist_comic_preference("immersive", self._comic_immersive)

    # ------------------------------------------------------------------ options menu

    def _update_comic_hint(self) -> None:
        if self._comic_webtoon:
            key = "reader.hint_webtoon"
        elif self._comic_direction == "rtl":
            key = "reader.hint_rtl"
        else:
            key = "reader.hint"
        self._comic_hint_label.setText(self._t(key))
        self._update_comic_hint_visibility()

    def _build_comic_options_menu(self) -> EndfieldMenu:
        from .reader_comic_options import build_comic_options_menu

        return build_comic_options_menu(self)

    def _show_comic_options_menu(self) -> None:
        if not self.is_comic or self._message_kind is not None:
            return
        self._show_comic_overlays()
        menu = self._build_comic_options_menu()
        button = self._comic_options_button
        menu.exec(button.mapToGlobal(QPoint(0, button.height())))

    def _set_comic_direction(self, value: str, *, persist: bool = True) -> None:
        choice = normalize_comic_choice(value, COMIC_DIRECTIONS, self._comic_direction)
        if choice == self._comic_direction:
            return
        self._comic_direction = choice
        self._update_comic_hint()
        if persist:
            self._persist_comic_preference("direction", choice)
        if not self.is_comic or self._message_kind is not None or self._comic_webtoon:
            return
        self._load_comic_page()

    def _set_comic_layout(self, value: str, *, persist: bool = True) -> None:
        choice = normalize_comic_choice(value, COMIC_LAYOUTS, self._comic_layout)
        if choice == self._comic_layout:
            return
        self._comic_layout = choice
        if persist:
            self._persist_comic_preference("layout", choice)
        if not self.is_comic or self._message_kind is not None or self._comic_webtoon:
            return
        self._rebuild_comic_spreads(preserve_page=self._page_index)
        self._load_comic_page()

    def _set_comic_fit(self, value: str, *, persist: bool = True) -> None:
        choice = normalize_comic_choice(value, COMIC_FITS, self._comic_fit)
        if choice == self._comic_fit:
            return
        self._comic_fit = choice
        if persist:
            self._persist_comic_preference("fit", choice)
        if not self.is_comic or self._message_kind is not None:
            return
        if self._comic_webtoon:
            anchor = self._comic_webtoon_anchor
            self._enter_webtoon(restore_anchor=anchor)
            return
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
            self._comic_scale_token = None
        self._comic_scale_target = None
        self._comic_scale_generation += 1
        self._scaled_target = None
        self._rescale_page()

    # ------------------------------------------------------------------ decode lifecycle

    def _cancel_comic_paged_decode(self) -> None:
        self._comic_generation += 1
        if self._comic_page_token is not None:
            self._comic_page_token.cancel()
            self._comic_page_token = None
        self._comic_scale_generation += 1
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
            self._comic_scale_token = None
        self._comic_scale_target = None

    def _cancel_comic_decode(self) -> None:
        self._cancel_comic_paged_decode()
        self._cancel_comic_webtoon_decode()

    def _paged_viewport_size(self) -> QSize:
        scroll = getattr(self, "_comic_scroll", None)
        if scroll is not None:
            viewport = scroll.viewport().size()
            if viewport.width() > 1 and viewport.height() > 1:
                return QSize(viewport)
        stack = getattr(self, "_stack", None)
        if stack is not None:
            size = stack.size()
            if size.width() > 1 and size.height() > 1:
                return QSize(size)
        return QSize(640, 480)

    def _load_comic_page(self) -> None:
        content = self._content
        if content is None or not content.pages:
            return
        index = max(0, min(self._page_index, len(content.pages) - 1))
        self._page_index = index
        if not self._comic_spreads:
            self._rebuild_comic_spreads(preserve_page=index)
        spread_index = comic_spread_index(self._comic_spreads, index)
        self._comic_spread_index = spread_index
        group = self._comic_spreads[spread_index] if self._comic_spreads else (index,)
        self._comic_group = group
        self._page_index = group[0]
        visual = visual_page_order(group, self._comic_direction)
        page_names = tuple(content.pages[position] for position in visual)
        self._comic_generation += 1
        generation = self._comic_generation
        if self._comic_page_token is not None:
            self._comic_page_token.cancel()
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
        self._comic_scale_generation += 1
        self._comic_scale_token = None
        self._comic_scale_target = None
        self._page_pixmap = None
        self._page_image = None
        self._page_load_error = None
        self._scaled_target = None
        viewport = self._paged_viewport_size()
        self._page_label.setPixmap(QPixmap())
        self._page_label.setText(self._t("reader.page_loading"))
        self._page_label.setFixedSize(viewport)
        self._update_comic_controls()
        self._update_progress()
        token = _DecodeToken()
        self._comic_page_token = token
        self._comic_pool.start(
            _ComicDecodeTask(
                kind="load",
                generation=generation,
                page_index=self._page_index,
                target=QSize(),
                token=token,
                bridge=self._comic_bridge,
                path=self._path,
                page_names=page_names,
                page_indices=visual,
                fit_mode=self._comic_fit,
                viewport=viewport,
            )
        )

    def _on_comic_decode_finished(self, payload: object) -> None:
        if self._shut_down or not isinstance(payload, tuple) or len(payload) < 7:
            return
        if len(payload) == 7:
            kind, generation, page_index, target, scaled, original, error = payload
            failed_name = ""
        else:
            (
                kind,
                generation,
                page_index,
                target,
                scaled,
                original,
                error,
                failed_name,
            ) = payload[:8]
        if not isinstance(kind, str) or not isinstance(page_index, int):
            return
        if not isinstance(target, QSize):
            return
        if kind == "webtoon":
            self._handle_webtoon_decode_finished(
                generation, page_index, scaled, original, error, failed_name
            )
            return
        if kind == "load":
            if generation != self._comic_generation or page_index != self._page_index:
                return
            self._comic_page_token = None
            if error or scaled is None or not isinstance(scaled, QImage) or scaled.isNull():
                self._page_pixmap = None
                self._page_image = None
                self._page_load_error = (
                    sanitize_error_detail(str(error)) if error else "invalid image data"
                )
                self._scaled_target = None
                content = self._content
                if failed_name:
                    name = str(failed_name)
                elif content is not None and 0 <= page_index < len(content.pages):
                    name = content.pages[page_index]
                else:
                    name = ""
                logger.warning(
                    "Could not display comic page %s in %s: %s",
                    name,
                    self._path,
                    self._page_load_error,
                )
                self._page_label.setPixmap(QPixmap())
                self._page_label.setText(self._t("reader.page_error", name=Path(name).name))
                self._page_label.setFixedSize(self._paged_viewport_size())
                return
            if isinstance(original, QImage) and not original.isNull():
                self._page_image = original
                self._page_pixmap = QPixmap.fromImage(original)
            self._page_load_error = None
            self._scaled_target = target
            self._page_label.setText("")
            self._page_label.setFixedSize(scaled.size())
            self._page_label.setPixmap(QPixmap.fromImage(scaled))
            current = self._paged_viewport_size()
            if current != target:
                self._rescale_page()
        elif kind == "scale":
            if generation != self._comic_scale_generation or page_index != self._page_index:
                return
            self._comic_scale_token = None
            self._comic_scale_target = None
            if error or scaled is None or not isinstance(scaled, QImage) or scaled.isNull():
                return
            self._scaled_target = target
            self._page_label.setText("")
            self._page_label.setFixedSize(scaled.size())
            self._page_label.setPixmap(QPixmap.fromImage(scaled))

    def _rescale_page(self) -> None:
        if getattr(self, "_comic_webtoon", False):
            return
        if self._page_image is None or self._page_image.isNull():
            return
        target = self._paged_viewport_size()
        if target.width() <= 1 or target.height() <= 1:
            return
        if target == self._scaled_target:
            return
        if (
            target == self._comic_scale_target
            and self._comic_scale_token is not None
            and not self._comic_scale_token.cancelled
        ):
            return
        if self._comic_scale_token is not None:
            self._comic_scale_token.cancel()
        self._comic_scale_generation += 1
        generation = self._comic_scale_generation
        token = _DecodeToken()
        self._comic_scale_token = token
        self._comic_scale_target = target
        self._comic_pool.start(
            _ComicDecodeTask(
                kind="scale",
                generation=generation,
                page_index=self._page_index,
                target=target,
                token=token,
                bridge=self._comic_bridge,
                fit_mode=self._comic_fit,
                viewport=target,
                source_image=self._page_image,
            )
        )

    def _update_comic_controls(self) -> None:
        content = self._content
        if content is None:
            return
        total = len(content.pages)
        if self._comic_webtoon:
            anchor = max(0, min(self._comic_webtoon_anchor, max(0, total - 1)))
            self._page_counter_label.setText(
                self._t("reader.page_counter", index=anchor + 1, total=total)
            )
            self._prev_page_button.setEnabled(anchor > 0)
            self._next_page_button.setEnabled(anchor < total - 1)
            return
        if not self._comic_spreads:
            self._rebuild_comic_spreads(preserve_page=self._page_index)
        spreads = self._comic_spreads
        spread_index = max(0, min(self._comic_spread_index, max(0, len(spreads) - 1)))
        if spreads:
            group = spreads[spread_index]
        else:
            group = (self._page_index,)
        if len(group) > 1:
            self._page_counter_label.setText(
                self._t(
                    "reader.page_counter_range",
                    start=group[0] + 1,
                    end=group[-1] + 1,
                    total=total,
                )
            )
        else:
            self._page_counter_label.setText(
                self._t("reader.page_counter", index=group[0] + 1, total=total)
            )
        self._prev_page_button.setEnabled(spread_index > 0)
        self._next_page_button.setEnabled(spread_index < len(spreads) - 1)

    def _save_comic_position(self) -> None:
        content = self._content
        if content is None or not content.pages:
            return
        total = len(content.pages)
        if self._comic_webtoon:
            index = max(0, min(self._comic_webtoon_view.current_page_index(), total - 1))
            percent = (index + 1) / total * 100.0
            self._persist(comic_locator(index, self._comic_webtoon_view.scroll_ratio()), percent)
            return
        group = self._comic_group or (self._page_index,)
        index = max(0, min(group[0], total - 1))
        percent = (max(group) + 1) / total * 100.0
        self._persist(comic_locator(index), percent)

    # ------------------------------------------------------------------ navigation

    def _go_page(self, delta: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        if self._comic_webtoon:
            target = max(
                0,
                min(self._comic_webtoon_anchor + delta, len(content.pages) - 1),
            )
            self._comic_webtoon_view.scroll_to_page(target)
            return
        if not self._comic_spreads:
            self._go_page_to(self._page_index + delta)
            return
        target_spread = max(0, min(self._comic_spread_index + delta, len(self._comic_spreads) - 1))
        self._go_to_spread(target_spread)

    def _go_page_to(self, index: int) -> None:
        content = self._content
        if content is None or not content.is_comic or not content.pages:
            return
        target_page = max(0, min(int(index), len(content.pages) - 1))
        if self._comic_webtoon:
            self._comic_webtoon_view.scroll_to_page(target_page)
            return
        if not self._comic_spreads:
            self._rebuild_comic_spreads(preserve_page=target_page)
        target_spread = comic_spread_index(self._comic_spreads, target_page)
        self._go_to_spread(target_spread)

    def _go_to_spread(self, spread_index: int) -> None:
        content = self._content
        if content is None or not self._comic_spreads:
            return
        target_spread = max(0, min(spread_index, len(self._comic_spreads) - 1))
        group = self._comic_spreads[target_spread]
        if target_spread == self._comic_spread_index and group[0] == self._page_index:
            return
        self._show_comic_overlays()
        self._comic_spread_index = target_spread
        self._comic_group = group
        self._page_index = group[0]
        self._load_comic_page()
        self._save_position()
