"""Read-only multi-image compare dialog (N-10).

Supports 2–4 images in side-by-side, overlay-slider and pixel-difference
views. All image canvases reuse ``ImageViewCanvas``; zoom and pan stay in sync
across visible cells. The dialog never writes to disk and cancels pending
decodes when it closes.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..media_files import MediaFile
from .dialog_base import CenteredDialog, fit_dialog_to_screen
from .dialog_scaffold import DialogHeader
from .endfield_polish import polish_endfield, set_text_tone
from .endfield_widgets import ChamferButton, ElidedLabel
from .image_canvas import ImageViewCanvas
from .image_compare_parts import (
    COMPARE_MODES,
    MAX_COMPARE_IMAGES,
    MIN_COMPARE_IMAGES,
    MODE_DIFF,
    MODE_OVERLAY,
    MODE_SIDE,
    CompareCell,
    OverlayStage,
)
from .image_compare_state import CompareImageStateMixin, _DecodeBridge
from .paint_kit import ui_font
from .viewer_icons import (
    ICON_CHEVRON_LEFT,
    ICON_CHEVRON_RIGHT,
    ICON_CLOSE,
    ICON_FIT,
    ICON_ZOOM_IN,
    ICON_ZOOM_OUT,
    ViewerIconButton,
)

if TYPE_CHECKING:
    from ..app import AppContext


class ImageCompareDialog(CompareImageStateMixin, CenteredDialog):
    """Read-only comparison of 2–4 images with synchronized view state."""

    MIN_WIDTH = 720
    MIN_HEIGHT = 600
    DIVIDER_NUDGE = 0.05

    def __init__(
        self,
        context: AppContext,
        files: Sequence[MediaFile],
        parent: QWidget | None = None,
        *,
        mode: str = MODE_SIDE,
    ) -> None:
        prepared = list(files)
        if not MIN_COMPARE_IMAGES <= len(prepared) <= MAX_COMPARE_IMAGES:
            raise ValueError("Image compare requires between 2 and 4 images")
        super().__init__(parent)
        self._context = context
        self._files = prepared
        self._t = context.translator.tr
        self._mode = mode if mode in COMPARE_MODES else MODE_SIDE
        self._target_index = 1
        self._images = {}
        self._errors = {}
        self._diff_cache = {}
        self._cell_markers = [None] * len(prepared)
        self._overlay_back_marker = None
        self._overlay_front_marker = None
        self._diff_marker = None
        self._active_canvas = None
        self._syncing = False
        self._shut_down = False
        self._decode_token = None
        self._decode_inflight = 0
        self._decode_pool = QThreadPool(self)
        self._decode_pool.setMaxThreadCount(2)
        self._decode_bridge = _DecodeBridge(self)
        self._decode_bridge.finished.connect(self._on_decode_finished)
        self._shortcuts: list[QShortcut] = []
        self.setObjectName("imageCompareDialog")
        self.setWindowTitle(self._t("compare.window_title"))
        self.setModal(True)
        self.setMinimumSize(self.MIN_WIDTH, self.MIN_HEIGHT)
        self.resize(1120, 760)
        self._build_ui()
        polish_endfield(self)
        self._style_controls()
        self._apply_mode_visibility()
        self._refresh_side_cells()
        self._refresh_overlay_images()
        self._refresh_diff_image()
        self._update_info_labels()
        self._update_zoom_controls()
        self._install_shortcuts()
        self.setAccessibleDescription(self._t("compare.hint"))
        self._center_on_parent(parent)
        fit_dialog_to_screen(self)
        self._start_load()

    # ------------------------------------------------------------------ public state
    @property
    def files(self) -> list[MediaFile]:
        return list(self._files)

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def divider_ratio(self) -> float:
        return self._overlay_stage.ratio

    def set_divider_ratio(self, ratio: float) -> None:
        self._overlay_stage.set_ratio(ratio)

    def set_mode(self, mode: str) -> None:
        if mode not in COMPARE_MODES:
            return
        self._sync_mode_buttons()
        if mode == self._mode:
            return
        view = self._capture_view()
        self._mode = mode
        self._active_canvas = None
        self._apply_mode_visibility()
        self._restore_view(self._mode_canvases(), view, refit=True)
        self._update_zoom_controls()

    def set_active_target(self, index: int) -> None:
        clamped = max(1, min(len(self._files) - 1, int(index)))
        if clamped == self._target_index:
            return
        view = self._capture_view()
        self._target_index = clamped
        self._refresh_overlay_images(preserve_view=view)
        self._refresh_diff_image(preserve_view=view)
        self._update_info_labels()
        self._update_zoom_controls()

    # ------------------------------------------------------------------ construction
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget(self)
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        t = self._t

        self._close_button = ViewerIconButton(
            ICON_CLOSE, t("image.close"), root, tooltip=t("image.close")
        )
        self._close_button.clicked.connect(self.reject)
        header = DialogHeader(
            root,
            eyebrow=t("compare.badge"),
            title=t("compare.title"),
            description=t("compare.intro"),
            trailing=self._close_button,
        )
        header.add_to(layout)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self._mode_buttons: dict[str, ChamferButton] = {}
        for key in COMPARE_MODES:
            button = ChamferButton(t(f"compare.mode.{key}"), root)
            button.setObjectName("secondaryButton")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setAccessibleName(t(f"compare.mode.{key}"))
            button.setToolTip(t(f"compare.mode.{key}_tooltip"))
            button.clicked.connect(lambda _checked=False, k=key: self.set_mode(k))
            mode_row.addWidget(button)
            self._mode_buttons[key] = button
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        self._info_row = QWidget(root)
        self._info_row.setObjectName("compareInfoRow")
        info_layout = QHBoxLayout(self._info_row)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(8)
        self._reference_label = ElidedLabel(self._info_row)
        self._reference_label.setObjectName("compareInfo")
        info_layout.addWidget(self._reference_label, 1)
        self._target_prev_button = ViewerIconButton(
            ICON_CHEVRON_LEFT,
            t("compare.target_prev"),
            self._info_row,
            tooltip=t("compare.target_tooltip"),
        )
        self._target_prev_button.clicked.connect(lambda: self._cycle_target(-1))
        info_layout.addWidget(self._target_prev_button)
        self._target_label = ElidedLabel(self._info_row)
        self._target_label.setObjectName("compareInfo")
        info_layout.addWidget(self._target_label, 1)
        self._target_next_button = ViewerIconButton(
            ICON_CHEVRON_RIGHT,
            t("compare.target_next"),
            self._info_row,
            tooltip=t("compare.target_tooltip"),
        )
        self._target_next_button.clicked.connect(lambda: self._cycle_target(1))
        info_layout.addWidget(self._target_next_button)
        layout.addWidget(self._info_row)

        self._stack = QStackedWidget(root)
        self._stack.setObjectName("compareStack")
        self._stack.setMinimumSize(0, 0)

        self._side_page = QWidget(self._stack)
        self._side_grid = QGridLayout(self._side_page)
        self._side_grid.setContentsMargins(0, 0, 0, 0)
        self._side_grid.setSpacing(8)
        columns = 3 if len(self._files) == 3 else 2
        rows = (len(self._files) + columns - 1) // columns
        self._side_cells = []
        for index, media in enumerate(self._files):
            cell = CompareCell(media, index, t, self._side_page)
            cell.canvas.view_changed.connect(lambda c=cell.canvas: self._on_canvas_view_changed(c))
            self._side_grid.addWidget(cell, index // columns, index % columns)
            self._side_cells.append(cell)
        for column in range(columns):
            self._side_grid.setColumnStretch(column, 1)
        for row in range(rows):
            self._side_grid.setRowStretch(row, 1)
        self._stack.addWidget(self._side_page)

        self._overlay_page = QWidget(self._stack)
        overlay_layout = QVBoxLayout(self._overlay_page)
        overlay_layout.setContentsMargins(0, 0, 0, 0)
        overlay_layout.setSpacing(0)
        self._overlay_stage = OverlayStage(self._overlay_page)
        self._overlay_stage.divider.setAccessibleName(t("compare.divider"))
        self._overlay_stage.divider.setToolTip(t("compare.divider_tooltip"))
        overlay_layout.addWidget(self._overlay_stage, 1)
        for canvas in (
            self._overlay_stage.back_canvas,
            self._overlay_stage.front_canvas,
        ):
            canvas.view_changed.connect(lambda c=canvas: self._on_canvas_view_changed(c))
        self._stack.addWidget(self._overlay_page)

        self._diff_page = QWidget(self._stack)
        diff_layout = QVBoxLayout(self._diff_page)
        diff_layout.setContentsMargins(0, 0, 0, 0)
        diff_layout.setSpacing(0)
        self._diff_canvas = ImageViewCanvas(self._diff_page)
        self._diff_canvas.setObjectName("compareDiffCanvas")
        diff_layout.addWidget(self._diff_canvas, 1)
        self._diff_canvas.view_changed.connect(
            lambda: self._on_canvas_view_changed(self._diff_canvas)
        )
        self._stack.addWidget(self._diff_page)
        layout.addWidget(self._stack, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._zoom_out_button = ViewerIconButton(ICON_ZOOM_OUT, t("image.zoom_out"), root)
        self._zoom_out_button.clicked.connect(self.zoom_out)
        footer.addWidget(self._zoom_out_button)
        self._zoom_label = QLabel("—", root)
        self._zoom_label.setObjectName("imageZoom")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setMinimumWidth(104)
        footer.addWidget(self._zoom_label)
        self._zoom_in_button = ViewerIconButton(ICON_ZOOM_IN, t("image.zoom_in"), root)
        self._zoom_in_button.clicked.connect(self.zoom_in)
        footer.addWidget(self._zoom_in_button)
        self._fit_button = ViewerIconButton(
            ICON_FIT, t("image.fit"), root, tooltip=t("image.fit_tooltip")
        )
        self._fit_button.clicked.connect(self.zoom_to_fit)
        footer.addWidget(self._fit_button)
        self._actual_size_button = ViewerIconButton(
            None,
            t("image.actual_size"),
            root,
            tooltip=t("image.actual_size_tooltip"),
            drawn_label=t("image.actual_size"),
        )
        self._actual_size_button.clicked.connect(self.zoom_to_actual_size)
        footer.addWidget(self._actual_size_button)
        footer.addSpacing(8)
        self._hint_label = QLabel(t("compare.hint"), root)
        self._hint_label.setObjectName("settingsHint")
        self._hint_label.setWordWrap(True)
        self._hint_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        footer.addWidget(self._hint_label, 1)
        layout.addLayout(footer)

    def _style_controls(self) -> None:
        self._zoom_label.setFont(ui_font(13, 400))
        set_text_tone(self._zoom_label, "muted")

    def _install_shortcuts(self) -> None:
        bindings: list[tuple[QKeySequence, object]] = [
            (QKeySequence("Ctrl+="), self.zoom_in),
            (QKeySequence("Ctrl++"), self.zoom_in),
            (QKeySequence("Ctrl+Shift+="), self.zoom_in),
            (QKeySequence("Ctrl+Shift++"), self.zoom_in),
            (QKeySequence("Ctrl+-"), self.zoom_out),
            (QKeySequence("Ctrl+0"), self.zoom_to_fit),
            (QKeySequence("Ctrl+1"), self.zoom_to_actual_size),
            (QKeySequence("1"), lambda: self.set_mode(MODE_SIDE)),
            (QKeySequence("2"), lambda: self.set_mode(MODE_OVERLAY)),
            (QKeySequence("3"), lambda: self.set_mode(MODE_DIFF)),
            (QKeySequence("Left"), lambda: self._cycle_target(-1)),
            (QKeySequence("Right"), lambda: self._cycle_target(1)),
            (
                QKeySequence(Qt.Key.Key_BracketLeft),
                lambda: self._nudge_divider(-self.DIVIDER_NUDGE),
            ),
            (
                QKeySequence(Qt.Key.Key_BracketRight),
                lambda: self._nudge_divider(self.DIVIDER_NUDGE),
            ),
        ]
        for sequence, slot in bindings:
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    # ------------------------------------------------------------------ zoom / sync
    def zoom_in(self) -> None:
        canvas = self._primary_canvas()
        if canvas is not None and canvas.has_image:
            canvas.zoom_in()

    def zoom_out(self) -> None:
        canvas = self._primary_canvas()
        if canvas is not None and canvas.has_image:
            canvas.zoom_out()

    def zoom_to_fit(self) -> None:
        canvas = self._primary_canvas()
        if canvas is not None and canvas.has_image:
            canvas.set_fit()

    def zoom_to_actual_size(self) -> None:
        canvas = self._primary_canvas()
        if canvas is not None and canvas.has_image:
            canvas.set_actual_size()

    def _on_canvas_view_changed(self, source: ImageViewCanvas) -> None:
        if self._shut_down or self._syncing:
            return
        visible = self._mode_canvases()
        if source not in visible:
            return
        self._active_canvas = source
        if source.has_image:
            self._syncing = True
            try:
                for other in visible:
                    if other is not source and other.has_image:
                        other.apply_view(source.zoom, source.offset, fit_mode=source.fit_mode)
            finally:
                self._syncing = False
        self._update_zoom_controls()

    # ------------------------------------------------------------------ modes / target
    def _apply_mode_visibility(self) -> None:
        pages = {
            MODE_SIDE: self._side_page,
            MODE_OVERLAY: self._overlay_page,
            MODE_DIFF: self._diff_page,
        }
        self._stack.setCurrentWidget(pages[self._mode])
        self._info_row.setVisible(self._mode != MODE_SIDE)
        self._sync_mode_buttons()

    def _sync_mode_buttons(self) -> None:
        for key, button in self._mode_buttons.items():
            button.setChecked(key == self._mode)

    def _cycle_target(self, delta: int) -> None:
        count = len(self._files) - 1
        if count <= 1:
            return
        self.set_active_target(1 + ((self._target_index - 1 + delta) % count))

    def _nudge_divider(self, delta: float) -> None:
        if self._mode != MODE_OVERLAY:
            return
        self._overlay_stage.set_ratio(self._overlay_stage.ratio + delta)

    # ------------------------------------------------------------------ Qt events
    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        fit_dialog_to_screen(self)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._shutdown()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._shutdown()
        super().done(result)
