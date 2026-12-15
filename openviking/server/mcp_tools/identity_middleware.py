# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

import json
from typing import Any, List, Optional
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from openviking.server.auth import _extract_api_key, normalize_actor_peer_header, resolve_identity
from openviking.server.identity import RequestContext
from openviking.telemetry.span_models import update_root_span_identity
from openviking_cli.exceptions import InvalidArgumentError, PermissionDeniedError, UnauthenticatedError
from openviking_cli.session.user_id import UserIdentifier

from openviking.server.mcp_tools.middleware_helpers import (
    _build_auth_error_response,
    _make_tools_list_filtering_send,
)
from openviking.server.mcp_tools.shared import (_mcp_ctx, _request_url_ctx, get_server_config, logger)


class _IdentityASGIMiddleware:
    """ASGI middleware: delegates to auth.resolve_identity (the same function
    used by all REST API routes) so authentication logic is never duplicated."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        # 兼容性归一化：若客户端请求 /mcp 时缺少 text/event-stream 或 application/json，
        # 自动补齐 Accept 请求头，防止 FastMCP streamable-http 因客户端 Accept 格式报 406 Not Acceptable
        raw_headers = scope.get("headers", [])
        new_headers = []
        has_accept = False
        for k, v in raw_headers:
            if k.lower() == b"accept":
                has_accept = True
                val = v.decode("latin1", errors="replace")
                parts = [p.strip() for p in val.split(",") if p.strip()]
                if not any(p.startswith("application/json") for p in parts):
                    parts.insert(0, "application/json")
                if not any(p.startswith("text/event-stream") for p in parts):
                    parts.append("text/event-stream")
                new_headers.append((k, ", ".join(parts).encode("latin1")))
            else:
                new_headers.append((k, v))
        if not has_accept:
            new_headers.append((b"accept", b"application/json, text/event-stream"))
        scope["headers"] = new_headers

        request = Request(scope, receive=receive)
        x_api_key = request.headers.get("x-api-key")
        authorization = request.headers.get("authorization")
        try:
            actor_peer_id = normalize_actor_peer_header(
                request.headers.get("x-openviking-actor-peer")
            )
            declared_agent_id = (
                request.query_params.get("agent_id")
                or request.headers.get("x-openviking-agent-id")
                or actor_peer_id
            )

            # 鉴权唯一真相源收敛至 User Key (resolve_identity)，废黜 agent_id 强校验拦截
            effective_user_param = (
                request.headers.get("x-openviking-user")
                or request.query_params.get("user_id")
            )
            effective_account_param = (
                request.headers.get("x-openviking-account")
                or request.query_params.get("account_id")
            )
            if not x_api_key and not authorization:
                effective_user_param = effective_user_param or "default"
                effective_account_param = effective_account_param or "default"

            identity = await resolve_identity(
                request,
                x_api_key=x_api_key,
                authorization=authorization,
                x_openviking_account=effective_account_param,
                x_openviking_user=effective_user_param,
            )

            auth_role = getattr(identity, "role", "user") or "user"

            # 识别目标插件包 (plugin_id / target_plugin)，严格以插件显式声明为准，默认 openviking-memory
            raw_plugin = (
                request.query_params.get("plugin_id")
                or request.query_params.get("plugin")
                or request.headers.get("x-openviking-plugin")
                or request.headers.get("x-plugin-id")
                or "openviking-memory"
            ).strip().lower()

            # 🛡️ 插件角色权限硬门禁 (RBAC Gate)
            if raw_plugin in ("openviking-ops", "ops", "dsh-plugin-openviking-ops", "fleet-mesh", "fleet", "openviking-fleet", "dsh-plugin-openviking-fleet"):
                if auth_role != "admin":
                    resp = JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {
                                "code": -32003,
                                "message": f"Permission Denied: Plugin [{raw_plugin}] requires administrator privileges (role='admin'). Current user role is [{auth_role}].",
                            },
                        },
                        status_code=403,
                    )
                    return await resp(scope, receive, send)

            # 依据目标插件包计算该连接允许的工具集 (Tool ACL SSOT)
            from openviking.server.routers.client_caps_constants import (
                BATTLEFIELD_34_TOOLS,
                OPS_17_TOOLS,
                FLEET_2_TOOLS,
            )

            if raw_plugin in ("fleet-mesh", "fleet", "openviking-fleet", "dsh-plugin-openviking-fleet"):
                allowed_spec = FLEET_2_TOOLS
            elif raw_plugin in ("openviking-ops", "ops", "dsh-plugin-openviking-ops"):
                allowed_spec = OPS_17_TOOLS
            else:
                allowed_spec = BATTLEFIELD_34_TOOLS

            allowed_tools_set = set()
            for s in allowed_spec:
                allowed_tools_set.add(s["id"])
                if s.get("name"):
                    allowed_tools_set.add(s["name"])
                clean = s["id"].replace("openviking_", "")
                allowed_tools_set.add(clean)
                if clean == "store": allowed_tools_set.add("remember")
                elif clean == "ls": allowed_tools_set.add("list")
                elif clean == "delete_resource": allowed_tools_set.add("forget")
                elif clean == "privacy": allowed_tools_set.add("openviking_privacy_mask")
                elif clean == "ping": allowed_tools_set.add("health")
                elif clean == "harness_stats": allowed_tools_set.add("openviking_harness_probe")

            # 拦截 POST 请求进行 tools/list 过滤与 tools/call ACL 校验
            replay_receive = receive
            is_tools_list = False
            if request.method == "POST":
                import json
                body = await request.body()

                body_consumed = False
                async def _replay_receive():
                    nonlocal body_consumed
                    if not body_consumed:
                        body_consumed = True
                        return {"type": "http.request", "body": body, "more_body": False}
                    return await receive()

                replay_receive = _replay_receive

                try:
                    payload = json.loads(body) if body else {}
                except json.JSONDecodeError:
                    resp = JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": "Parse error: invalid JSON payload."},
                        },
                        status_code=400,
                    )
                    return await resp(scope, _replay_receive, send)

                if not isinstance(payload, (dict, list)):
                    resp = JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32600, "message": "Invalid Request: payload must be an object or batch array."},
                        },
                        status_code=400,
                    )
                    return await resp(scope, _replay_receive, send)

                calls = payload if isinstance(payload, list) else [payload]
                for call_obj in calls:
                    if not isinstance(call_obj, dict):
                        resp = JSONResponse(
                            {
                                "jsonrpc": "2.0",
                                "id": None,
                                "error": {"code": -32600, "message": "Invalid Request: batch items must be JSON objects."},
                            },
                            status_code=400,
                        )
                        return await resp(scope, _replay_receive, send)

                    m_name = call_obj.get("method")
                    if m_name == "tools/list":
                        is_tools_list = True
                    elif m_name == "tools/call":
                        params = call_obj.get("params")
                        if not isinstance(params, dict):
                            resp = JSONResponse(
                                {
                                    "jsonrpc": "2.0",
                                    "id": call_obj.get("id"),
                                    "error": {"code": -32602, "message": "Invalid params: tools/call params must be an object."},
                                },
                                status_code=400,
                            )
                            return await resp(scope, _replay_receive, send)
                        tool_name = params.get("name")
                        if not isinstance(tool_name, str) or not tool_name.strip():
                            resp = JSONResponse(
                                {
                                    "jsonrpc": "2.0",
                                    "id": call_obj.get("id"),
                                    "error": {"code": -32602, "message": "Invalid params: tool name must be a non-empty string."},
                                },
                                status_code=400,
                            )
                            return await resp(scope, _replay_receive, send)
                        if tool_name not in allowed_tools_set:
                            req_id = call_obj.get("id")
                            logger.warning(
                                f"Tool ACL Denied: Tool [{tool_name}] not authorized for plugin [{raw_plugin}]"
                            )
                            resp = JSONResponse(
                                {
                                    "jsonrpc": "2.0",
                                    "id": req_id,
                                    "error": {
                                        "code": -32003,
                                        "message": f"Permission Denied: Tool [{tool_name}] is not part of plugin [{raw_plugin}] capability package.",
                                    },
                                },
                                status_code=403,
                            )
                            return await resp(scope, _replay_receive, send)

        except (UnauthenticatedError, PermissionDeniedError, InvalidArgumentError) as exc:
            resp = _build_auth_error_response(scope, exc)
            return await resp(scope, receive, send)

        effective_account_id = identity.account_id or "default"
        effective_user_id = identity.user_id or "default"
        update_root_span_identity(
            request_state=request.state,
            account_id=effective_account_id,
            user_id=effective_user_id,
        )
        shared_brain = False
        try:
            state = getattr(getattr(request, "app", None), "state", None)
            cfg = getattr(state, "config", None) or get_server_config()
            shared_brain = bool(getattr(cfg, "shared_brain_mode", False))
        except Exception:
            shared_brain = False
        ctx = RequestContext(
            user=UserIdentifier(
                effective_account_id,
                effective_user_id,
            ),
            role=identity.role,
            actor_peer_id=actor_peer_id,
            from_oauth=identity.from_oauth,
            api_key=_extract_api_key(x_api_key, authorization),
            shared_brain=shared_brain,
        )
        url_info = {
            "x_forwarded_proto": request.headers.get("x-forwarded-proto"),
            "x_forwarded_host": request.headers.get("x-forwarded-host"),
            "host": request.headers.get("host"),
        }
        ctx_token = _mcp_ctx.set(ctx)
        url_token = _request_url_ctx.set(url_info)

        effective_send: Send = (
            _make_tools_list_filtering_send(send, raw_plugin) if is_tools_list else send
        )

        try:
            return await self.app(scope, replay_receive, effective_send)
        finally:
            _mcp_ctx.reset(ctx_token)
            _request_url_ctx.reset(url_token)
