"""Metadata framework: fields, provider candidates, and manual overrides."""

from .models import (
    METADATA_FIELD_MAX_LENGTHS,
    METADATA_FIELDS,
    EffectiveMetadata,
    MetadataCandidate,
    MetadataError,
    MetadataLink,
    MetadataQuery,
    MetadataValidationError,
)
from .providers import (
    DlsiteProvider,
    MetadataMatcher,
    MetadataProvider,
    MetadataProviderRegistry,
    PlaceholderProvider,
    ProviderStatus,
    default_registry,
    dlsite_product_url,
    extract_rj_codes,
)
from .service import ApplyResult, MetadataService

__all__ = [
    "METADATA_FIELD_MAX_LENGTHS",
    "METADATA_FIELDS",
    "ApplyResult",
    "DlsiteProvider",
    "EffectiveMetadata",
    "MetadataCandidate",
    "MetadataError",
    "MetadataLink",
    "MetadataMatcher",
    "MetadataProvider",
    "MetadataProviderRegistry",
    "MetadataQuery",
    "MetadataService",
    "MetadataValidationError",
    "PlaceholderProvider",
    "ProviderStatus",
    "default_registry",
    "dlsite_product_url",
    "extract_rj_codes",
]
