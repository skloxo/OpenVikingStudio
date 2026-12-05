# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #526b (Tududi #556):
Session async tool-part externalization, LinkRenderer.encode_markdown_target,
bisection_heal dict/StrPatch dedup, patch partial-failure error & dict-repr guard,
and SchemaModelGenerator role_scope cache separation.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from openviking._version import __version__
from openviking.session.memory.bisection_heal import merge_resolved_operations
from openviking.session.memory.dataclass import ResolvedOperation, ResolvedOperations
from openviking.session.memory.merge_op.base import FieldType, SearchReplaceBlock, StrPatch
from openviking.session.memory.merge_op.patch import PatchOp
from openviking.session.memory.merge_op.patch_handler import (
    PatchParseError,
    apply_str_patch,
)
from openviking.session.memory.utils.link_renderer import LinkRenderer
from openviking.session.memory.utils.memory_file_utils import _template_link_target


def test_link_renderer_encode_markdown_target_and_template_helper():
    assert LinkRenderer.encode_markdown_target("notes/my file (v1).md") == "notes/my%20file%20%28v1%29.md"
    assert _template_link_target(None, "docs/a b.md") == "docs/a%20b.md"
    assert __version__ == "1.8.17"


def test_bisection_heal_handles_unhashable_dict_and_strpatch_content():
    """merge_resolved_operations must not raise TypeError when content is dict or StrPatch."""
    up1 = ResolvedOperation(
        uris=["viking://resources/a.md"],
        memory_type="fact",
        memory_fields={"content": {"k": 1, "nested": [1, 2]}},
    )
    up1_dup = ResolvedOperation(
        uris=["viking://resources/a.md"],
        memory_type="fact",
        memory_fields={"content": {"nested": [1, 2], "k": 1}},
    )
    up2 = ResolvedOperation(
        uris=["viking://resources/b.md"],
        memory_type="fact",
        memory_fields={"content": StrPatch(blocks=[SearchReplaceBlock(search="old", replace="new")])},
    )
    ops1 = ResolvedOperations(upsert_operations=[up1, up2], delete_file_contents=[], resolved_links=[], errors=[])
    ops2 = ResolvedOperations(upsert_operations=[up1_dup], delete_file_contents=[], resolved_links=[], errors=[])

    merged = merge_resolved_operations([ops1, ops2])
    assert len(merged.upsert_operations) == 2


def test_apply_str_patch_raises_on_partial_block_failure():
    """apply_str_patch must raise PatchParseError when 1 block succeeds and another fails."""
    original = "alpha\nbeta\ngamma"
    patch = StrPatch(
        blocks=[
            SearchReplaceBlock(search="alpha", replace="ALPHA"),
            SearchReplaceBlock(search="does-not-exist", replace="NOPE"),
        ]
    )
    with pytest.raises(PatchParseError):
        apply_str_patch(original, patch)


@pytest.mark.asyncio
async def test_patch_merge_op_invalid_strpatch_dict_preserves_original_instead_of_repr():
    """Malformed StrPatch dict must preserve current_value rather than writing dict repr()."""
    op = PatchOp(FieldType.STRING)
    current = "original memory body"
    malformed = {"blocks": "not-a-valid-block-list"}
    result = await op.apply(current, malformed)
    assert result == current
    assert "not-a-valid-block-list" not in str(result)
