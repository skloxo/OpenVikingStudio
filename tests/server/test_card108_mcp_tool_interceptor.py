# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card-108: FastMCP tool call interceptor & async event bus emission."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from openviking.observability.events import (
    ObservabilityEvent,
    register_event_subscriber,
    unregister_event_subscriber,
)
from openviking.server.mcp_write_telemetry import (
    install_mcp_tool_interceptor,
    sanitize_mcp_arguments_preview,
)


class _DummyToolManager:
    def __init__(self, impl):
        self._impl = impl

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Any = None,
        convert_result: bool = False,
    ) -> Any:
        return await self._impl(name, arguments, context=context, convert_result=convert_result)


def _make_ctx(account_id: str = "default", user_id: str = "antigravity@2080ti"):
    return SimpleNamespace(
        account_id=account_id,
        user=SimpleNamespace(account_id=account_id, user_id=user_id),
    )


@pytest.fixture
def captured_events():
    events: list[ObservabilityEvent] = []
    sub_name = "test_card108_capture"
    register_event_subscriber(sub_name, events.append)
    try:
        yield events
    finally:
        unregister_event_subscriber(sub_name)


@pytest.mark.asyncio
async def test_emits_mcp_tool_call_on_success(captured_events):
    async def impl(name, arguments, **_):
        return "OpenViking is healthy"

    tm = _DummyToolManager(impl)
    install_mcp_tool_interceptor(tm, get_ctx=lambda: _make_ctx())

    res = await tm.call_tool("openviking_health", {"verbose": True})
    assert res == "OpenViking is healthy"

    mcp_events = [e for e in captured_events if e.event_name == "mcp.tool_call"]
    assert len(mcp_events) == 1
    ev = mcp_events[0]
    assert ev.payload["tool_name"] == "openviking_health"
    assert ev.payload["canonical_tool"] == "health"
    assert ev.payload["status"] == "ok"
    assert ev.payload["duration_ms"] >= 0.0
    assert ev.payload["error_type"] is None
    assert ev.payload["arguments_preview"] == {"verbose": True}
    assert ev.account_id == "default"
    assert ev.user_id == "antigravity@2080ti"


@pytest.mark.asyncio
async def test_emits_error_status_on_tool_result_error(captured_events):
    async def impl(name, arguments, **_):
        return json.dumps({"status": "error", "error": "not found"})

    tm = _DummyToolManager(impl)
    install_mcp_tool_interceptor(tm, get_ctx=lambda: _make_ctx())

    await tm.call_tool("openviking_read", {"uri": "viking://resources/missing.md"})

    mcp_events = [e for e in captured_events if e.event_name == "mcp.tool_call"]
    assert len(mcp_events) == 1
    assert mcp_events[0].payload["status"] == "error"
    assert mcp_events[0].payload["error_type"] == "tool_result_error"


@pytest.mark.asyncio
async def test_reraises_exception_and_emits_masked_error_event(captured_events):
    fake_bearer = "Bearer " + "eyJ" + "x" * 32

    async def impl(name, arguments, **_):
        raise RuntimeError(f"Upstream failed with {fake_bearer}")

    tm = _DummyToolManager(impl)
    install_mcp_tool_interceptor(tm, get_ctx=lambda: _make_ctx())

    with pytest.raises(RuntimeError, match="Upstream failed"):
        await tm.call_tool("openviking_find", {"query": "test"})

    mcp_events = [e for e in captured_events if e.event_name == "mcp.tool_call"]
    assert len(mcp_events) == 1
    payload = mcp_events[0].payload
    assert payload["status"] == "error"
    assert payload["error_type"] == "RuntimeError"
    assert "eyJxxxx" not in (payload["error_message"] or "")
    assert "REDACTED_TOKEN" in (payload["error_message"] or "")


def test_sanitize_arguments_masks_secrets_and_truncates_large_content():
    big_content = "A" * 50_000
    fake_vk_key = "vk-" + "sk-" + "1234567890abcdef123456"
    fake_openai_key = "sk-" + "proj-" + "1234567890abcdef1234"
    preview = sanitize_mcp_arguments_preview({
        "uri": "viking://resources/doc.md",
        "api_key": fake_vk_key,
        "nested": {"password": "dummy_pwd_value", "note": f"use {fake_openai_key}"},
        "content": big_content,
    })
    assert preview["api_key"] == "***[REDACTED]***"
    assert preview["nested"]["password"] == "***[REDACTED]***"
    assert fake_openai_key not in preview["nested"]["note"]
    assert "truncated" in preview["content"]
    assert len(json.dumps(preview, ensure_ascii=False).encode("utf-8")) <= 2048


@pytest.mark.asyncio
async def test_interceptor_is_fail_open_when_telemetry_breaks(monkeypatch, captured_events):
    async def impl(name, arguments, **_):
        return "still works"

    tm = _DummyToolManager(impl)
    install_mcp_tool_interceptor(tm, get_ctx=lambda: _make_ctx())

    monkeypatch.setattr(
        "openviking.server.mcp_write_telemetry.sanitize_mcp_arguments_preview",
        lambda _: (_ for _ in ()).throw(RuntimeError("masker boom")),
    )

    res = await tm.call_tool("openviking_find", {"query": "hello"})
    assert res == "still works"


@pytest.mark.asyncio
async def test_write_tool_emits_both_mcp_tool_call_and_context_write(captured_events):
    async def impl(name, arguments, **_):
        return "Wrote 12 bytes to viking://resources/a.md (mode=replace)."

    tm = _DummyToolManager(impl)
    install_mcp_tool_interceptor(tm, get_ctx=lambda: _make_ctx())

    await tm.call_tool("openviking_write", {"uri": "viking://resources/a.md", "content": "hello"})

    names = [e.event_name for e in captured_events]
    assert "mcp.tool_call" in names
    assert "context.write" in names
