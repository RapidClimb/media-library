"""Tag management with DLsite-style kinds and separate manual / metadata links."""

from __future__ import annotations

from .tag_base import TagServiceBase as TagServiceBase
from .tag_catalog import TagCatalogMixin as TagCatalogMixin
from .tag_links import TagLinksMixin as TagLinksMixin
from .tag_models import _COLOR_RE as _COLOR_RE
from .tag_models import _UNSET as _UNSET
from .tag_models import DEFAULT_TAG_COLOR as DEFAULT_TAG_COLOR
from .tag_models import TAG_COLOR_CHOICES as TAG_COLOR_CHOICES
from .tag_models import TAG_KIND_SOURCE as TAG_KIND_SOURCE
from .tag_models import TAG_KINDS as TAG_KINDS
from .tag_models import TAG_NAME_MAX_LENGTH as TAG_NAME_MAX_LENGTH
from .tag_models import TAG_ORIGINS as TAG_ORIGINS
from .tag_models import ItemTag as ItemTag
from .tag_models import Tag as Tag
from .tag_models import TagError as TagError
from .tag_models import TagManualRow as TagManualRow
from .tag_models import TagMergeResult as TagMergeResult
from .tag_models import TagMutationResult as TagMutationResult
from .tag_models import _kind_rank as _kind_rank
from .tag_models import _Unset as _Unset
from .tag_models import _utc_now as _utc_now
from .tag_models import descendant_tag_sets as descendant_tag_sets
from .tag_models import order_tag_tree as order_tag_tree
from .tag_models import validate_tag_alias as validate_tag_alias
from .tag_models import validate_tag_color as validate_tag_color
from .tag_models import validate_tag_kind as validate_tag_kind
from .tag_models import validate_tag_name as validate_tag_name


class TagService(TagCatalogMixin, TagLinksMixin):
    """Persists tags and their item associations; never touches media files."""
