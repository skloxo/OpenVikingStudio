# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""ASGI guard that cleanly rejects unsupported MCP probe methods (#783)."""

from __future__ import annotations

import json
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

# Newer MCP clients probe optional discovery endpoints not yet in the installed
# mcp SDK's ClientRequest union; intercepting them prevents 31-branch Pydantic
# literal_error WARNING floods while returning standard JSON-RPC -32601.
UNSUPPORTED_MCP_PROBE_METHODS: frozenset[str] = frozenset({"server/discover"})


class McpUnsupportedMethodMiddleware:
    """Short-circuit known unsupported MCP probe methods with JSON-RPC -32601."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        more_body = True
        while more_body:
            message: Message = await receive()
            if message.get("type") == "http.disconnect":
                return
            body_part = message.get("body", b"")
            if body_part:
                chunks.append(body_part)
            more_body = bool(message.get("more_body", False))

        raw_body = b"".join(chunks)
        payload = self._try_parse_json_object(raw_body)
        method = payload.get("method") if isinstance(payload, dict) else None

        if isinstance(method, str) and method in UNSUPPORTED_MCP_PROBE_METHODS:
            logger.debug("[MCP] Short-circuited unsupported probe method=%s", method)
            if "id" in payload:
                resp_body = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": payload["id"],
                        "error": {
                            "code": -32601,
                            "message": f"Method not found: {method}",
                        },
                    }
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(resp_body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": resp_body})
            else:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 202,
                        "headers": [(b"content-length", b"0")],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
            return

        body_sent = False

        async def _replay_receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            return await receive()

        await self.app(scope, _replay_receive, send)

    @staticmethod
    def _try_parse_json_object(raw_body: bytes) -> Any:
        if not raw_body:
            return None
        try:
            return json.loads(raw_body)
        except (ValueError, UnicodeDecodeError):
            return None
