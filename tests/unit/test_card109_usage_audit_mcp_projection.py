# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card-109: UsageAudit projection & SQLite persistence for mcp.tool_call."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from openviking.observability.events import ObservabilityEvent
from openviking.observability.usage_audit.projection import (
    derive_api_type,
    project_events,
)
from openviking.observability.usage_audit.sqlite_store import SQLiteUsageAuditStore


def test_derive_api_type_recognizes_mcp_routes():
    assert derive_api_type("/mcp") == "mcp"
    assert derive_api_type("/mcp/write") == "mcp"


def test_project_mcp_tool_call_success_and_secondary_masking():
    fake_secret = "vk-" + "sk-" + "abcdef1234567890abcdef"
    ev = ObservabilityEvent(
        event_name="mcp.tool_call",
        payload={
            "tool_name": "openviking_write",
            "canonical_tool": "write",
            "status": "ok",
            "duration_ms": 14.5,
            "arguments_preview": {
                "uri": "viking://resources/demo.md",
                "api_key": fake_secret,
                "note": f"leaked {fake_secret}",
            },
        },
        timestamp=datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc),
        request_id="req-mcp-1",
        account_id="default",
        user_id="antigravity@2080ti",
    )

    proj = project_events([ev])
    assert len(proj.audit_rows) == 1
    assert "default" in proj.touched_audit_accounts

    row = proj.audit_rows[0]
    (
        req_id,
        account_id,
        user_id,
        method,
        route,
        api_type,
        status_code,
        duration_ms,
        error_code,
        error_message,
        error_details,
        _created_at,
    ) = row
    assert req_id == "req-mcp-1"
    assert account_id == "default"
    assert user_id == "antigravity@2080ti"
    assert method == "MCP"
    assert route == "/mcp/write"
    assert api_type == "mcp"
    assert status_code == 200
    assert duration_ms == 14.5
    assert error_code is None
    assert error_message is None

    parsed = json.loads(error_details)
    assert parsed["tool_name"] == "openviking_write"
    assert parsed["canonical_tool"] == "write"
    assert parsed["arguments"]["api_key"] == "***[REDACTED]***"
    assert fake_secret not in parsed["arguments"]["note"]


def test_project_mcp_tool_call_error_and_oversized_args_truncation():
    fake_bearer = "Bearer " + "eyJ" + "z" * 32
    ev = ObservabilityEvent(
        event_name="mcp.tool_call",
        payload={
            "tool_name": "openviking_find",
            "status": "error",
            "duration_ms": 42.0,
            "error_type": "TimeoutError",
            "error_message": f"upstream failed with {fake_bearer}",
            "arguments": {"query": "x" * 5000, "extra": "y" * 5000},
        },
        timestamp=datetime(2026, 12, 11, 12, 1, 0, tzinfo=timezone.utc),
        request_id="req-mcp-err",
        account_id="default",
        user_id="antigravity@2080ti",
    )

    proj = project_events([ev])
    assert len(proj.audit_rows) == 1
    row = proj.audit_rows[0]
    assert row[4] == "/mcp/find"
    assert row[5] == "mcp"
    assert row[6] == 500
    assert row[8] == "TimeoutError"
    assert "eyJzzz" not in (row[9] or "")
    assert "REDACTED_TOKEN" in (row[9] or "")
    assert len(row[10].encode("utf-8")) <= 2048
    parsed = json.loads(row[10])
    assert parsed["arguments"]["_truncated"] is True


@pytest.mark.asyncio
async def test_e2e_sqlite_store_persists_and_queries_mcp_audit_logs(tmp_path):
    store = SQLiteUsageAuditStore(db_path=tmp_path / "usage_audit.db")
    await store.initialize()
    try:
        ev = ObservabilityEvent(
            event_name="mcp.tool_call",
            payload={
                "tool_name": "openviking_health",
                "canonical_tool": "health",
                "status": "ok",
                "duration_ms": 3.2,
                "arguments_preview": {"verbose": True},
            },
            timestamp=datetime(2026, 12, 11, 12, 5, 0, tzinfo=timezone.utc),
            request_id="req-mcp-e2e",
            account_id="default",
            user_id="antigravity@2080ti",
        )
        await store.record_batch([ev])

        result = await store.query_audit_logs(
            account_id="default",
            api_types=["mcp"],
            statuses=["success"],
            page=1,
            page_size=10,
        )
        assert result["total"] == 1
        item = result["items"][0]
        assert item["method"] == "MCP"
        assert item["route"] == "/mcp/health"
        assert item["api_type"] == "mcp"
        assert item["status_code"] == 200
        assert isinstance(item["error_details"], dict)
        assert item["error_details"]["canonical_tool"] == "health"
        assert item["error_details"]["arguments"] == {"verbose": True}
    finally:
        await store.close()
