# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #526a (Tududi #555):
StreamingMemoryUpdater close eviction & delete_files fast_path guard,
ToolResultStore UTC created_at prune ordering, and graph_view XSS/double-escape fixes.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openviking._version import __version__
from openviking.session.memory import graph_view
from openviking.session.memory import streaming_memory_updater as smu_mod
from openviking.session.tool_result_store import ToolResultStore
from openviking.utils.singleton_registry import KeyedSingletonRegistry


@pytest.mark.asyncio
async def test_streaming_memory_updater_close_evicts_from_registry():
    """Closing a StreamingMemoryUpdater must evict it so the next get_or_create builds a fresh instance."""
    key = ("acc-526a", "usr-526a")
    fake_registry = MagicMock()
    smu_mod._streaming_memory_updater_registry.clear()
    try:
        u1 = await smu_mod.get_streaming_memory_updater(
            key=key,
            registry=fake_registry,
            vikingdb=None,
        )
        assert u1.closed is False
        await u1.close()
        assert u1.closed is True
        assert smu_mod._streaming_memory_updater_registry.get(key) is None

        u2 = await smu_mod.get_streaming_memory_updater(
            key=key,
            registry=fake_registry,
            vikingdb=None,
        )
        assert u2 is not u1
        assert u2.closed is False
        await u2.close()
    finally:
        smu_mod._streaming_memory_updater_registry.clear()


def test_keyed_singleton_registry_remove_value():
    reg: KeyedSingletonRegistry[str, object] = KeyedSingletonRegistry()
    obj = object()
    reg.get_or_create("k1", lambda: obj)
    reg.get_or_create("k2", lambda: obj)
    assert len(reg) == 2
    removed = reg.remove_value(obj)
    assert removed == 2
    assert len(reg) == 0


def test_streaming_memory_updater_disables_fast_path_when_deletes_present():
    """Source guard: delete_count > 0 must disable fast_path before classify_memory_merge_mode."""
    src = Path(smu_mod.__file__).read_text(encoding="utf-8")
    assert 'elif delete_count > 0:' in src
    assert 'fast_path, fast_path_reason = False, "has_deletes"' in src


@pytest.mark.asyncio
async def test_tool_result_store_prune_sorts_by_utc_created_at_ascending():
    """prune(max_entries=1) must delete oldest entries first regardless of input order."""
    fake_fs = MagicMock()
    deleted_uris: list[str] = []

    async def fake_rm(uri: str, recursive: bool = True, ctx=None):
        deleted_uris.append(uri)

    fake_fs.rm = AsyncMock(side_effect=fake_rm)
    store = ToolResultStore(
        viking_fs=fake_fs,
        session_uri="viking://session/s526a",
        session_id="s526a",
        ctx=SimpleNamespace(),
    )
    entries = {
        "tool_results": [
            {"tool_result_id": "tr_newest", "created_at": "2026-12-05T12:00:00Z"},
            {"tool_result_id": "tr_oldest", "created_at": "2026-12-01T08:00:00Z"},
            {"tool_result_id": "tr_middle", "created_at": "2026-12-03T10:00:00+00:00"},
        ]
    }
    with patch.object(store, "list", AsyncMock(return_value=entries)):
        res = await store.prune(max_entries=1)

    assert res["pruned_ids"] == ["tr_oldest", "tr_middle"]
    assert len(deleted_uris) == 2


def test_graph_view_blocks_unsafe_url_schemes_and_avoids_edge_double_escape():
    """renderMarkdown must block javascript:/data: links and showEdgeDetails must not double-escape."""
    src = Path(graph_view.__file__).read_text(encoding="utf-8")
    assert "const isSafeHref = /^(https?:\\/\\/|viking:\\/\\/|\\.\\.?\\/|\\/)/i.test(trimmedHref);" in src
    assert "if (!isSafeHref)" in src
    assert "escapeHtml(edge.description" not in src
    assert __version__ == "1.8.16"
