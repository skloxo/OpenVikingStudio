# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Feishu Task Bi-Directional Sync, HTTP dispatch, and Task Retry Engine."""

import json
import types
import httpx
import pytest

from openviking.service.feishu_task_sync import (
    FeishuSyncEvent,
    FeishuTaskStatus,
    FeishuTaskSyncBridge,
)
from openviking.service.task_tracker import TaskStatus, set_task_tracker
from tests.test_task_tracker import _set_fake_global_tracker


@pytest.fixture
def clean_bridge():
    FeishuTaskSyncBridge.reset_instance_for_testing()
    tracker = _set_fake_global_tracker()
    bridge = FeishuTaskSyncBridge.get_instance()
    yield bridge, tracker
    FeishuTaskSyncBridge.reset_instance_for_testing()
    set_task_tracker(None)


@pytest.mark.asyncio
async def test_internal_status_sync_to_feishu(clean_bridge):
    """Verify internal task status progression records audit sync events."""
    bridge, tracker = clean_bridge

    task = await tracker.create(
        task_type="managed_ingestion",
        account_id="default",
        user_id="test_user",
        meta={"feishu_task_id": "feishu_tk_101", "human_title": "Sync Test"},
    )
    assert task.task_id is not None
    assert bridge.get_feishu_task_id(task.task_id) == "feishu_tk_101"

    await tracker.start(task.task_id, account_id="default", user_id="test_user", stage="downloading")
    running_task = await tracker.get(task.task_id)
    assert await bridge.on_task_status_change(running_task) is True

    history = bridge.get_history(limit=5)
    assert history[-1]["feishu_task_id"] == "feishu_tk_101"
    assert history[-1]["feishu_status"] == FeishuTaskStatus.IN_PROGRESS.value
    assert history[-1]["task_id"] == task.task_id

    await tracker.complete(
        task.task_id,
        result={"message": "All ingested", "deliverable": {"uri": "viking://resources/doc.md"}},
        account_id="default",
        user_id="test_user",
    )
    completed_task = await tracker.get(task.task_id)
    assert await bridge.on_task_status_change(completed_task) is True

    history = bridge.get_history(limit=5)
    assert history[-1]["feishu_status"] == FeishuTaskStatus.DONE.value
    assert history[-1]["details"]["deliverable"] == {"uri": "viking://resources/doc.md"}


@pytest.mark.asyncio
async def test_internal_failure_sync_to_feishu(clean_bridge):
    """Verify task failure synchronizes error info into sync audit history."""
    bridge, tracker = clean_bridge

    task = await tracker.create(
        task_type="official_digest",
        account_id="default",
        user_id="test_user",
        meta={"feishu_task_id": "feishu_tk_fail_202"},
    )
    await tracker.fail(
        task.task_id,
        error="Network timeout accessing host",
        account_id="default",
        user_id="test_user",
    )
    failed_task = await tracker.get(task.task_id)
    await bridge.on_task_status_change(failed_task)

    history = bridge.get_history(limit=5)
    assert history[-1]["feishu_status"] == FeishuTaskStatus.FAILED.value
    assert "timeout" in history[-1]["details"]["error"]


@pytest.mark.asyncio
async def test_feishu_reverse_sync_completion(clean_bridge):
    """Verify Feishu external completion reflects back into internal TaskTracker."""
    bridge, tracker = clean_bridge

    task = await tracker.create(
        task_type="batch_digest",
        account_id="default",
        user_id="test_user",
        meta={"feishu_task_id": "feishu_tk_reverse_303"},
    )
    bridge.bind_task_mapping(task.task_id, "feishu_tk_reverse_303")

    updated = await bridge.trigger_reverse_sync_from_feishu(
        feishu_task_id="feishu_tk_reverse_303",
        new_status=FeishuTaskStatus.DONE,
    )
    assert updated is not None
    assert updated.status == TaskStatus.COMPLETED
    assert updated.result.get("sync_from") == "feishu"


