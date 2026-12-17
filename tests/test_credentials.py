from __future__ import annotations

import sys

import pytest

from media_library.credentials import (
    CredentialError,
    MemoryCredentialStore,
    UnavailableCredentialStore,
    WindowsCredentialStore,
)


def test_memory_store_round_trips_and_deletes() -> None:
    store = MemoryCredentialStore()
    assert store.get("name") is None
    store.set("name", "value")
    assert store.get("name") == "value"
    store.set("name", "other")
    assert store.get("name") == "other"
    store.delete("name")
    assert store.get("name") is None
    store.delete("name")
    with pytest.raises(ValueError):
        store.set("name", "")


def test_unavailable_store_reads_nothing_and_rejects_writes() -> None:
    store = UnavailableCredentialStore()
    assert store.get("name") is None
    store.delete("name")
    with pytest.raises(CredentialError):
        store.set("name", "value")


class _FakeApi:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.values[target] = secret

    def read(self, target: str) -> str | None:
        return self.values.get(target)

    def delete(self, target: str) -> None:
        self.values.pop(target, None)


@pytest.mark.skipif(sys.platform != "win32", reason="WindowsCredentialStore needs Windows")
def test_windows_store_round_trips_through_prefixed_targets() -> None:
    api = _FakeApi()
    store = WindowsCredentialStore(prefix="MediaLibrary-test/", api=api)
    assert store.get("tmdb") is None
    store.set("tmdb", "κλειδί-秘密-value")
    assert api.values == {"MediaLibrary-test/tmdb": "κλειδί-秘密-value"}
    assert store.get("tmdb") == "κλειδί-秘密-value"
    store.delete("tmdb")
    assert store.get("tmdb") is None
    store.delete("tmdb")


@pytest.mark.skipif(sys.platform != "win32", reason="WindowsCredentialStore needs Windows")
def test_windows_store_validates_names_and_sizes() -> None:
    store = WindowsCredentialStore(api=_FakeApi())
    with pytest.raises(ValueError):
        store.get(" ")
    with pytest.raises(ValueError):
        store.set("name", "")
    with pytest.raises(CredentialError):
        store.set("name", "x" * 3000)
