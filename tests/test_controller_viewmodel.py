"""Contract tests for B4 window controllers and pure page view models."""

from __future__ import annotations

from types import SimpleNamespace

from media_library.ui.controllers.scan_controller import ScanController
from media_library.ui.controllers.selection_controller import SelectionController
from media_library.ui.viewmodels import (
    ImageBrowserViewModel,
    ImageChromeState,
    UnavailableViewModel,
    build_image_chrome_model,
    build_unavailable_model,
)
from media_library.unavailable import (
    REASON_MOVING,
    REASON_VOLUME_OFFLINE,
    UnavailableEntry,
    UnavailableRoot,
    UnavailableSnapshot,
)


def test_scan_controller_reentry_queues_pending_rescan() -> None:
    scan = ScanController()
    assert scan.scanning is False
    assert scan.request_scan() is True
    assert scan.scanning is True
    assert scan.scan_started_once is True
    assert scan.request_scan() is False
    assert scan.pending_rescan is True
    assert scan.finish_scan("report") is True
    assert scan.scanning is False
    assert scan.pending_rescan is False
    assert scan.last_scan_report == "report"
    assert scan.scan_error is None
    assert scan.finish_scan("again") is False


def test_scan_controller_failure_and_cancel_paths() -> None:
    scan = ScanController()
    assert scan.request_scan() is True
    assert scan.fail_scan("boom") is False
    assert scan.scanning is False
    assert scan.scan_error == "boom"
    assert scan.request_scan() is True
    scan.request_scan()
    assert scan.fail_scan("disk") is True
    assert scan.pending_rescan is False
    assert scan.scan_error == "disk"

    scan.request_scan()
    scan.cancel_scan()
    assert scan.scanning is False
    assert scan.pending_rescan is False
    assert scan.scan_error is None

    scan.request_scan()
    assert scan.begin_mixed_scan() is True
    assert scan.begin_mixed_scan() is False
    scan.finish_mixed_scan("mixed")
    assert scan.mixed_scanning is False
    assert scan.last_mixed_report == "mixed"
    assert scan.begin_mixed_scan() is True
    scan.fail_mixed_scan("offline")
    assert scan.mixed_scanning is False
    assert scan.mixed_scan_error == "offline"


def test_scan_controller_fingerprint_lifecycle() -> None:
    scan = ScanController()
    scan.fingerprints_started()
    assert scan.fingerprint_progress == (0, 0)
    scan.fingerprints_progressed(2, 5)
    assert scan.fingerprint_progress == (2, 5)
    scan.fingerprints_finished({"ok": 1}, valid=True)
    assert scan.fingerprint_progress is None
    assert scan.last_fingerprint_report == {"ok": 1}
    assert scan.fingerprint_error is None

    scan.fingerprints_finished("bad", valid=False)
    assert scan.last_fingerprint_report is None
    assert scan.fingerprint_error is not None

    scan.fingerprints_failed("")
    assert scan.fingerprint_progress is None
    assert scan.fingerprint_error
    scan.auto_fingerprint_rerun = True
    scan.fingerprints_cancelled()
    assert scan.auto_fingerprint_rerun is False
    assert scan.fingerprint_error is None


def test_selection_controller_current_item_and_selection_summary() -> None:
    ctl: SelectionController[SimpleNamespace] = SelectionController()
    item = SimpleNamespace(id=7, category="anime")
    assert ctl.preserved_id(preserve_selection=True) is None
    ctl.set_current_item(item)
    assert ctl.current_item is item
    assert ctl.preserved_id(preserve_selection=True) == 7
    assert ctl.preserved_id(preserve_selection=False) is None
    updated = SimpleNamespace(id=7, category="anime", title="new")
    ctl.replace_current_item(updated)
    assert ctl.current_item is updated
    ctl.set_sync_pending(True)
    assert ctl.sync_pending is True
    ctl.set_sync_pending(False)
    assert ctl.sync_pending is False
    assert ctl.remember_selection([item, updated, SimpleNamespace(id=-1, category="anime")]) == (
        7,
        -1,
    )
    assert ctl.selected_ids == (7, -1)
    ctl.clear_current_item()
    assert ctl.current_item is None

    summary = SelectionController.summarize_selection(
        [item, SimpleNamespace(id=8, category="anime")],
        filter_view=True,
        library_view=True,
        bookmark_view=False,
        completed_ids={7},
    )
    assert summary.count == 2
    assert summary.tags_enabled is True
    assert summary.collections_enabled is True
    assert summary.metadata_enabled is True
    assert summary.complete_visible is True
    assert summary.complete_uncomplete is False
    assert summary.tags_reason_key == ""

    full = SelectionController.summarize_selection(
        [item],
        filter_view=True,
        library_view=True,
        bookmark_view=False,
        completed_ids={7},
    )
    assert full.complete_uncomplete is True

    hidden = SelectionController.summarize_selection(
        [item],
        filter_view=True,
        library_view=False,
        bookmark_view=False,
    )
    assert hidden.tags_enabled is False
    assert hidden.collections_enabled is False
    assert hidden.metadata_enabled is False
    assert hidden.complete_visible is False
    assert hidden.tags_reason_key == "selection.disabled.tags"
    assert hidden.collections_reason_key == "selection.disabled.collections"
    assert hidden.metadata_reason_key == "selection.disabled.metadata"
    assert hidden.complete_reason_key == "selection.disabled.complete"

    many = [SimpleNamespace(id=index, category="anime") for index in range(31)]
    too_many = SelectionController.summarize_selection(
        many,
        filter_view=True,
        library_view=True,
        bookmark_view=False,
    )
    assert too_many.metadata_enabled is False