@pytest.mark.asyncio
async def test_task_retry_lifecycle_and_feishu_event(clean_bridge):
    """Verify task retry mechanics: counter increment, error clearing, and feishu notification."""
    bridge, tracker = clean_bridge

    task = await tracker.create(
        task_type="node_rebuild",
        account_id="default",
        user_id="test_user",
        meta={"feishu_task_id": "feishu_tk_retry_404"},
    )
    bridge.bind_task_mapping(task.task_id, "feishu_tk_retry_404")

    with pytest.raises(ValueError, match="Only failed or cancelled tasks"):
        await tracker.retry_task(task.task_id, account_id="default", user_id="test_user")

    await tracker.fail(task.task_id, error="CUDA out of memory", account_id="default", user_id="test_user")
    failed_task = await tracker.get(task.task_id)
    assert failed_task.status == TaskStatus.FAILED

    retried_task = await tracker.retry_task(
        task.task_id,
        reason="gpu_reboot_complete",
        account_id="default",
        user_id="test_user",
    )
    assert retried_task.status == TaskStatus.PENDING
    assert retried_task.error is None
    assert retried_task.meta["retry_count"] == 1
    assert retried_task.meta["last_failed_error"] == "CUDA out of memory"
    assert retried_task.meta["retry_reason"] == "gpu_reboot_complete"

    history = bridge.get_history(limit=5)
    assert history[-1]["feishu_task_id"] == "feishu_tk_retry_404"
    assert history[-1]["feishu_status"] == FeishuTaskStatus.TODO.value
    assert history[-1]["details"]["retry_count"] == 1


@pytest.mark.asyncio
async def test_unconfigured_feishu_audit_mode_resilience(clean_bridge, monkeypatch):
    """Verify graceful audit-only mode when Feishu env credentials are unset."""
    monkeypatch.delenv("FEISHU_APP_ID", raising=False)
    monkeypatch.delenv("FEISHU_APP_SECRET", raising=False)
    bridge, tracker = clean_bridge

    assert bridge.is_feishu_configured() is False

    task = await tracker.create(
        task_type="quality_gate",
        account_id="default",
        user_id="test_user",
        meta={"feishu_task_id": "feishu_tk_audit_505"},
    )
    success = await bridge.on_task_status_change(task)
    assert success is True

    stats = bridge.get_stats()
    assert stats["total_syncs"] >= 1
    assert stats["success_syncs"] >= 1

    history = bridge.get_history(limit=10)
    assert history[-1]["feishu_task_id"] == "feishu_tk_audit_505"
    assert history[-1]["details"]["mode"] == "audit_only"


@pytest.mark.asyncio
async def test_configured_feishu_http_dispatch_success_and_failure(monkeypatch):
    """Verify real httpx PATCH dispatch via MockTransport and failure accounting."""
    monkeypatch.setenv("FEISHU_APP_ID", "cli_test_app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "sec_test")
    tracker = _set_fake_global_tracker()

    captured = []

    class FakeOAuthClient:
        domain = "https://open.feishu.cn"

        @classmethod
        def from_config(cls):
            return cls()

        async def get_tenant_access_token(self):
            return "t-tenant-token-123"

    monkeypatch.setattr(
        "openviking.resource.feishu_watch_auth.FeishuOAuthClient",
        FakeOAuthClient,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, str(request.url), json.loads(request.content.decode())))
        if "fail_guid" in str(request.url):
            return httpx.Response(500, json={"code": 99991, "msg": "internal error"})
        return httpx.Response(200, json={"code": 0, "msg": "success"})

    bridge = FeishuTaskSyncBridge(http_transport=httpx.MockTransport(handler))
    try:
        ok_task = await tracker.create(
            task_type="managed_ingestion",
            account_id="default",
            user_id="u1",
            meta={"feishu_task_id": "ok_guid_1"},
        )
        await tracker.complete(ok_task.task_id, result={"message": "done"}, account_id="default", user_id="u1")
        completed = await tracker.get(ok_task.task_id)
        assert await bridge.on_task_status_change(completed) is True
        assert captured[-1][0] == "PATCH"
        assert captured[-1][1].endswith("/open-apis/task/v2/tasks/ok_guid_1")
        assert bridge.get_history(limit=1)[-1]["details"]["mode"] == "remote_http"

        fail_task = await tracker.create(
            task_type="managed_ingestion",
            account_id="default",
            user_id="u1",
            meta={"feishu_task_id": "fail_guid_2"},
        )
        assert await bridge.on_task_status_change(fail_task) is False
        assert bridge.get_stats()["failed_syncs"] == 1
    finally:
        set_task_tracker(None)


def test_history_queue_is_bounded_at_500():
    bridge = FeishuTaskSyncBridge()
    for i in range(600):
        bridge._history.append(
            FeishuSyncEvent(
                timestamp=float(i),
                task_id=f"t-{i}",
                feishu_task_id=f"f-{i}",
                internal_status="pending",
                feishu_status="todo",
                direction="internal_to_external",
                action="status_update",
            )
        )
    assert len(bridge._history) == 500
    assert bridge.get_history(limit=600)[0]["task_id"] == "t-100"
