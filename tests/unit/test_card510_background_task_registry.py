# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #510: managed background asyncio task registry."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest

from openviking.utils import async_task_registry as registry_mod
from openviking.utils.async_task_registry import (
    cancel_background_tasks,
    spawn_background_task,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_spawn_background_task_retains_strong_ref_and_cleans_up():
    """Active task must stay in task_set while running and be discarded after completion."""
    local_set: set[asyncio.Task] = set()
    gate = asyncio.Event()
    finished = False

    async def worker() -> str:
        nonlocal finished
        await gate.wait()
        finished = True
        return "ok"

    task = spawn_background_task(worker(), name="card510-worker", task_set=local_set)
    assert task in local_set
    assert task.get_name() == "card510-worker"

    gate.set()
    result = await task
    await asyncio.sleep(0)

    assert result == "ok"
    assert finished is True
    assert task not in local_set


@pytest.mark.asyncio
async def test_spawn_background_task_logs_unhandled_exception():
    """Exceptions raised in fire-and-forget tasks must be logged and cleaned up, not dropped."""
    local_set: set[asyncio.Task] = set()

    async def failing() -> None:
        raise RuntimeError("boom-510")

    with patch.object(registry_mod.logger, "error") as mock_error:
        task = spawn_background_task(failing(), name="card510-fail", task_set=local_set)
        with pytest.raises(RuntimeError, match="boom-510"):
            await task
        await asyncio.sleep(0)

    assert task not in local_set
    mock_error.assert_called_once()
    args, kwargs = mock_error.call_args
    assert "card510-fail" in args
    assert kwargs.get("exc_info") is not None


@pytest.mark.asyncio
async def test_cancel_background_tasks_cancels_pending_and_clears_set():
    """cancel_background_tasks must cancel all pending tasks within timeout and clear set."""
    local_set: set[asyncio.Task] = set()
    started = asyncio.Event()

    async def sleeper() -> None:
        started.set()
        await asyncio.sleep(60)

    task = spawn_background_task(sleeper(), name="card510-sleep", task_set=local_set)
    await started.wait()
    assert task in local_set

    cancelled_count = await cancel_background_tasks(timeout=2.0, task_set=local_set)
    assert cancelled_count == 1
    assert task.cancelled()
    assert not local_set


def test_target_modules_have_no_bare_create_task_statements():
    """All 10 audited modules must not contain unassigned bare create_task(...) statements."""
    target_files = [
        "openviking/storage/collection_schemas.py",
        "openviking/session/train/components/dataset_service.py",
        "openviking/service/task_card_manager.py",
        "openviking/service/knowledge_hygiene_service.py",
        "openviking/service/reindex_executor.py",
        "openviking/service/resource_service.py",
        "openviking/service/knowledge_deficit.py",
        "openviking/service/valet_ingestion.py",
        "openviking/server/routers/admin.py",
        "openviking/server/routers/hitl_offload.py",
    ]
    violations: list[str] = []
    for rel in target_files:
        path = REPO_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                func = node.value.func
                if isinstance(func, ast.Attribute) and func.attr == "create_task":
                    violations.append(f"{rel}:{node.lineno}")
    assert not violations, f"Found bare create_task() statements: {violations}"