def test_unavailable_view_model_builds_states_and_action_signals() -> None:
    model = UnavailableViewModel()
    empty = model.set_snapshot(UnavailableSnapshot())
    assert empty.state == "empty"
    assert model.generation == 1
    assert model.error == ""

    snapshot = UnavailableSnapshot(
        roots=(
            UnavailableRoot(
                root_id=1,
                category="anime",
                state=REASON_VOLUME_OFFLINE,
                volume_label="E:",
                volume_serial="SERIAL",
                relative_path="games",
                known_path="E:/games",
            ),
        ),
        entries=(
            UnavailableEntry(
                reason=REASON_MOVING,
                item_id=3,
                root_id=1,
                category="anime",
                name="a.zip",
                title="A",
                relative_path="a.zip",
                full_path="E:/games/a.zip",
                root_path="E:/games",
                volume_label="E:",
                volume_serial="SERIAL",
                last_seen_at=None,
            ),
        ),
    )
    ready = model.set_snapshot(snapshot)
    assert ready.state == "ready"
    assert ready.summary_key == "unavailable.summary"
    args = dict(ready.summary_args)
    assert args["total"] == 1
    assert args["volume_offline"] == 0
    assert args["moving"] == 1
    assert model.generation == 2

    failed = model.set_snapshot(snapshot, error="db locked")
    assert failed.state == "error"
    assert failed.error_message == "db locked"

    assert model.action_signal("relocate") == "relocateRequested"
    assert model.action_signal("roots") == "rootsRequested"
    assert model.action_signal("activity") == "activityRequested"
    assert model.action_signal("unknown") is None
    assert build_unavailable_model(UnavailableSnapshot(), "").state == "empty"


def test_image_browser_view_model_root_and_album_chrome() -> None:
    def translate(key: str, **kwargs: object) -> str:
        del kwargs
        return key

    vm = ImageBrowserViewModel()
    root = vm.build_model(
        ImageChromeState(compare_count=1, empty=True, selection=("k1",)),
        translate,
    )
    assert root.surface_id == "images"
    assert root.heading == ""
    assert root.summary_key == "image.page.root_summary"
    assert root.state == "empty"
    assert root.visible is False
    assert root.selection == ("k1",)
    by_id = {action.action_id: action for action in root.secondary_actions}
    assert by_id["back"].visible is False
    assert by_id["add"].visible is False
    assert by_id["hidden"].visible is False
    assert by_id["compare"].visible is False
    assert by_id["compare"].enabled is False

    root_compare = vm.build_model(
        ImageChromeState(compare_count=2, root_hidden_count=3, root_image_total=9),
        translate,
    )
    assert root_compare.visible is True
    by_id = {action.action_id: action for action in root_compare.secondary_actions}
    assert by_id["hidden"].visible is True
    assert by_id["compare"].visible is True
    assert by_id["compare"].enabled is True
    assert vm.generation == 2

    album = vm.build_model(
        ImageChromeState(
            album_mode=True,
            album_titles=("Root", "Album"),
            is_collection=True,
            album_images=12,
            album_folders=4,
            compare_count=0,
        ),
        translate,
    )
    assert album.heading == "image.page.root_title / Root / Album"
    assert album.heading_visible is True
    assert album.summary_key == "image.page.album_summary"
    assert dict(album.summary_args) == {"images": 12, "folders": 4}
    assert album.visible is True
    by_id = {action.action_id: action for action in album.secondary_actions}
    assert by_id["back"].visible is True
    assert by_id["add"].visible is True
    assert by_id["add"].enabled is True
    assert by_id["compare"].visible is True
    assert by_id["compare"].enabled is False
    assert by_id["compare"].tooltip_key == "compare.action_need"

    folder = build_image_chrome_model(
        ImageChromeState(album_mode=True, album_titles=("A",), is_collection=False),
        translate,
    )
    by_id = {action.action_id: action for action in folder.secondary_actions}
    assert by_id["add"].visible is False
    assert by_id["add"].enabled is False
