# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

import json
import os
from typing import Any, Optional
from starlette.types import Scope

from openviking.server.mcp_tools.shared import get_server_config, logger


def _scope_to_origin(scope: Scope) -> Optional[str]:
    """Derive the public-facing origin (scheme://host) from an ASGI scope.

    Resolution order matches openviking.server.oauth.router._public_origin:
      1. ``OPENVIKING_PUBLIC_BASE_URL`` environment variable
      2. ``app.state.oauth_config.issuer`` (if OAuth enabled)
      3. ``X-Forwarded-Proto`` / ``X-Forwarded-Host``
      4. scope's own scheme + Host header
    """
    import os as _os

    env_value = _os.environ.get("OPENVIKING_PUBLIC_BASE_URL", "").strip()
    if env_value:
        return env_value.rstrip("/")

    app = scope.get("app")
    if app is not None:
        cfg = getattr(app.state, "oauth_config", None)
        configured = getattr(cfg, "issuer", None) if cfg else None
        if configured:
            return configured.rstrip("/")

    headers = {
        k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])
    }
    proto = headers.get("x-forwarded-proto") or scope.get("scheme") or "http"
    proto = proto.split(",", 1)[0].strip()
    host = headers.get("x-forwarded-host") or headers.get("host")
    if not host:
        server = scope.get("server")
        if isinstance(server, (list, tuple)) and len(server) >= 2:
            host = f"{server[0]}:{server[1]}" if server[1] else str(server[0])
    if not host:
        return None
    host = host.split(",", 1)[0].strip()
    return f"{proto}://{host}"


def _oauth_enabled(scope: Scope) -> bool:
    """Return True if app.state has an oauth_provider (i.e. OAuth is configured)."""
    app = scope.get("app")
    if app is None:
        return False
    return getattr(app.state, "oauth_provider", None) is not None


def _filter_obj_tools(obj: Any, target_plugin: str) -> None:
    from openviking.server.routers.client_caps_constants import (
        BATTLEFIELD_34_TOOLS,
        OPS_17_TOOLS,
        FLEET_2_TOOLS,
    )

    clean_plugin = (target_plugin or "").lower().strip()
    if clean_plugin in ("fleet-mesh", "fleet", "openviking-fleet", "dsh-plugin-openviking-fleet"):
        expected_spec = FLEET_2_TOOLS
    elif clean_plugin in ("openviking-ops", "ops", "dsh-plugin-openviking-ops"):
        expected_spec = OPS_17_TOOLS
    elif clean_plugin in ("*", "all"):
        return
    else:
        expected_spec = BATTLEFIELD_34_TOOLS

    spec_map: dict[str, dict[str, Any]] = {}
    for spec in expected_spec:
        spec_map[spec["id"]] = spec
        if spec.get("name"):
            spec_map[spec["name"]] = spec
        clean = spec["id"].replace("openviking_", "")
        spec_map[clean] = spec
        if clean == "store": spec_map["remember"] = spec
        elif clean == "ls": spec_map["list"] = spec
        elif clean == "delete_resource": spec_map["forget"] = spec
        elif clean == "privacy": spec_map["openviking_privacy_mask"] = spec
        elif clean == "ping": spec_map["health"] = spec
        elif clean == "harness_stats": spec_map["openviking_harness_probe"] = spec

    items = obj if isinstance(obj, list) else [obj]
    for item in items:
        if isinstance(item, dict) and "result" in item:
            res = item["result"]
            if isinstance(res, dict) and "tools" in res and isinstance(res["tools"], list):
                selected = []
                seen_spec_ids = set()
                for t in res["tools"]:
                    if isinstance(t, dict):
                        t_name = t.get("name", "")
                        if t_name in spec_map:
                            spec = spec_map[t_name]
                            if spec["id"] not in seen_spec_ids:
                                seen_spec_ids.add(spec["id"])
                                selected.append(t)
                res["tools"] = selected


def _filter_tools_list_payload(body_bytes: bytes, target_plugin: str) -> bytes:
    """Filter tools in JSON or SSE formatted MCP tools/list response strictly for target plugin."""
    import json
    if not body_bytes or target_plugin in ("*", "all"):
        return body_bytes
    text = body_bytes.decode("utf-8", errors="replace")

    # Check if SSE streamable payload
    if "data:" in text:
        lines = text.split("\n")
        new_lines = []
        for line in lines:
            if line.startswith("data:"):
                raw_json = line[len("data:"):].strip()
                try:
                    obj = json.loads(raw_json)
                    _filter_obj_tools(obj, target_plugin)
                    new_lines.append(f"data: {json.dumps(obj, ensure_ascii=False)}")
                except Exception:
                    new_lines.append(line)
            else:
                new_lines.append(line)
        return "\n".join(new_lines).encode("utf-8")
    else:
        try:
            obj = json.loads(text)
            _filter_obj_tools(obj, target_plugin)
            return json.dumps(obj, ensure_ascii=False).encode("utf-8")
        except Exception:
            return body_bytes


def _build_auth_error_response(scope: Scope, exc: Exception) -> Any:
    """Build JSON-RPC auth/permission error response with optional OAuth challenge header."""
    from starlette.responses import JSONResponse
    from openviking_cli.exceptions import PermissionDeniedError, UnauthenticatedError

    status = (
        401
        if isinstance(exc, UnauthenticatedError)
        else (403 if isinstance(exc, PermissionDeniedError) else 400)
    )
    headers: dict[str, str] = {}
    if status == 401 and _oauth_enabled(scope):
        origin = _scope_to_origin(scope)
        if origin:
            headers["WWW-Authenticate"] = (
                f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource"'
            )
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": str(exc)}},
        status_code=status,
        headers=headers,
    )


def _make_tools_list_filtering_send(original_send: Any, raw_plugin: str) -> Any:
    """Wrap ASGI send to filter tools/list payload by plugin capability manifest."""
    response_start_message: Optional[dict] = None
    response_body_chunks: list[bytes] = []

    async def filtering_send(message: Any) -> None:
        nonlocal response_start_message, response_body_chunks
        if message["type"] == "http.response.start":
            response_start_message = message
        elif message["type"] == "http.response.body":
            response_body_chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                full_body = b"".join(response_body_chunks)
                modified_body = _filter_tools_list_payload(full_body, raw_plugin)
                if response_start_message:
                    new_headers = []
                    for h_name, h_val in response_start_message.get("headers", []):
                        if h_name.lower() == b"content-length":
                            new_headers.append(
                                (b"content-length", str(len(modified_body)).encode("latin1"))
                            )
                        else:
                            new_headers.append((h_name, h_val))
                    response_start_message["headers"] = new_headers
                    await original_send(response_start_message)
                await original_send(
                    {
                        "type": "http.response.body",
                        "body": modified_body,
                        "more_body": False,
                    }
                )
        else:
            await original_send(message)

    return filtering_send
