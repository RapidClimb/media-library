"""Helpers for modal dialogs that should not outlive their invocation."""

from __future__ import annotations


def exec_and_release(dialog) -> int:
    """Run a modal dialog and schedule its widget tree for deletion.

    Parented QDialogs survive ``exec()`` until their parent dies, so repeated
    opens would otherwise accumulate hidden widget trees. ``deleteLater`` is
    deferred until the event loop runs, which leaves the dialog's result
    attributes readable for the caller right after this function returns.
    Fake dialogs used by tests may not inherit QObject, hence the getattr.
    """
    try:
        return dialog.exec()
    finally:
        delete_later = getattr(dialog, "deleteLater", None)
        if callable(delete_later):
            delete_later()
