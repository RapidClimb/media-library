"""Contract tests for the shared U5 query / list state view model."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from media_library.app import bootstrap
from media_library.ui.collections_workspace import (
    TAB_MIXED,
    TAB_QUEUE,
    CollectionsWorkspacePage,
)
from media_library.ui.features.images import ImageBrowserWidget
from media_library.ui.features.mixed import MixedCollectionsPage
from media_library.ui.reading_queue_panel import ReadingQueuePanel
from media_library.ui.viewmodels import ListStatus, QueryListViewModel


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_query_vm_request_apply_and_stale_discard() -> None:
    vm: QueryListViewModel[int] = QueryListViewModel()
    assert vm.status is ListStatus.IDLE
    first = vm.request("alpha")
    assert first == 1
    assert vm.status is ListStatus.LOADING
    assert vm.active_generation == 1
    assert vm.query == "alpha"

    second = vm.request("beta", debounce_ms=0)
    assert second == 2
    assert vm.status is ListStatus.LOADING
    # A late response for the superseded request is discarded.
    assert vm.apply_result(first, [1, 2], total=2) is False
    assert vm.fail(first, "late") is False
    assert vm.item_count == 0

    assert vm.apply_result(second, [10, 11, 12], total=5) is True
    assert vm.status is ListStatus.READY
    assert vm.item_count == 3
    assert vm.total == 5
    assert vm.active_generation is None
    assert vm.last_keys == (10, 11, 12)


def test_query_vm_empty_error_and_cancel_paths() -> None:
    vm: QueryListViewModel[str] = QueryListViewModel()
    gen = vm.request("")
    assert gen is not None
    assert vm.apply_result(gen, [], total=0) is True
    assert vm.status is ListStatus.EMPTY
    assert vm.item_count == 0

    gen = vm.request("q")
    assert gen is not None
    assert vm.apply_result(gen, ["a"], total=1) is True
    refreshing = vm.request("q2")
    assert refreshing is not None
    assert vm.status is ListStatus.REFRESHING
    assert vm.fail(refreshing, "boom") is True
    assert vm.status is ListStatus.ERROR
    assert vm.error == "boom"
    # Shown rows are retained so the page can keep its previous list visible.
    assert vm.item_count == 1
    assert vm.last_keys == ("a",)

    retry = vm.request("q2")
    assert retry is not None
    vm.cancel()
    assert vm.active_generation is None
    assert vm.pending_generation is None
    assert vm.status is ListStatus.READY
    assert vm.generation > int(retry)
    assert vm.item_count == 1


def test_query_vm_debounce_uses_supplied_clock() -> None:
    clock = _Clock()
    vm: QueryListViewModel[str] = QueryListViewModel(debounce_ms=150, clock=clock)
    gen = vm.request("typed")
    assert gen == 1
    assert vm.status is ListStatus.IDLE
    assert vm.pending_generation == 1
    assert vm.poll() is None
    clock.now += 0.1
    assert vm.poll() is None
    clock.now += 0.06
    assert vm.poll() == 1
    assert vm.active_generation == 1
    assert vm.status is ListStatus.LOADING
    assert vm.apply_result(1, ["x"], total=1) is True
    assert vm.status is ListStatus.READY

    # A newer debounced request replaces the pending one before it fires.
    first = vm.request("a")
    second = vm.request("b")
    assert first == 2 and second == 3
    clock.now += 1.0
    assert vm.poll() == 3
    assert vm.active_generation == 3
    assert vm.apply_result(2, ["y"], total=1) is False
    assert vm.apply_result(3, ["z"], total=1) is True


def test_query_vm_append_and_selection_restore() -> None:
    vm: QueryListViewModel[int] = QueryListViewModel()
    gen = vm.request("", preserve_keys=(2, 99))
    assert gen is not None
    assert vm.apply_result(gen, [1, 2, 3], total=5) is True
    assert vm.selected_keys == (2,)

    more = vm.request("", preserve_keys=vm.selected_keys, append=True)
    assert more == gen + 1
    assert vm.loading_more is True
    assert vm.status is ListStatus.REFRESHING
    # Re-entrant append requests are rejected while one is active.
    assert vm.request("", append=True) is None
    assert vm.apply_result(more, [4, 5], total=5) is True
    assert vm.item_count == 5
    assert vm.total == 5
    assert vm.last_keys == (1, 2, 3, 4, 5)
    assert vm.selected_keys == (2,)
    assert vm.request("", append=True) is None

    vm.set_selected_keys([5, 5, 3])
    assert vm.restored_keys([1, 2, 3]) == (3,)


def test_query_vm_subscribers_receive_state_and_errors_are_isolated() -> None:
    vm: QueryListViewModel[str] = QueryListViewModel()
    seen: list[ListStatus] = []
    vm.subscribe(lambda state: seen.append(state.status))

    def broken(state) -> None:
        raise RuntimeError(f"observer failed: {state.status}")

    vm.subscribe(broken)
    gen = vm.request("q")
    assert gen is not None
    assert vm.apply_result(gen, ["k"], total=1) is True
    assert ListStatus.LOADING in seen
    assert seen[-1] is ListStatus.READY
    assert vm.status is ListStatus.READY


def _context_with_images(tmp_path: Path):
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    root = context.mixed.ensure_root()
    image_dir = root / "旅行"
    image_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (12, 8), "blue").save(image_dir / "1.jpg")
    context.mixed.create_collection("空合集")
    context.mixed.scan()
    return context


def test_image_browser_uses_shared_list_state(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    context = bootstrap(home, console_log=False)
    page = ImageBrowserWidget(context)
    try:
        assert page.list_state.status in (ListStatus.EMPTY, ListStatus.READY)
        assert page.list_state.status is ListStatus.EMPTY
        assert page.list_state.item_count == 0
        page.show_root("missing-query")
        assert page.list_state.status is ListStatus.EMPTY
        assert page.list_state.item_count == page.card_count == 0
        assert page.list_state.generation >= 2
    finally:
        page.deleteLater()


def test_mixed_page_uses_shared_list_state(qapp, tmp_path: Path) -> None:
    context = _context_with_images(tmp_path)
    page = MixedCollectionsPage(context)
    page.show()
    try:
        assert page.list_state.status is ListStatus.READY
        assert page.list_state.item_count == page.card_count
        assert page.list_state.total == page.card_count
        generation = page.list_state.generation
        page.refresh("no-such-collection")
        assert page.list_state.generation > generation
        assert page.list_state.status is ListStatus.EMPTY
        page.refresh("")
        assert page.list_state.status is ListStatus.READY
    finally:
        page.close()
        page.deleteLater()


def test_reading_queue_and_workspace_use_shared_list_state(qapp, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir(parents=True)
    context = bootstrap(home, console_log=False, online_metadata=False)
    panel = ReadingQueuePanel(context)
    try:
        assert panel.list_state.status is ListStatus.EMPTY
        record = context.reading_lists.create_list("Queue")
        panel.refresh()
        assert panel.list_state.status is ListStatus.READY
        assert panel.list_state.item_count == 1
        assert panel.list_state.selected_keys == (record.id,)
    finally:
        panel.deleteLater()

    workspace = CollectionsWorkspacePage(context)
    try:
        assert workspace.list_state.status is ListStatus.READY
        workspace.set_tab(TAB_QUEUE)
        assert workspace.list_state.selected_keys == (TAB_QUEUE,)
        assert workspace.list_state.total == workspace.result_count
        workspace.refresh("q")
        assert workspace.list_state.status is ListStatus.READY
        workspace.set_tab(TAB_MIXED)
        assert workspace.list_state.selected_keys == (TAB_MIXED,)
    finally:
        workspace.deleteLater()
