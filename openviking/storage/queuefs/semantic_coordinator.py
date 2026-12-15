# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Coordinator settle/defer helper to avoid Semantic queue spin-requeue storms."""

from __future__ import annotations

import asyncio
from typing import Any

from openviking.storage.queuefs.semantic_lock import SemanticLockScope
from openviking.storage.queuefs.semantic_msg import SemanticMsg

_DEFAULT_POLL_INTERVAL_S = 0.05
_DEFAULT_MAX_IN_MEMORY_WAIT_S = 30.0
_BACKOFF_BASE_S = 0.25
_BACKOFF_MAX_S = 2.0


def _compute_defer_backoff(msg: SemanticMsg) -> float:
    """Compute bounded exponential backoff (0.25s -> 0.5s -> 1.0s -> 2.0s)."""
    retry_idx = max(getattr(msg, "coalesce_version", 1) - 1, 0)
    return min(_BACKOFF_BASE_S * (2 ** min(retry_idx, 3)), _BACKOFF_MAX_S)


def _has_pending_semantic(tracker: Any, telemetry_id: str, root_id: str) -> bool:
    has_semantic_fn = getattr(tracker, "has_pending_semantic_except", None)
    if callable(has_semantic_fn):
        return bool(has_semantic_fn(telemetry_id, root_id))
    return not bool(tracker.is_complete_except(telemetry_id, root_id))


async def settle_or_defer_coordinator(
    processor: Any,
    msg: SemanticMsg,
    semantic_lock: SemanticLockScope,
    tracker: Any,
    *,
    poll_interval: float = _DEFAULT_POLL_INTERVAL_S,
    max_in_memory_wait_s: float = _DEFAULT_MAX_IN_MEMORY_WAIT_S,
) -> bool:
    """Wait in-memory when concurrency permits; otherwise backoff and re-enqueue.

    Returns True if the coordinator message was re-enqueued and the caller should
    return early; returns False when the caller can proceed directly to embedding
    drain and lock release.
    """
    if not msg.wait_for_request_completion:
        return False
    if tracker.is_complete_except(msg.telemetry_id, msg.id):
        return False
    if not _has_pending_semantic(tracker, msg.telemetry_id, msg.id):
        # All sibling semantic roots are done; only embeddings remain on a
        # separate worker thread, so proceed directly to wait_for_embeddings().
        return False

    stop_waiting = getattr(processor, "_embedding_worker_stopped", None)
    max_concurrent = max(int(getattr(processor, "max_concurrent_llm", 1)), 1)
    max_in_memory_slots = max_concurrent // 2
    active = int(getattr(processor, "_active_coordinators", 0))

    if max_concurrent > 1 and active < max_in_memory_slots:
        processor._active_coordinators = active + 1
        try:
            deadline = asyncio.get_running_loop().time() + max_in_memory_wait_s
            while _has_pending_semantic(tracker, msg.telemetry_id, msg.id):
                if stop_waiting is not None and stop_waiting():
                    break
                if asyncio.get_running_loop().time() >= deadline:
                    break
                await asyncio.sleep(poll_interval)
            if not _has_pending_semantic(tracker, msg.telemetry_id, msg.id):
                return False
        finally:
            processor._active_coordinators = max(
                int(getattr(processor, "_active_coordinators", 1)) - 1, 0
            )

    # Single-worker queue, saturated coordinator slots, shutdown, or long wait:
    # yield the worker with bounded exponential backoff to avoid spin storms.
    await asyncio.sleep(_compute_defer_backoff(msg))
    if not _has_pending_semantic(tracker, msg.telemetry_id, msg.id):
        return False

    async def _requeue_with_scope(q: Any, m: SemanticMsg) -> None:
        if (
            semantic_lock is not None
            and semantic_lock.lock is not None
            and semantic_lock._owned
        ):
            await processor._enqueue_semantic_retry(q, m, semantic_lock)
        else:
            await q.enqueue(m)

    await processor._reenqueue_semantic_msg(msg, enqueue=_requeue_with_scope, log_debug=True)
    await semantic_lock.close()
    return True
