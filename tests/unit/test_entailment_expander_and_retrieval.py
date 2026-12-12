"""Unit tests for constraint-preserving entailment expansion (#626)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from openviking.retrieve.entailment_expander import expand_entailed_constraints
from openviking.retrieve.hybrid_retriever import HybridRetriever
from openviking.service.memory_lifecycle_fsm import (
    MemoryLifecycleRecord,
    MemoryLifecycleStore,
    MemoryStatus,
)
from openviking.storage.relations_store import RelationStore


def test_expand_entailed_constraints_multi_hop_and_filters_related_to(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "relations.db")
    lc_store = MemoryLifecycleStore(db_path=str(tmp_path / "lifecycle.db"))

    rel_store.add_link("viking://resources/a", "viking://resources/b", reason="must check B", link_type="requires")
    rel_store.add_link("viking://resources/b", "viking://resources/c", reason="depends on C", link_type="depends_on")
    rel_store.add_link("viking://resources/a", "viking://resources/noise", reason="weak link", link_type="related_to")

    res = expand_entailed_constraints(
        ["viking://resources/a"],
        relation_store=rel_store,
        lifecycle_store=lc_store,
        max_hops=2,
        max_extra=5,
    )
    uris = [r.uri for r in res]
    assert uris == ["viking://resources/b", "viking://resources/c"]
    assert res[0].hop == 1
    assert res[1].hop == 2
    assert "viking://resources/noise" not in uris


def test_expand_entailed_constraints_cycle_cap_and_bitemporal_skip(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "relations_cycle.db")
    lc_store = MemoryLifecycleStore(db_path=str(tmp_path / "lifecycle_cycle.db"))

    # Cycle A <-> B
    rel_store.add_link("viking://resources/a", "viking://resources/b", reason="req B", link_type="requires")
    rel_store.add_link("viking://resources/b", "viking://resources/a", reason="req A", link_type="requires")
    # Invalidated constraint edge (must not be expanded)
    rel_store.add_link("viking://resources/a", "viking://resources/old_rule", reason="old", link_type="constrains")
    rel_store.invalidate_link("viking://resources/a", "viking://resources/old_rule", now_ts=100.0)
    # Superseded target node (must be skipped)
    rel_store.add_link("viking://resources/a", "viking://resources/dead_node", reason="dead", link_type="requires")
    lc_store.save_record(
        MemoryLifecycleRecord(
            uri="viking://resources/dead_node",
            status=MemoryStatus.SUPERSEDED,
            superseded_by="viking://resources/b",
        )
    )

    res = expand_entailed_constraints(
        ["viking://resources/a"],
        relation_store=rel_store,
        lifecycle_store=lc_store,
        max_hops=3,
        max_extra=5,
    )
    assert [r.uri for r in res] == ["viking://resources/b"]


@pytest.mark.asyncio
async def test_hybrid_retriever_preserves_entailment_beyond_limit(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "relations_hr.db")
    lc_store = MemoryLifecycleStore(db_path=str(tmp_path / "lifecycle_hr.db"))
    rel_store.add_link(
        "viking://resources/step1",
        "viking://resources/guardrail",
        reason="必须先检查熔断红线",
        link_type="requires",
    )

    bm25_mock = MagicMock()
    bm25_mock.search.return_value = []
    retriever = HybridRetriever(bm25_index=bm25_mock)

    dense_candidates = [
        {"uri": "viking://resources/step1", "score": 0.95, "abstract": "执行发布流程"},
        {"uri": "viking://resources/other", "score": 0.80, "abstract": "其他无关文档"},
    ]

    with patch("openviking.storage.relations_store.RelationStore.get_instance", return_value=rel_store), \
         patch("openviking.service.memory_lifecycle_fsm.MemoryLifecycleStore.get_instance", return_value=lc_store), \
         patch("openviking.service.memory_lifecycle_fsm.get_lifecycle_records_batch", return_value={}):
        results = await retriever.retrieve_hybrid(
            query="发布流程",
            dense_candidates=dense_candidates,
            limit=1,
            preserve_entailment=True,
        )

    assert [r.uri for r in results] == ["viking://resources/step1", "viking://resources/guardrail"]
    assert results[1].origin == "entailment_constraint"
    assert results[1].extra_metadata["entailed_from"] == "viking://resources/step1"
    assert results[1].extra_metadata["constraint_link_type"] == "requires"
