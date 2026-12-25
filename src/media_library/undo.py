"""Session-only undo tokens and operation receipts.

Undo tokens live in memory for the lifetime of one application session and are
never written to disk.  A token records the command type, affected item ids,
the before-state, the captured after-state and the owning domain revision.
Before undoing, the owning service re-checkes both the revision and the
after-state inside the database transaction, so a later write in the same
domain invalidates the old token instead of overwriting newer data.
"""

from __future__ import annotations

import logging
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal

from .collections import CollectionMutationResult, CollectionService
from .game_progress import GameProgressMutationResult, GameProgressService
from .playback.completion import CompletionMutationResult, PlaybackCompletion
from .reading_lists import ReadingListMutationResult, ReadingListsService
from .tagging import TagMutationResult, TagService

logger = logging.getLogger(__name__)

UNDO_TOKEN_LIMIT = 1


@dataclass(frozen=True, slots=True)
class OperationReceipt:
    """UI-agnostic result summary for one completed user command."""

    action: str
    success: int = 0
    skipped: int = 0
    failed: int = 0
    failures: tuple[tuple[str, int], ...] = ()
    undoable: bool = False
    undo_id: str | None = None
    retryable: bool = False
    args: tuple[tuple[str, str | int], ...] = ()

    def arg(self, key: str, default: str | int = "") -> str | int:
        return dict(self.args).get(key, default)

    @property
    def total(self) -> int:
        return self.success + self.skipped + self.failed


@dataclass(frozen=True, slots=True)
class UndoOutcome:
    ok: bool
    reason_key: str = ""


@dataclass(slots=True)
class UndoToken:
    id: str
    action: str
    domain: str
    domain_version: int
    affected_item_ids: tuple[int, ...]
    before: Any
    after: Any
    check_fn: Callable[[], str]
    undo_fn: Callable[[], bool]


def _new_token_id() -> str:
    return uuid.uuid4().hex[:12]


