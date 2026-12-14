"""Regression tests for DLQ retry payload deserialization (#734)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from openviking.storage.queuefs.embedding_msg import EmbeddingMsg
from openviking.storage.queuefs.embedding_queue import EmbeddingQueue
from openviking.storage.queuefs.named_queue import NamedQueue
from openviking.storage.queuefs.semantic_msg import SemanticMsg
from openviking.storage.queuefs.semantic_queue import SemanticQueue


def _make_mock_agfs():
    agfs = MagicMock()
    agfs.mkdir.return_value = None
    return agfs


@pytest.mark.asyncio
async def test_embedding_queue_retry_failed_rehydrates_envelope_json_and_bare_dict(monkeypatch):
    enqueued_dicts = []

    async def fake_base_enqueue(self, data):
        enqueued_dicts.append(data)
        return f"msg_{len(enqueued_dicts)}"

    monkeypatch.setattr(NamedQueue, "enqueue", fake_base_enqueue)

    q = EmbeddingQueue(agfs=_make_mock_agfs(), mount_point="/queue", name="Embedding")

    msg1 = EmbeddingMsg(
        message="User scope memory",
        context_data={"uri": "viking://user/default", "id": "ctx-1"},
    )
    msg2 = EmbeddingMsg(
        message="Bare dict payload",
        context_data={"uri": "viking://resources/doc.md", "id": "ctx-2"},
    )

    # 1. Envelope format persisted by QueueFS: {"id": ..., "data": "<json>"}
    q._on_process_error("shutdown error 1", {"id": "outer-1", "data": msg1.to_json()})
    # 2. Bare dict format
    q._on_process_error("shutdown error 2", msg2.to_dict())

    retried = await q.retry_failed(max_items=10)

    assert len(retried) == 2
    assert len(enqueued_dicts) == 2
    assert enqueued_dicts[0]["context_data"]["uri"] == "viking://user/default"
    assert enqueued_dicts[1]["context_data"]["uri"] == "viking://resources/doc.md"
    assert q.get_dlq(include_retried=False) == []


@pytest.mark.asyncio
async def test_semantic_queue_retry_failed_rehydrates_envelope_and_bare_dict(monkeypatch):
    enqueued_dicts = []

    async def fake_base_enqueue(self, data):
        enqueued_dicts.append(data)
        return f"sem_{len(enqueued_dicts)}"

    monkeypatch.setattr(NamedQueue, "enqueue", fake_base_enqueue)

    q = SemanticQueue(agfs=_make_mock_agfs(), mount_point="/queue", name="Semantic")

    msg1 = SemanticMsg(uri="viking://resources/a", context_type="resource")
    msg2 = SemanticMsg(uri="viking://resources/b", context_type="resource")

    q._on_process_error("err 1", {"id": "outer-s1", "data": json.dumps(msg1.to_dict())})
    q._on_process_error("err 2", msg2.to_dict())

    retried = await q.retry_failed(max_items=10)

    assert len(retried) == 2
    assert len(enqueued_dicts) == 2
    assert enqueued_dicts[0]["uri"] == "viking://resources/a"
    assert enqueued_dicts[1]["uri"] == "viking://resources/b"
    assert q.get_dlq(include_retried=False) == []


@pytest.mark.asyncio
async def test_embedding_queue_retry_failed_fails_fast_on_corrupted_payload(monkeypatch):
    base_enqueue = AsyncMock(return_value="should_not_be_called")
    monkeypatch.setattr(NamedQueue, "enqueue", base_enqueue)

    q = EmbeddingQueue(agfs=_make_mock_agfs(), mount_point="/queue", name="Embedding")
    q._on_process_error("corrupt", {"id": "bad", "data": "{not valid json"})

    retried = await q.retry_failed(max_items=10)

    assert retried == []
    base_enqueue.assert_not_awaited()
    assert len(q.get_dlq(include_retried=False)) == 1
