# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Regression tests for #481: SQLite-backed DLQStore & dynamic KnowledgeDeskManager."""

from __future__ import annotations

from pathlib import Path

from openviking.retrieve.read_write_decoupling import KnowledgeDeskManager
from openviking.storage.bm25_fts_index import BM25FTSIndex
from openviking.storage.queuefs.dlq_manager import DLQManager
from openviking.storage.queuefs.queue_types import DLQStore
from openviking.storage.relations_store import RelationStore


def test_dlq_store_persists_across_restart_and_retry(tmp_path: Path) -> None:
    db_path = str(tmp_path / "dlq_restart.db")
    mgr1 = DLQManager(db_path=db_path)
    store1 = DLQStore(queue_name="embedding_q", dlq_manager=mgr1)

    e1 = store1.record("boom-1", {"uri": "viking://resources/doc1.md", "account_id": "default"})
    e2 = store1.record("boom-nonretryable", None)
    assert e1["retryable"] is True
    assert e2["retryable"] is False

    # Simulate process restart with fresh DLQManager & DLQStore instances
    mgr2 = DLQManager(db_path=db_path)
    store2 = DLQStore(queue_name="embedding_q", dlq_manager=mgr2)

    entries = store2.get_entries()
    assert len(entries) == 2

    candidates = store2.get_retry_candidates()
    assert len(candidates) == 1
    assert candidates[0]["id"] == e1["id"]

    store2.mark_retried(e1["id"], "new_msg_999")
    assert store2.get_retry_candidates() == []
    all_entries = store2.get_entries(include_retried=True)
    retried = [e for e in all_entries if e["id"] == e1["id"]][0]
    assert retried["retried"] is True
    assert retried["retry_count"] == 1
    assert retried["new_msg_id"] == "new_msg_999"

    deleted = store2.clear()
    assert deleted == 2
    assert store2.get_entries(include_retried=True) == []


def test_knowledge_desk_loads_real_stores_and_no_static_seed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    BM25FTSIndex.reset_instance()
    RelationStore.reset_instance()
    KnowledgeDeskManager.reset_instance()

    # 1. Empty stores -> 0 nodes (no hardcoded root_openviking)
    desk = KnowledgeDeskManager.get_instance()
    stats = desk.get_stats()
    assert stats.total_nodes == 0
    assert desk.get_serving_navigator().get_node("root_openviking") is None

    # 2. Populate real BM25 & RelationStore -> reload_from_stores() builds real topology
    BM25FTSIndex.get_instance().index_document(
        uri="viking://resources/guides/setup.md",
        title="Setup Guide",
        content="Real content",
    )
    RelationStore.get_instance().add_link(
        "viking://memories/fact1.md",
        "viking://resources/guides/setup.md",
        reason="references setup",
    )

    new_stats = desk.reload_from_stores()
    assert new_stats.total_nodes >= 4  # root + resources/memories categories + 2 URIs
    nav = desk.get_serving_navigator()
    assert nav.get_node("root") is not None
    assert nav.get_node("cat_resources") is not None
    assert nav.get_node("cat_memories") is not None

    BM25FTSIndex.reset_instance()
    RelationStore.reset_instance()
    KnowledgeDeskManager.reset_instance()
