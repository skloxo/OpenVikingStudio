"""Unit tests for read-only graph blast radius preview (#627)."""

from __future__ import annotations

from pathlib import Path

from openviking.service.blast_radius import analyze_blast_radius
from openviking.service.memory_lifecycle_fsm import (
    MemoryLifecycleRecord,
    MemoryLifecycleStore,
    MemoryStatus,
)
from openviking.service.relation_service import RelationService
from openviking.storage.relations_store import RelationStore


def test_blast_radius_isolated_node_is_low_risk(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "rel_low.db")
    lc_store = MemoryLifecycleStore(db_path=str(tmp_path / "lc_low.db"))

    report = analyze_blast_radius(
        ["viking://resources/orphan"],
        operation="archive",
        relation_store=rel_store,
        lifecycle_store=lc_store,
    )
    assert report.risk_level == "low"
    assert report.requires_confirmation is False
    assert report.affected_uris_count == 1
    assert report.broken_inbound_links == []


def test_blast_radius_constraint_breaks_and_bitemporal_filter(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "rel_crit.db")
    lc_store = MemoryLifecycleStore(db_path=str(tmp_path / "lc_crit.db"))

    core_uri = "viking://resources/core_rule"
    lc_store.save_record(MemoryLifecycleRecord(uri=core_uri, status=MemoryStatus.ACTIVE))

    rel_store.add_link("viking://resources/step1", core_uri, reason="must obey", link_type="requires")
    rel_store.add_link("viking://resources/step2", core_uri, reason="depends", link_type="depends_on")
    # Invalidated edge must NOT count toward current blast radius
    rel_store.add_link("viking://resources/old_step", core_uri, reason="old", link_type="requires")
    rel_store.invalidate_link("viking://resources/old_step", core_uri, now_ts=100.0)

    report = analyze_blast_radius(
        [core_uri],
        operation="delete",
        relation_store=rel_store,
        lifecycle_store=lc_store,
    )
    assert report.active_memories_affected == 1
    assert report.constraint_breaks_count == 2
    assert report.risk_level == "critical"
    assert report.requires_confirmation is True
    assert len(report.broken_inbound_links) == 2


def test_blast_radius_threshold_exceeded_and_read_only(tmp_path: Path) -> None:
    rel_store = RelationStore(db_path=tmp_path / "rel_thresh.db")
    svc = RelationService(store=rel_store)

    target = "viking://resources/hub"
    for i in range(4):
        rel_store.add_link(f"viking://resources/child_{i}", target, reason="ref", link_type="related_to")

    before_count = rel_store.count_links()
    report = svc.preview_blast_radius([target], operation="mv", max_affected=3)
    after_count = rel_store.count_links()

    assert before_count == after_count == 4
    assert report["affected_uris_count"] == 5
    assert report["risk_level"] == "high"
    assert report["requires_confirmation"] is True
