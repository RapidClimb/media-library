from __future__ import annotations

import math
import threading
import time
from io import BytesIO

import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QRect, QRectF, QSize
from PySide6.QtGui import QColor, QImage, QPainter
from test_reader_dialog import (
    _context,
    _dispose,
    _image_bytes,
    _show,
    _wait_comic_loaded,
    _wait_webtoon_page,
    _wait_webtoon_ready,
    _write_cbz,
)

from media_library.comic_layout import fit_comic_size
from media_library.ui import reader_comic_view as reader_comic_module
from media_library.ui.reader_comic_webtoon import ComicWebtoonCanvas
from media_library.ui.reader_dialog import ReaderDialog
from media_library.ui.theme import apply_app_style

# Distinct saturated quadrants far from paper / panel tokens and from each other.
QUAD_RGB = (
    (220, 30, 30),  # top-left: red
    (30, 190, 50),  # top-right: green
    (30, 60, 220),  # bottom-left: blue
    (230, 200, 20),  # bottom-right: yellow
)


def _quad_png(size: tuple[int, int]) -> bytes:
    w, h = size
    im = Image.new("RGB", size)
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, w // 2 - 1, h // 2 - 1), fill=QUAD_RGB[0])
    draw.rectangle((w // 2, 0, w - 1, h // 2 - 1), fill=QUAD_RGB[1])
    draw.rectangle((0, h // 2, w // 2 - 1, h - 1), fill=QUAD_RGB[2])
    draw.rectangle((w // 2, h // 2, w - 1, h - 1), fill=QUAD_RGB[3])
    buffer = BytesIO()
    im.save(buffer, format="PNG", compress_level=1)
    return buffer.getvalue()


def _quad_qimage(size: tuple[int, int]) -> QImage:
    w, h = size
    image = QImage(w, h, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.fillRect(0, 0, w // 2, h // 2, QColor(*QUAD_RGB[0]))
    painter.fillRect(w // 2, 0, w - w // 2, h // 2, QColor(*QUAD_RGB[1]))
    painter.fillRect(0, h // 2, w // 2, h - h // 2, QColor(*QUAD_RGB[2]))
    painter.fillRect(w // 2, h // 2, w - w // 2, h - h // 2, QColor(*QUAD_RGB[3]))
    painter.end()
    return image


def _quad_index_at(image: QImage, x: int, y: int) -> int:
    assert 0 <= x < image.width() and 0 <= y < image.height(), (x, y, image.width(), image.height())
    color = image.pixelColor(x, y)
    for index, (r, g, b) in enumerate(QUAD_RGB):
        if (
            abs(color.red() - r) <= 30
            and abs(color.green() - g) <= 30
            and abs(color.blue() - b) <= 30
        ):
            return index
    return -1


def _contain_rect(page_rect: QRect, size: QSize) -> QRectF:
    scale = min(page_rect.width() / size.width(), page_rect.height() / size.height())
    tw = size.width() * scale
    th = size.height() * scale
    return QRectF(
        page_rect.x() + (page_rect.width() - tw) / 2.0,
        page_rect.y() + (page_rect.height() - th) / 2.0,
        tw,
        th,
    )


def _assert_quadrant_target(rendered: QImage, target: QRectF) -> None:
    left = math.floor(target.left())
    top = math.floor(target.top())
    right = math.ceil(target.right())
    bottom = math.ceil(target.bottom())
    inset_x = min(12, max(3, int(target.width()) // 12))
    inset_y = min(12, max(3, int(target.height()) // 12))
    samples = (
        (left + inset_x, top + inset_y, 0),
        (right - 1 - inset_x, top + inset_y, 1),
        (left + inset_x, bottom - 1 - inset_y, 2),
        (right - 1 - inset_x, bottom - 1 - inset_y, 3),
    )
    for x, y, expected in samples:
        actual = _quad_index_at(rendered, x, y)
        assert actual == expected, f"corner ({x},{y}) expected quad {expected}, got {actual}"
    # 2 px outside the horizontal edges inside the same vertical band must never hold page pixels.
    for frac_y in (0.25, 0.75):
        y = int(top + target.height() * frac_y)
        if left - 2 >= 0:
            assert _quad_index_at(rendered, left - 2, y) == -1, ("left-outside", left - 2, y)
        if right - 1 + 2 < rendered.width():
            assert _quad_index_at(rendered, right + 1, y) == -1, ("right-outside", right + 1, y)


@pytest.mark.parametrize(
    ("fit", "natural", "viewport"),
    [
        ("height", (900, 1600), (700, 600)),
        ("width", (1600, 900), (700, 600)),
        ("width", (300, 200), (700, 600)),  # small image scaled up to target
        ("height", (3600, 2400), (700, 600)),  # large image scaled down to target
        ("original", (320, 240), (700, 600)),  # 1:1 original smaller than viewport
        ("original", (2000, 3000), (700, 600)),  # 1:1 original larger than viewport
    ],
)
def test_webtoon_canvas_draws_into_target_rect(
    qapp,
    fit: str,
    natural: tuple[int, int],
    viewport: tuple[int, int],
) -> None:
    slot = fit_comic_size(natural[0], natural[1], viewport[0], viewport[1], fit)
    leading_w = max(slot[0], viewport[0]) + 120
    leading_h = 160
    canvas = ComicWebtoonCanvas()
    try:
        canvas.configure([leading_w, slot[0]], [leading_h, slot[1]])
        image = _quad_qimage(natural)
        canvas.set_image(1, image)
        rendered = QImage(canvas.width(), canvas.height(), QImage.Format.Format_RGB32)
        canvas.render(rendered)
        target = _contain_rect(canvas.page_rect(1), image.size())
        _assert_quadrant_target(rendered, target)
        if fit == "original":
            assert abs(target.width() - natural[0]) <= 1.0
            assert abs(target.height() - natural[1]) <= 1.0
        actual_target = canvas.target_rect(1)
        assert abs(actual_target.x() - target.x()) <= 1.5
        assert abs(actual_target.y() - target.y()) <= 1.5
        assert abs(actual_target.width() - target.width()) <= 1.5
        assert abs(actual_target.height() - target.height()) <= 1.5
    finally:
        canvas.close()
        canvas.deleteLater()


@pytest.mark.parametrize("fit", ["height", "width"])
def test_webtoon_reader_renders_quadrant_pages_by_fit(qapp, tmp_path, fit: str) -> None:
    context = _context(tmp_path, f"rv27-{fit}-home")
    sizes = [(2000, 1200), (900, 1600), (1600, 900)]
    pages = {f"{i:02d}.png": _quad_png(size) for i, size in enumerate(sizes)}
    path = _write_cbz(tmp_path / f"quad-{fit}.cbz", pages)
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit(fit)
        qapp.processEvents()
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        view = dialog._comic_webtoon_view
        for index in range(len(sizes)):
            view.scroll_to_page(index)
            qapp.processEvents()
            _wait_webtoon_page(dialog, qapp, index)
        view.scroll_to_page(0)
        qapp.processEvents()
        canvas = view.canvas
        rendered = QImage(canvas.width(), canvas.height(), QImage.Format.Format_RGB32)
        canvas.render(rendered)
        for index, (nw, nh) in enumerate(sizes):
            slot = canvas.page_rect(index)
            target = _contain_rect(slot, QSize(nw, nh))
            # Full canvas covers horizontal margins of narrower slots inside it.
            left = math.floor(target.left())
            right = math.ceil(target.right())
            inset_x = min(12, max(3, int(target.width()) // 12))
            inset_y = min(12, max(3, int(target.height()) // 12))
            top, bottom = math.floor(target.top()), math.ceil(target.bottom())
            expected = (
                (left + inset_x, top + inset_y, 0),
                (right - 1 - inset_x, top + inset_y, 1),
                (left + inset_x, bottom - 1 - inset_y, 2),
                (right - 1 - inset_x, bottom - 1 - inset_y, 3),
            )
            for x, y, quad in expected:
                actual = _quad_index_at(rendered, x, y)
                assert actual == quad, (fit, index, (x, y), quad, actual)
            if left - 2 >= 0 and right + 1 < rendered.width():
                for frac_y in (0.25, 0.75):
                    y = int(top + target.height() * frac_y)
                    assert _quad_index_at(rendered, left - 2, y) == -1, ("left-2px", fit, index)
                    assert _quad_index_at(rendered, right + 1, y) == -1, ("right-2px", fit, index)
    finally:
        _dispose(dialog, qapp)


def _pump(qapp, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()


@pytest.mark.parametrize(
    ("theme", "immersive"),
    [("default", True), ("default", False), ("dark", True), ("dark", False)],
)
def test_webtoon_tiny_pages_idle_has_zero_decode_churn(
    qapp, tmp_path, monkeypatch, theme: str, immersive: bool
) -> None:
    context = _context(tmp_path, f"rv28-{theme}-{immersive}-home")
    pages = {
        f"{index:02d}.png": _image_bytes((30 + index * 10, 120, 210 - index * 7), size=(320, 120))
        for index in range(20)
    }
    path = _write_cbz(tmp_path / "tiny-strip.cbz", pages)

    real_read = reader_comic_module.read_comic_page
    lock = threading.Lock()
    worker_calls = 0

    def counting_read(read_path, name):
        nonlocal worker_calls
        with lock:
            worker_calls += 1
        return real_read(read_path, name)

    monkeypatch.setattr(reader_comic_module, "read_comic_page", counting_read)
    dialog = _show(ReaderDialog(context, path), qapp, width=1000, height=700)
    completions = 0
    real_handler = dialog._handle_webtoon_decode_finished

    def counting_handler(*args, **kwargs):
        nonlocal completions
        completions += 1
        return real_handler(*args, **kwargs)

    monkeypatch.setattr(dialog, "_handle_webtoon_decode_finished", counting_handler)
    try:
        apply_app_style(qapp, theme)
        _wait_comic_loaded(dialog, qapp)
        dialog._immersive_button.setChecked(immersive)
        qapp.processEvents()
        dialog._set_comic_fit("original")
        qapp.processEvents()
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        _pump(qapp, 0.25)

        view = dialog._comic_webtoon_view
        strict_visible = set(view.visible_page_indices(0))
        assert len(strict_visible) >= 5, strict_visible

        c0 = completions
        with lock:
            w0 = worker_calls
        anchor0 = dialog._comic_webtoon_anchor
        ratio0 = view.scroll_ratio()
        _pump(qapp, 0.5)
        with lock:
            w1 = worker_calls
        delta_cb = completions - c0
        delta_worker = w1 - w0
        assert delta_cb == 0 and delta_worker == 0, (
            f"idle decode churn in {theme}/immersive={immersive}: "
            f"completions +{delta_cb}, worker decodes +{delta_worker} in 500 ms"
        )
        assert len(dialog._comic_webtoon_cache) <= dialog.WEBTOON_CACHE_LIMIT
        assert not dialog._comic_webtoon_pending
        assert dialog._comic_webtoon_anchor == anchor0
        assert view.scroll_ratio() == pytest.approx(ratio0, abs=1e-4)
        assert strict_visible <= view.loaded_indices(), "strictly visible pages must stay on canvas"

        # Continuous scrolling across the archive, then settling on a middle page.
        for target in (5, 12, 18, 9, 6):
            view.scroll_to_page(target, top_align=False)
            _pump(qapp, 0.06)
        view.scroll_to_page(6)
        qapp.processEvents()
        settled = view.current_page_index()
        _wait_webtoon_page(dialog, qapp, settled)
        _pump(qapp, 0.15)

        c1 = completions
        with lock:
            w1 = worker_calls
        anchor_settled = dialog._comic_webtoon_anchor
        ratio_settled = view.scroll_ratio()
        _pump(qapp, 0.5)
        with lock:
            w2 = worker_calls
        assert completions - c1 == 0 and w2 - w1 == 0, (
            f"post-scroll idle churn: completions +{completions - c1}, worker +{w2 - w1}"
        )
        assert dialog._comic_webtoon_anchor == anchor_settled
        assert view.scroll_ratio() == pytest.approx(ratio_settled, abs=1e-4)
        assert anchor_settled in view.loaded_indices()
        assert len(dialog._comic_webtoon_cache) <= dialog.WEBTOON_CACHE_LIMIT
        assert len(dialog._comic_webtoon_cache) == len(view.loaded_indices())
    finally:
        _dispose(dialog, qapp)
        apply_app_style(qapp, "default")


def _wait_webtoon_condition(
    dialog, qapp, predicate, *, timeout: float = 8.0, label: str = ""
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            for _ in range(3):
                qapp.processEvents()
            return
        time.sleep(0.005)
    raise AssertionError(f"webtoon condition timed out: {label or predicate!r}")


def _assert_webtoon_cache_invariants(dialog) -> None:
    cache = dialog._comic_webtoon_cache
    budget = dialog.WEBTOON_CACHE_BYTE_LIMIT
    assert len(cache) <= dialog.WEBTOON_CACHE_LIMIT, (len(cache), dialog.WEBTOON_CACHE_LIMIT)
    assert sum(int(img.sizeInBytes()) for img in cache.values()) <= budget
    sizes = dialog._comic_webtoon_page_sizes
    for index, img in cache.items():
        target = sizes[index]
        # +-2 px tolerance covers Qt KeepAspectRatio integer rounding vs fit_comic_size.
        assert abs(img.width() - target.width()) <= 2, (index, img.size(), target)
        assert abs(img.height() - target.height()) <= 2, (index, img.size(), target)


@pytest.mark.parametrize("natural", [(2000, 3000), (3840, 2160)])
def test_webtoon_cache_byte_budget_holds_for_2k_and_4k(qapp, tmp_path, natural) -> None:
    context = _context(tmp_path, f"rv29-budget-{natural[0]}-home")
    pages = {
        f"{index:02d}.png": _image_bytes(
            ((index * 47) % 220 + 20, 110, 240 - (index * 31) % 200), size=natural
        )
        for index in range(10)
    }
    path = _write_cbz(tmp_path / f"large-{natural[0]}.cbz", pages)
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("original")
        qapp.processEvents()
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        budget = int(dialog.WEBTOON_CACHE_BYTE_LIMIT)
        view = dialog._comic_webtoon_view
        for target in (0, 2, 4, 6, 8, 5):
            view.scroll_to_page(target, top_align=False)
            _pump(qapp, 0.2)
            _assert_webtoon_cache_invariants(dialog)
        cache = dialog._comic_webtoon_cache
        sample_bytes = int(next(iter(cache.values())).sizeInBytes())
        expected_byte_cap = max(1, budget // sample_bytes)
        assert len(cache) <= expected_byte_cap, (len(cache), expected_byte_cap)
        if expected_byte_cap < dialog.WEBTOON_CACHE_LIMIT:
            assert len(cache) < dialog.WEBTOON_CACHE_LIMIT, len(cache)
        # Idle must stay quiet once settled.
        _pump(qapp, 0.2)
        _assert_webtoon_cache_invariants(dialog)
    finally:
        _dispose(dialog, qapp)


def test_webtoon_resize_refreshes_cached_images_to_target_size(qapp, tmp_path, monkeypatch) -> None:
    context = _context(tmp_path, "rv29-resize-home")
    pages = {
        f"{index:02d}.png": _image_bytes((150, (index * 60) % 200 + 20, 90), size=(1600, 2400))
        for index in range(8)
    }
    path = _write_cbz(tmp_path / "resize-strip.cbz", pages)
    dialog = _show(ReaderDialog(context, path), qapp, width=1100, height=800)
    completions = 0
    real_handler = dialog._handle_webtoon_decode_finished

    def counting_handler(*args, **kwargs):
        nonlocal completions
        completions += 1
        return real_handler(*args, **kwargs)

    monkeypatch.setattr(dialog, "_handle_webtoon_decode_finished", counting_handler)
    try:
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("width")
        qapp.processEvents()
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        _wait_webtoon_page(dialog, qapp, 0)
        _wait_webtoon_condition(
            dialog, qapp, lambda: 0 in dialog._comic_webtoon_cache, label="p0 cached"
        )
        old_width = dialog._comic_webtoon_cache[0].width()
        _assert_webtoon_cache_invariants(dialog)

        dialog.resize(1360, 860)
        qapp.processEvents()

        def resized_ready() -> bool:
            cache = dialog._comic_webtoon_cache
            sizes = dialog._comic_webtoon_page_sizes
            if not sizes or sizes[0].width() == old_width:
                return False
            anchor = dialog._comic_webtoon_anchor
            return anchor in cache and abs(cache[anchor].width() - sizes[anchor].width()) <= 2

        _wait_webtoon_condition(dialog, qapp, resized_ready, label="resized p_width images loaded")
        _assert_webtoon_cache_invariants(dialog)

        dialog._set_comic_fit("height")
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)

        def fit_height_ready() -> bool:
            cache = dialog._comic_webtoon_cache
            sizes = dialog._comic_webtoon_page_sizes
            if not sizes:
                return False
            anchor = dialog._comic_webtoon_anchor
            return anchor in cache and abs(cache[anchor].height() - sizes[anchor].height()) <= 2

        _wait_webtoon_condition(dialog, qapp, fit_height_ready, label="height-fit images loaded")
        _assert_webtoon_cache_invariants(dialog)
        _wait_webtoon_condition(
            dialog,
            qapp,
            lambda: dialog.webtoon_pending_count() == 0,
            label="prefetch decodes settled",
        )

        c0 = completions
        _pump(qapp, 0.5)
        assert completions - c0 == 0, f"post-fit/resize idle decodes: +{completions - c0}"
        _assert_webtoon_cache_invariants(dialog)
    finally:
        _dispose(dialog, qapp)


def test_webtoon_cache_byte_lru_and_oversized_page_policy(qapp, tmp_path, monkeypatch) -> None:
    # Part 1: small byte budget caps cache count below page-count limit.
    context = _context(tmp_path, "rv29-lru-home")
    pages = {
        f"{index:02d}.png": _image_bytes((60, 80 + index * 15, 140), size=(1024, 768))
        for index in range(8)
    }
    path = _write_cbz(tmp_path / "mid-strip.cbz", pages)
    dialog = _show(ReaderDialog(context, path), qapp, width=1000, height=700)
    try:
        monkeypatch.setattr(dialog, "WEBTOON_CACHE_BYTE_LIMIT", 10 * 1024 * 1024, raising=False)
        _wait_comic_loaded(dialog, qapp)
        dialog._set_comic_fit("original")
        qapp.processEvents()
        dialog._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog, qapp)
        view = dialog._comic_webtoon_view
        for target in (0, 2, 4, 6, 4):
            view.scroll_to_page(target, top_align=False)
            _pump(qapp, 0.2)
            _assert_webtoon_cache_invariants(dialog)
        cache = dialog._comic_webtoon_cache
        assert len(cache) <= 3, len(cache)  # 3 x 3 MiB <= 10 MiB < 4 x 3 MiB
        assert len(cache) >= 1
    finally:
        _dispose(dialog, qapp)

    # Part 2: a single page larger than the whole byte budget stays on canvas only,
    # never enters the long-term cache, and never triggers an idle decode loop.
    context2 = _context(tmp_path, "rv29-oversize-home")
    big_pages = {
        f"{index:02d}.png": _image_bytes((80, 120, 60 + index * 40), size=(1024, 1024))
        for index in range(3)
    }
    path2 = _write_cbz(tmp_path / "oversize-strip.cbz", big_pages)
    dialog2 = _show(ReaderDialog(context2, path2), qapp, width=1000, height=700)
    completions2 = 0
    real_handler2 = dialog2._handle_webtoon_decode_finished

    def counting_handler2(*args, **kwargs):
        nonlocal completions2
        completions2 += 1
        return real_handler2(*args, **kwargs)

    monkeypatch.setattr(dialog2, "_handle_webtoon_decode_finished", counting_handler2)
    try:
        monkeypatch.setattr(dialog2, "WEBTOON_CACHE_BYTE_LIMIT", 2 * 1024 * 1024, raising=False)
        _wait_comic_loaded(dialog2, qapp)
        dialog2._set_comic_fit("original")
        qapp.processEvents()
        dialog2._set_comic_webtoon(True)
        qapp.processEvents()
        _wait_webtoon_ready(dialog2, qapp)
        _wait_webtoon_page(dialog2, qapp, 0)
        _pump(qapp, 0.3)
        assert (
            sum(int(img.sizeInBytes()) for img in dialog2._comic_webtoon_cache.values())
            <= 2 * 1024 * 1024
        )
        assert 0 in dialog2._comic_webtoon_view.loaded_indices()
        c0 = completions2
        _pump(qapp, 0.5)
        assert completions2 - c0 == 0, (
            f"oversize visible page re-decoded at idle: +{completions2 - c0}"
        )
        assert 0 in dialog2._comic_webtoon_view.loaded_indices()
    finally:
        _dispose(dialog2, qapp)
