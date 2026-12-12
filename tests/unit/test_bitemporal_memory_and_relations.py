"""Unit tests for bi-temporal memory lifecycle and non-destructive relation invalidation (#624)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from openviking.server.identity import RequestContext, Role
from openviking.service.memory_lifecycle_fsm import (
    LifecycleTransitionEvent,
    MemoryLifecycleFSM,
    MemoryLifecycleRecord,
    MemoryLifecycleStore,
    MemoryStatus,
)
from openviking.service.relation_service import RelationService
from openviking.storage.relations_store import RelationStore


def test_legacy_lifecycle_db_migrates_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_lifecycle.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE memory_lifecycle (
                uri TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                superseded_by TEXT,
                supersedes_uri TEXT,
                disputed_reason TEXT,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO memory_lifecycle VALUES (?, ?, ?, ?, ?, ?)",
            ("viking://mem/legacy", "active", None, None, None, 1000.0),
        )
        conn.commit()

    store = MemoryLifecycleStore(db_path=str(db_path))
    rec = store.get_record("viking://mem/legacy")
    assert rec is not None
    assert rec.valid_from == 1000.0
    assert rec.valid_to is None
    assert rec.ingest_time == 1000.0
    assert rec.is_valid_at(1500.0) is True


def test_lifecycle_supersede_sets_valid_to_and_reverts(tmp_path: Path) -> None:
    store = MemoryLifecycleStore(db_path=str(tmp_path / "lifecycle.db"))
    old_rec = MemoryLifecycleRecord(
        uri="viking://mem/v1",
        status=MemoryStatus.ACTIVE,
        updated_at=100.0,
        valid_from=100.0,
        ingest_time=100.0,
    )
    store.save_record(old_rec)

    updated_old, new_rec = MemoryLifecycleFSM.link_superseded_pair(
        old_record=old_rec,
        new_uri="viking://mem/v2",
        reason="migrated to 2080Ti",
        now_ts=200.0,
        store=store,
    )
    assert updated_old.status == MemoryStatus.SUPERSEDED
    assert updated_old.valid_from == 100.0
    assert updated_old.valid_to == 200.0
    assert updated_old.is_valid_at(150.0) is True
    assert updated_old.is_valid_at(200.0) is False

    assert new_rec.status == MemoryStatus.ACTIVE
    assert new_rec.valid_from == 200.0
    assert new_rec.valid_to is None
    assert new_rec.is_valid_at(250.0) is True

    reverted = MemoryLifecycleFSM.transition(
        record=updated_old,
        event=LifecycleTransitionEvent.REVERT,
        now_ts=300.0,
        store=store,
    )
    assert reverted.status == MemoryStatus.ACTIVE
    assert reverted.valid_to is None
    assert reverted.is_valid_at(350.0) is True


def test_legacy_relations_db_migrates_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_relations.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE relations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_uri TEXT NOT NULL,
                to_uri TEXT NOT NULL,
                reason TEXT DEFAULT '',
                link_type TEXT DEFAULT 'related_to',
                weight REAL DEFAULT 1.0,
                created_at REAL NOT NULL,
                UNIQUE(from_uri, to_uri)
            )
            """
        )
        conn.execute(
            "INSERT INTO relations (from_uri, to_uri, reason, link_type, weight, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("viking://svc/cpa", "viking://node/3070", "legacy host", "runs_on", 1.0, 500.0),
        )
        conn.commit()

    store = RelationStore(db_path=db_path)
    outbound = store.get_outbound("viking://svc/cpa")
    assert len(outbound) == 1
    assert outbound[0]["valid_from"] == 500.0
    assert outbound[0]["valid_to"] is None
    assert outbound[0]["ingest_time"] == 500.0


def test_relations_supersede_and_as_of_time_travel(tmp_path: Path) -> None:
    store = RelationStore(db_path=tmp_path / "relations.db")
    store.add_link(
        "viking://svc/cpa",
        "viking://node/3070",
        reason="initial deploy",
        link_type="runs_on",
        valid_from=100.0,
    )
    store.supersede_relation(
        "viking://svc/cpa",
        "viking://node/2080ti",
        link_type="runs_on",
        reason="migrated to 2080Ti",
        now_ts=200.0,
    )

    # Default query returns only currently active edge
    current = store.get_outbound("viking://svc/cpa")
    assert [r["uri"] for r in current] == ["viking://node/2080ti"]
    assert store.count_links() == 1
    assert store.count_links(include_invalid=True) == 2

    # Time-travel query before migration returns historical edge
    past = store.get_outbound("viking://svc/cpa", as_of=150.0)
    assert [r["uri"] for r in past] == ["viking://node/3070"]

    # Audit query returns both active and invalidated edges
    audit = store.get_outbound("viking://svc/cpa", include_invalid=True)
    assert len(audit) == 2
    by_uri = {r["uri"]: r for r in audit}
    assert by_uri["viking://node/3070"]["valid_to"] == 200.0
    assert by_uri["viking://node/3070"]["invalidated_by"] == "viking://node/2080ti"
    assert by_uri["viking://node/2080ti"]["valid_to"] is None


@pytest.mark.asyncio
async def test_relation_service_unlink_non_destructive(tmp_path: Path) -> None:
    store = RelationStore(db_path=tmp_path / "relations_svc.db")
    svc = RelationService(store=store)
    ctx = RequestContext(user="tester", role=Role.USER)

    await svc.link("viking://resources/a/1", "viking://resources/b/2", ctx=ctx, reason="dep", link_type="depends_on")
    assert len(await svc.relations("viking://resources/a/1", ctx=ctx)) == 1

    removed = await svc.unlink("viking://resources/a/1", "viking://resources/b/2", ctx=ctx)
    assert removed is True
    assert await svc.relations("viking://resources/a/1", ctx=ctx) == []

    # Preserved for audit
    audit = await svc.relations("viking://resources/a/1", ctx=ctx, include_invalid=True)
    assert len(audit) == 1
    assert audit[0]["valid_to"] is not None
