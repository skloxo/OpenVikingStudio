"""Unit tests for semantic_coordinator settle/defer anti-spin behavior (#781)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from openviking.storage.queuefs.semantic_coordinator import (
    _compute_defer_backoff,
    settle_or_defer_coordinator,
)
from openviking.storage.queuefs.semantic_msg import SemanticMsg
from openviking.telemetry.request_wait_tracker import RequestWaitTracker


class _FakeLockScope:
    def __init__(self, *, owned: bool = True):
        self.lock = {"id": "lease-1"}
        self._owned = owned
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _FakeProcessor:
    def __init__(self, max_concurrent_llm: int = 32):
        self.max_concurrent_llm = max_concurrent_llm
        self._active_coordinators = 0
        self.reenqueued: list[tuple[SemanticMsg, bool]] = []

    async def _enqueue_semantic_retry(self, q, m, scope) -> None:
        await q.enqueue(m)

    async def _reenqueue_semantic_msg(self, msg, *, enqueue=None, log_debug: bool = False) -> None:
        self.reenqueued.append((msg, log_debug))


@pytest.mark.asyncio
async def test_coordinator_skips_requeue_when_only_embeddings_pending():
    tracker = RequestWaitTracker()
    tid = "req-embed-only-781"
    tracker.register_request(tid)
    tracker.register_semantic_root(tid, "coord-1")
    tracker.register_embedding_root(tid, "emb-1")
    try:
        assert tracker.is_complete_except(tid, "coord-1") is False
        assert tracker.has_pending_semantic_except(tid, "coord-1") is False

        proc = _FakeProcessor(max_concurrent_llm=1)
        lock_scope = _FakeLockScope()
        msg = SemanticMsg(
            uri="viking://resources/demo.md",
            context_type="resource",
            telemetry_id=tid,
            wait_for_request_completion=True,
        )
        msg.id = "coord-1"

        deferred = await settle_or_defer_coordinator(proc, msg, lock_scope, tracker)
        assert deferred is False
        assert proc.reenqueued == []
        assert lock_scope.closed is False
    finally:
        tracker.cleanup(tid)


@pytest.mark.asyncio
async def test_coordinator_waits_in_memory_without_requeue_when_concurrent():
    tracker = RequestWaitTracker()
    tid = "req-concurrent-wait-781"
    tracker.register_request(tid)
    tracker.register_semantic_root(tid, "coord-1")
    tracker.register_semantic_root(tid, "sibling-1")
    try:
        proc = _FakeProcessor(max_concurrent_llm=8)
        lock_scope = _FakeLockScope()
        msg = SemanticMsg(
            uri="viking://resources/demo.md",
            context_type="resource",
            telemetry_id=tid,
            wait_for_request_completion=True,
        )
        msg.id = "coord-1"

        async def _finish_sibling():
            await asyncio.sleep(0.03)
            tracker.mark_semantic_done(tid, "sibling-1")

        finisher = asyncio.create_task(_finish_sibling())
        deferred = await settle_or_defer_coordinator(
            proc, msg, lock_scope, tracker, poll_interval=0.01, max_in_memory_wait_s=1.0
        )
        await finisher

        assert deferred is False
        assert proc.reenqueued == []
        assert proc._active_coordinators == 0
    finally:
        tracker.cleanup(tid)


@pytest.mark.asyncio
async def test_coordinator_defers_with_backoff_on_single_worker(monkeypatch):
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("openviking.storage.queuefs.semantic_coordinator.asyncio.sleep", _fake_sleep)

    tracker = SimpleNamespace(
        is_complete_except=lambda tid, rid: False,
        has_pending_semantic_except=lambda tid, rid: True,
    )
    proc = _FakeProcessor(max_concurrent_llm=1)
    lock_scope = _FakeLockScope()
    msg = SemanticMsg(
        uri="viking://resources/demo.md",
        context_type="resource",
        telemetry_id="req-single-781",
        wait_for_request_completion=True,
        coalesce_version=3,
    )
    msg.id = "coord-1"

    deferred = await settle_or_defer_coordinator(proc, msg, lock_scope, tracker)
    assert deferred is True
    assert sleeps == [1.0]
    assert len(proc.reenqueued) == 1
    assert proc.reenqueued[0][1] is True
    assert lock_scope.closed is True


def test_compute_defer_backoff_progression():
    versions = [1, 2, 3, 4, 10]
    expected = [0.25, 0.5, 1.0, 2.0, 2.0]
    for ver, exp in zip(versions, expected):
        msg = SemanticMsg(uri="viking://resources/a.md", context_type="resource", coalesce_version=ver)
        assert _compute_defer_backoff(msg) == exp
