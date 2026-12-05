# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Managed background asyncio task registry.

Prevents fire-and-forget ``asyncio.create_task()`` calls from being garbage-collected
prematurely, logs unhandled task exceptions instead of dropping them silently, and
provides bounded cancellation during graceful server shutdown.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, Optional

from openviking_cli.utils import get_logger

logger = get_logger(__name__)

_ACTIVE_TASKS: set[asyncio.Task[Any]] = set()


def get_active_background_tasks() -> set[asyncio.Task[Any]]:
    """Return the process-wide strong-reference set of active background tasks."""
    return _ACTIVE_TASKS


def spawn_background_task(
    coro: Coroutine[Any, Any, Any],
    *,
    name: Optional[str] = None,
    loop: Optional[asyncio.AbstractEventLoop] = None,
    task_set: Optional[set[asyncio.Task[Any]]] = None,
) -> asyncio.Task[Any]:
    """Schedule a coroutine as a managed background task with strong-ref retention."""
    target_set = task_set if task_set is not None else _ACTIVE_TASKS
    if loop is not None:
        task = loop.create_task(coro, name=name)
    else:
        task = asyncio.create_task(coro, name=name)
    target_set.add(task)

    def _on_done(done_task: asyncio.Task[Any]) -> None:
        target_set.discard(done_task)
        if done_task.cancelled():
            return
        try:
            exc = done_task.exception()
        except asyncio.CancelledError:
            return
        if exc is not None:
            logger.error(
                "Unhandled exception in background task %s: %s",
                done_task.get_name(),
                exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )

    task.add_done_callback(_on_done)
    return task


async def cancel_background_tasks(
    *,
    timeout: float = 5.0,
    task_set: Optional[set[asyncio.Task[Any]]] = None,
) -> int:
    """Cancel all active background tasks and wait up to ``timeout`` seconds."""
    target_set = task_set if task_set is not None else _ACTIVE_TASKS
    pending = [t for t in list(target_set) if not t.done()]
    if not pending:
        target_set.clear()
        return 0
    for task in pending:
        task.cancel()
    try:
        await asyncio.wait_for(
            asyncio.gather(*pending, return_exceptions=True),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "Timed out after %.1fs waiting for %d background task(s) to cancel",
            timeout,
            sum(1 for t in pending if not t.done()),
        )
    for task in pending:
        target_set.discard(task)
    return len(pending)
