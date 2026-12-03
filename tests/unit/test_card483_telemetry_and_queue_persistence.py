# -*- coding: utf-8 -*-
"""Regression tests for Card #483: SQLite telemetry/queue persistence & zero test pollution."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock


def test_hybrid_retrieval_telemetry_sqlite_persistence(tmp_path) -> None:
    from openviking.retrieve.hybrid_retriever import HybridRetrievalTelemetry

    db_file = tmp_path / "hybrid_telemetry.db"
    HybridRetrievalTelemetry.reset_instance()
    try:
        t1 = HybridRetrievalTelemetry.get_instance(db_path=db_file)
        t1.record(
            dense_count=5,
            sparse_count=3,
            fused_count=6,
            overlap_count=2,
            symbol_boost=True,
            latency_ms=12.5,
            dense_only=3,
            sparse_only=1,
        )
        HybridRetrievalTelemetry.reset_instance()
        t2 = HybridRetrievalTelemetry.get_instance(db_path=db_file)
        snap = t2.get_snapshot()
        assert snap.total_hybrid_queries == 1
        assert snap.dense_candidates_total == 5
        assert snap.sparse_candidates_total == 3
        assert snap.exact_symbol_boost_count == 1
    finally:
        HybridRetrievalTelemetry.reset_instance()


def test_retrieval_stats_collector_sqlite_persistence(tmp_path) -> None:
    from openviking.retrieve.retrieval_stats import RetrievalStatsCollector

    stats_path = tmp_path / "retrieval_stats.db"
    c1 = RetrievalStatsCollector(persistence_file=stats_path, auto_load=True)
    c1.record_query("memory", result_count=4, scores=[0.9, 0.8], latency_ms=15.0, rerank_used=True)
    c1.save_to_disk()

    c2 = RetrievalStatsCollector(persistence_file=stats_path, auto_load=True)
    d = c2._stats.to_dict()
    assert d["total_queries"] == 1
    assert d["total_results"] == 4
    assert d["rerank_used"] == 1
    assert not (tmp_path / "retrieval_stats.tmp").exists()


@pytest.mark.asyncio
async def test_semantic_queue_and_named_queue_persistence(tmp_path, monkeypatch) -> None:
    from openviking.storage.queuefs import semantic_queue as sq_mod
    from openviking.storage.queuefs.semantic_msg import SemanticMsg
    from openviking.storage.queuefs.named_queue import NamedQueue

    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    sq_mod._SEMANTIC_COALESCE_VERSION.clear()
    sq_mod._COALESCE_DB_INITIALIZED = False

    mock_agfs = MagicMock()
    mock_agfs.exists.return_value = True
    mock_agfs.write.return_value = None

    q1 = sq_mod.SemanticQueue(mock_agfs, "/queue", "semantic", dedupe_window_sec=10.0)
    assert q1._dedupe_window_sec == 10.0

    msg = SemanticMsg(
        uri="viking://user/default/memories/test",
        context_type="memory",
        coalesce_key="mem_key_1",
    )
    await q1.enqueue(msg)
    assert msg.coalesce_version == 1

    # Simulate restart: clear in-memory dict & flag, verify SQLite restores version 1 -> next is 2
    sq_mod._SEMANTIC_COALESCE_VERSION.clear()
    sq_mod._COALESCE_DB_INITIALIZED = False
    assert sq_mod.is_semantic_coalesce_stale("mem_key_1", 0) is False
    msg2 = SemanticMsg(
        uri="viking://user/default/memories/test",
        context_type="memory",
        coalesce_key="mem_key_1",
    )
    await q1.enqueue(msg2)
    assert msg2.coalesce_version == 2

    # NamedQueue stats persistence
    nq1 = NamedQueue(mock_agfs, "/queue", "test_q_483")
    nq1._on_process_success()
    nq1._on_process_requeue()
    nq2 = NamedQueue(mock_agfs, "/queue", "test_q_483")
    assert nq2._processed >= 1
    assert nq2._requeue_count >= 1


def test_bisection_sim_isolation_and_knowledge_hygiene_no_mock_filter() -> None:
    import openviking.session.memory.bisection_heal as bh
    from openviking.session.memory.bisection_sim import simulate_bisection_heal_run
    from openviking.retrieve.knowledge_hygiene import KnowledgeHygieneEngine

    assert "simulate_bisection_heal_run" not in getattr(bh, "__all__", [])
    assert not hasattr(bh, "simulate_bisection_heal_run")

    before = bh.get_extraction_heal_metrics()["bisection_heals_triggered"]
    simulate_bisection_heal_run(record_telemetry=False)
    after = bh.get_extraction_heal_metrics()["bisection_heals_triggered"]
    assert after == before

    engine = KnowledgeHygieneEngine()
    report = engine.inspect_items([{"uri": "viking://test/item_1", "status": "disputed"}])
    assert report.disputed_count == 1
