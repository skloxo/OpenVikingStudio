"""Unit tests for McpUnsupportedMethodMiddleware (#783)."""

from __future__ import annotations

import json

import pytest

from openviking.server.mcp_probe_guard import McpUnsupportedMethodMiddleware


async def _run_asgi(app, method: str, body: bytes = b"") -> tuple[int, bytes]:
    scope = {"type": "http", "method": method, "path": "/mcp", "headers": []}
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    status = 0
    chunks: list[bytes] = []

    async def send(msg):
        nonlocal status
        if msg["type"] == "http.response.start":
            status = msg["status"]
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))

    await app(scope, receive, send)
    return status, b"".join(chunks)


@pytest.mark.asyncio
async def test_server_discover_request_returns_jsonrpc_method_not_found():
    downstream_called = False

    async def downstream(scope, receive, send):
        nonlocal downstream_called
        downstream_called = True

    app = McpUnsupportedMethodMiddleware(downstream)
    req = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "server/discover", "params": {}}).encode()
    status, resp_bytes = await _run_asgi(app, "POST", req)

    assert status == 200
    assert downstream_called is False
    data = json.loads(resp_bytes.decode("utf-8"))
    assert data["jsonrpc"] == "2.0"
    assert data["id"] == 7
    assert data["error"]["code"] == -32601
    assert "server/discover" in data["error"]["message"]


@pytest.mark.asyncio
async def test_server_discover_notification_returns_202():
    downstream_called = False

    async def downstream(scope, receive, send):
        nonlocal downstream_called
        downstream_called = True

    app = McpUnsupportedMethodMiddleware(downstream)
    req = json.dumps({"jsonrpc": "2.0", "method": "server/discover"}).encode()
    status, resp_bytes = await _run_asgi(app, "POST", req)

    assert status == 202
    assert resp_bytes == b""
    assert downstream_called is False


@pytest.mark.asyncio
async def test_normal_mcp_method_replays_body_to_downstream():
    received_bodies: list[bytes] = []

    async def downstream(scope, receive, send):
        msg = await receive()
        received_bodies.append(msg["body"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    app = McpUnsupportedMethodMiddleware(downstream)
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    status, resp_bytes = await _run_asgi(app, "POST", req)

    assert status == 200
    assert resp_bytes == b"ok"
    assert received_bodies == [req]
