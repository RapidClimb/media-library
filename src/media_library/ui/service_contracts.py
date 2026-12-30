"""Narrow structural service contracts consumed by UI code.

Concrete services and test fakes are matched structurally: callers never need
to inherit these protocols, and ``SimpleNamespace``/fake objects keep working.
The protocols deliberately describe only the members the UI actually reads or
calls. They live beside the UI (not in domain modules) and are typing-only so
no Qt or runtime coupling is introduced.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from ..backup import (
        FullRestoreResult,
        MetadataImportPreview,
        MetadataImportResult,
        RestoreResult,
    )
    from ..collections import CollectionMember, CollectionRecord
    from ..library import LibraryItem
    from ..library.service_common import CatalogPage
    from ..metadata.covers import CoverState, ManualCoverRecord
    from ..metadata.models import MetadataCandidate
    from ..metadata.service import ApplyResult, EffectiveMetadata
    from ..mixed.models import MixedCollection, MixedMember
    from ..portable_metadata import PortableExportResult
    from ..settings import AppSettings
    from ..tag_models import ItemTag, Tag, TagMutationResult
    from ..user_data import UserDataSpec


class TranslatorText(Protocol):
    """Only the lookup method needed by pages/controllers rendering text."""

    def tr(self, key: str, **values: Any) -> str: ...


class TranslatorSettings(TranslatorText, Protocol):
    """Translation surface needed by settings/setup workflows."""

    @property
    def language(self) -> str: ...

    @property
    def available_languages(self) -> tuple[str, ...]: ...

    @staticmethod
    def native_name(language: str) -> str: ...

    def set_language(self, language: str) -> None: ...


class ThumbnailProvider(Protocol):
    """Thumbnail lookup used by cover/icon loaders."""

    def get_or_create(self, source_path: str | Path) -> Path | None: ...


class LibraryCatalogQuery(Protocol):
    """Read-only catalog query subset used by catalog/controller screens."""

    def query_items_page(
        self,
        category: str | None = None,
        query: str = "",
        *,
        tag_ids: Sequence[int] = (),
        excluded_tag_ids: Sequence[int] = (),
        tag_match: str = "any",
        favorites_only: bool = False,
        sort: str = "default",
        rating_min: int = 0,
        year_from: int | None = None,
        year_to: int | None = None,
        creator: str = "",
        artists: str = "",
        voice_actors: str = "",
        availability: str = "all",
        completion: str = "all",
        game_status: str = "all",
        include_mixed_hidden: bool = False,
        include_text: bool = True,
        limit: int = 500,
        offset: int = 0,
    ) -> CatalogPage: ...

    def list_items(
        self,
        category: str | None = None,
        query: str = "",
    ) -> list[LibraryItem]: ...

    def hidden_counts_by_category(self) -> dict[str, int]: ...


class CollectionCatalog(Protocol):
    """Collection lookup/badge subset needed by catalog screens."""

    @property
    def revision(self) -> int: ...

    def image_member_ids(self) -> set[int]: ...

    def list_collections(self) -> list[CollectionRecord]: ...

    def list_members(self, collection_id: int) -> list[CollectionMember]: ...


class MixedCatalog(Protocol):
    """Mixed-collection lookup/badge subset needed by catalog screens."""

    @property
    def revision(self) -> int: ...

    def library_item_memberships(self) -> dict[int, int]: ...

    def get_collection(self, collection_id: int) -> MixedCollection: ...

    def member_for_library_item(self, item_id: int) -> MixedMember | None: ...


class CatalogReadContext(Protocol):
    """Composite context used by ``CatalogController`` (read-only services)."""

    @property
    def library(self) -> LibraryCatalogQuery: ...

    @property
    def collections(self) -> CollectionCatalog: ...

    @property
    def mixed(self) -> MixedCatalog: ...

    @property
    def translator(self) -> TranslatorText: ...


class SettingsStoreContract(Protocol):
    """Persistence member needed by ``SettingsController``."""

    def save(
        self,
        settings: AppSettings,
        *,
        delete_missing_proxy_credentials: bool = False,
        delete_missing_tmdb_credential: bool = False,
    ) -> None: ...


class DlsiteNetworkSyncContract(Protocol):
    """Runtime metadata client network update hook."""

    def set_network(self, proxy_mode: str, proxy_url: str = "") -> None: ...


class SettingsContext(Protocol):
    """Composite context used by ``SettingsController``."""

    @property
    def settings_store(self) -> SettingsStoreContract: ...

    settings: AppSettings

    @property
    def translator(self) -> TranslatorSettings: ...

    @property
    def dlsite_sync(self) -> DlsiteNetworkSyncContract | None: ...


class BackupServiceContract(Protocol):
    """Backup/restore/export/import operations exposed in settings storage UI."""

    @property
    def backups_dir(self) -> Path: ...

    @property
    def exports_dir(self) -> Path: ...

    def backup_database(self, destination: Path | None = None) -> Path: ...

    def backup_full(
        self,
        destination: Path | None = None,
        *,
        specs: Sequence[UserDataSpec] | None = None,
    ) -> Path: ...

    def restore_database(self, source: Path) -> RestoreResult: ...

    def restore_full_backup(
        self,
        source: Path,
        *,
        specs: Sequence[UserDataSpec] | None = None,
    ) -> FullRestoreResult: ...

    def preview_metadata_import(self, source: Path) -> MetadataImportPreview: ...

    def import_metadata(self, source: Path) -> MetadataImportResult: ...

    def export_metadata(self, destination: Path | None = None) -> Path: ...

    def export_portable_metadata(
        self,
        destination: Path | None = None,
        *,
        archive: bool = False,
    ) -> PortableExportResult: ...


class MetadataServiceContract(Protocol):
    """Metadata service subset used by edit/batch/health dialogs."""

    def effective(self, item_id: int) -> EffectiveMetadata: ...

    def manual_fields(self, item_id: int) -> dict[str, str]: ...

    def apply_candidate(self, item_id: int, candidate: MetadataCandidate) -> ApplyResult: ...


class CoverServiceContract(Protocol):
    """Manual cover controls used by metadata dialogs."""

    def describe(self, item: Any) -> CoverState: ...

    def manual_cover_record(self, item_id: int) -> ManualCoverRecord | None: ...

    def set_manual_cover(self, item_id: int, source_path: str | Path) -> Path: ...

    def clear_manual_cover(self, item_id: int) -> bool: ...


class TagCatalogContract(Protocol):
    """Tag list/detail/manual-link subset used by UI dialogs."""

    def list_tags(self) -> list[Tag]: ...

    def tags_for_item(self, item_id: int) -> list[ItemTag]: ...

    def apply_manual_tag_change(
        self,
        item_ids: Sequence[int],
        tag_ids: Sequence[int],
        *,
        action: str,
    ) -> TagMutationResult: ...


if TYPE_CHECKING:
    from ..app import AppContext

    def _assert_production_services_conform(context: AppContext) -> None:
        """Compile-time-only probe kept in sync with ``AppContext`` attributes."""
        catalog_context: CatalogReadContext = context
        settings_context: SettingsContext = context
        library_query: LibraryCatalogQuery = context.library
        thumbnails: ThumbnailProvider = context.thumbnails
        backup: BackupServiceContract = context.backup_service
        metadata: MetadataServiceContract = context.metadata
        covers: CoverServiceContract = context.metadata_covers
        tags: TagCatalogContract = context.tags
        del (
            catalog_context,
            settings_context,
            library_query,
            thumbnails,
            backup,
            metadata,
            covers,
            tags,
        )