class UndoService(QObject):
    """Holds the latest (limited) session undo token; never persists or redoes."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None, *, limit: int = UNDO_TOKEN_LIMIT) -> None:
        super().__init__(parent)
        self._tokens: deque[UndoToken] = deque(maxlen=max(1, int(limit)))

    def push(self, token: UndoToken) -> UndoToken:
        self._tokens.append(token)
        self.changed.emit()
        return token

    def latest(self) -> UndoToken | None:
        return self._tokens[-1] if self._tokens else None

    def latest_for(self, undo_id: str | None) -> UndoToken | None:
        if not undo_id:
            return None
        token = self.latest()
        if token is not None and token.id == undo_id:
            return token
        return None

    def clear(self) -> None:
        if not self._tokens:
            return
        self._tokens.clear()
        self.changed.emit()

    def validate_latest(self) -> str:
        """Return '' when the latest token is still usable, else a reason key."""
        token = self.latest()
        if token is None:
            return "undo.error.unavailable"
        try:
            return token.check_fn()
        except Exception:
            logger.exception("Undo validation failed for %s", token.action)
            return "undo.error.changed"

    def undo_latest(self) -> UndoOutcome:
        token = self.latest()
        if token is None:
            return UndoOutcome(False, "undo.error.unavailable")
        try:
            reason = token.check_fn()
        except Exception:
            logger.exception("Undo validation failed for %s", token.action)
            reason = "undo.error.changed"
        if reason:
            return UndoOutcome(False, reason)
        try:
            restored = bool(token.undo_fn())
        except Exception:
            logger.exception("Undo failed for %s", token.action)
            return UndoOutcome(False, "undo.error.failed")
        if not restored:
            return UndoOutcome(False, "undo.error.changed")
        try:
            self._tokens.remove(token)
        except ValueError:  # pragma: no cover - defensive
            pass
        self.changed.emit()
        return UndoOutcome(True)


# --------------------------------------------------------------------------- token builders


def build_tag_token(service: TagService, result: TagMutationResult) -> UndoToken:
    action = {"add": "tag_add", "remove": "tag_remove", "replace": "tag_edit"}[result.action]
    return UndoToken(
        id=_new_token_id(),
        action=action,
        domain="tags",
        domain_version=result.revision,
        affected_item_ids=result.item_ids,
        before=result.before,
        after=result.after,
        check_fn=lambda: service.manual_tag_conflict(result),
        undo_fn=lambda: service.restore_manual_tag_snapshot(result),
    )


def build_collection_token(
    service: CollectionService, result: CollectionMutationResult
) -> UndoToken:
    return UndoToken(
        id=_new_token_id(),
        action=f"collection_{result.action}",
        domain="collections",
        domain_version=result.revision,
        affected_item_ids=result.item_ids,
        before=result.before,
        after=result.after,
        check_fn=lambda: service.collection_mutation_conflict(result),
        undo_fn=lambda: service.restore_collection_membership(result),
    )


def build_reading_list_token(
    service: ReadingListsService, result: ReadingListMutationResult
) -> UndoToken:
    return UndoToken(
        id=_new_token_id(),
        action=f"reading_list_{result.action}",
        domain="reading_lists",
        domain_version=result.revision,
        affected_item_ids=result.item_ids,
        before=result.before,
        after=result.after,
        check_fn=lambda: service.list_mutation_conflict(result),
        undo_fn=lambda: service.restore_list_membership(result),
    )


def build_completion_token(
    service: PlaybackCompletion, result: CompletionMutationResult
) -> UndoToken:
    return UndoToken(
        id=_new_token_id(),
        action=f"completion_{result.action}",
        domain="completion",
        domain_version=result.revision,
        affected_item_ids=result.item_ids,
        before=result.before,
        after=result.after,
        check_fn=lambda: service.completion_conflict(result),
        undo_fn=lambda: service.restore_completion_snapshot(result),
    )


def _game_progress_action(result: GameProgressMutationResult) -> str:
    if result.action == "set" and result.after:
        return f"game_progress_set_{result.after[0].status}"
    return "game_progress_clear"


def build_game_progress_token(
    service: GameProgressService, result: GameProgressMutationResult
) -> UndoToken:
    return UndoToken(
        id=_new_token_id(),
        action=_game_progress_action(result),
        domain="game_progress",
        domain_version=result.revision,
        affected_item_ids=result.item_ids,
        before=result.before,
        after=result.after,
        check_fn=lambda: service.progress_conflict(result),
        undo_fn=lambda: service.restore_progress_snapshot(result),
    )


# --------------------------------------------------------------------------- receipts


def tag_receipt(result: TagMutationResult, token: UndoToken | None) -> OperationReceipt:
    action = {"add": "tag_add", "remove": "tag_remove", "replace": "tag_edit"}[result.action]
    return OperationReceipt(
        action=action,
        success=result.success_count,
        skipped=result.skipped_count,
        failures=result.skipped_reasons,
        undoable=token is not None,
        undo_id=token.id if token is not None else None,
    )


def collection_receipt(
    result: CollectionMutationResult, token: UndoToken | None
) -> OperationReceipt:
    return OperationReceipt(
        action=f"collection_{result.action}",
        success=result.success_count,
        skipped=result.skipped_count,
        undoable=token is not None,
        undo_id=token.id if token is not None else None,
        args=(("name", result.collection_name),),
    )


def reading_list_receipt(
    result: ReadingListMutationResult, token: UndoToken | None
) -> OperationReceipt:
    return OperationReceipt(
        action=f"reading_list_{result.action}",
        success=result.success_count,
        skipped=result.skipped_count,
        undoable=token is not None,
        undo_id=token.id if token is not None else None,
        args=(("name", result.list_name),),
    )


def completion_receipt(
    result: CompletionMutationResult, token: UndoToken | None
) -> OperationReceipt:
    return OperationReceipt(
        action=f"completion_{result.action}",
        success=result.success_count,
        skipped=result.skipped_count,
        undoable=token is not None,
        undo_id=token.id if token is not None else None,
    )


def game_progress_receipt(
    result: GameProgressMutationResult, token: UndoToken | None
) -> OperationReceipt:
    return OperationReceipt(
        action=_game_progress_action(result),
        success=result.success_count,
        skipped=result.skipped_count,
        undoable=token is not None,
        undo_id=token.id if token is not None else None,
    )


def record_tag_change(
    service: TagService, undo: UndoService, result: TagMutationResult
) -> OperationReceipt:
    """Push an undo token only when rows actually changed, then build the receipt."""
    token: UndoToken | None = None
    if result.success_count > 0:
        token = undo.push(build_tag_token(service, result))
    return tag_receipt(result, token)


def record_collection_change(
    service: CollectionService, undo: UndoService, result: CollectionMutationResult
) -> OperationReceipt:
    token: UndoToken | None = None
    if result.success_count > 0:
        token = undo.push(build_collection_token(service, result))
    return collection_receipt(result, token)


def record_reading_list_change(
    service: ReadingListsService, undo: UndoService, result: ReadingListMutationResult
) -> OperationReceipt:
    """Push a queue token only when membership/order changed, then build the receipt."""
    token: UndoToken | None = None
    if result.success_count > 0:
        token = undo.push(build_reading_list_token(service, result))
    return reading_list_receipt(result, token)


def record_completion_change(
    service: PlaybackCompletion, undo: UndoService, result: CompletionMutationResult
) -> OperationReceipt:
    token: UndoToken | None = None
    if result.success_count > 0:
        token = undo.push(build_completion_token(service, result))
    return completion_receipt(result, token)


def record_game_progress_change(
    service: GameProgressService, undo: UndoService, result: GameProgressMutationResult
) -> OperationReceipt:
    token: UndoToken | None = None
    if result.success_count > 0:
        token = undo.push(build_game_progress_token(service, result))
    return game_progress_receipt(result, token)
