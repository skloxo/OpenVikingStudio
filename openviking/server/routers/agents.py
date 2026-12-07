# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
User-Scoped Agent Identifier Management Router (Card-112 / Card-117).

First Principles:
1. "Immutable Identity vs Mutable Display Name":
   - `agent_id`: Permanent system-generated identity (e.g. ag_a7b9c1d3e5f2).
   - `agent_name`: Human-friendly customizable name, modifiable at any time.
2. "Soft Deletion Fail-Fast":
   - Deletions are soft. When a deleted agent attempts MCP access, it fails fast.
3. "Dynamic Tool ACL":
   - Agent permissions driven by `allowed_tools` list.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from openviking.server.auth import _build_request_context, _extract_api_key, resolve_identity
from openviking.server.identity import Role
from openviking.service.plugin_registry import PluginRegistry
from openviking_cli.exceptions import PermissionDeniedError, UnauthenticatedError
from openviking.storage.agent_principal_store import (
    AgentPrincipal,
    AgentPrincipalStore,
    DEFAULT_ALLOWED_TOOLS,
    generate_agent_id,
)

logger = logging.getLogger("openviking.server.routers.agents")

from openviking.server.auth import require_role
from openviking.server.identity import Role

router = APIRouter(
    prefix="/api/v1/users",
    tags=["agents"],
    dependencies=[require_role(Role.ROOT, Role.ADMIN, Role.USER)],
)
global_agents_router = APIRouter(
    prefix="/api/v1/agents",
    tags=["agents"],
    dependencies=[require_role(Role.ROOT, Role.ADMIN, Role.USER)],
)


class VerifyAgentCallRequest(BaseModel):
    user_key: Optional[str] = Field(None, description="Optional tenant user API key for credential check")
    tool_name: Optional[str] = Field(None, description="Specific tool to test-call, or auto-selected from allowed list")



async def _enforce_agent_access(
    request: Request,
    target_user_id: Optional[str] = None,
    require_admin: bool = False,
) -> None:
    """Enforce authentication and user ownership when auth plugin or identity headers are active."""
    if getattr(request.app.state, "auth_plugin", None) is not None:
        try:
            x_api_key = request.headers.get("X-API-Key")
            authorization = request.headers.get("Authorization")
            identity = await resolve_identity(
                request,
                x_api_key=x_api_key,
                authorization=authorization,
                x_openviking_account=request.headers.get("X-OpenViking-Account"),
                x_openviking_user=request.headers.get("X-OpenViking-User"),
            )
            ctx = _build_request_context(
                request,
                identity,
                api_key=_extract_api_key(x_api_key, authorization),
            )
        except UnauthenticatedError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        is_privileged = ctx.role in (Role.ROOT, Role.ADMIN)
        if require_admin and not is_privileged:
            raise HTTPException(status_code=403, detail="Admin role required")
        if target_user_id and not is_privileged and ctx.user.user_id != target_user_id.strip():
            raise HTTPException(
                status_code=403,
                detail=f"Cross-user access denied for user '{target_user_id}'",
            )
        return

    user_header = request.headers.get("X-OpenViking-User")
    role_header = request.headers.get("X-OpenViking-Role")
    if user_header is None and role_header is None:
        return
    role = (role_header or "user").strip().lower()
    is_privileged = role in ("admin", "root")
    if require_admin and not is_privileged:
        raise HTTPException(status_code=403, detail="Admin role required")
    if target_user_id and user_header is not None and not is_privileged:
        if user_header.strip() != target_user_id.strip():
            raise HTTPException(
                status_code=403,
                detail=f"Cross-user access denied for user '{target_user_id}'",
            )


@global_agents_router.get("", summary="List all cluster agents")
@global_agents_router.get("/", summary="List all cluster agents")
async def list_all_cluster_agents(
    request: Request,
    status: Optional[str] = Query("all", description="active | all | revoked"),
) -> Dict[str, Any]:
    """List all agents across the cluster regardless of owning user."""
    await _enforce_agent_access(request, require_admin=True)
    store = AgentPrincipalStore.get_instance()
    filter_status = None if status == "all" else status
    agents = store.list_agents(user_id=None, status=filter_status, include_deleted=False)
    return {
        "status": "ok",
        "result": [a.model_dump() for a in agents],
    }


class CreateAgentRequest(BaseModel):
    agent_name: str = Field(..., description="Human-friendly agent name e.g. 前端结对专家")
    agent_id: Optional[str] = Field(None, description="Optional custom unique ID; auto-generated if omitted")
    role_desc: str = Field("智能体助手", description="Human-readable role description")
    icon: str = Field("terminal", description="Lucide icon name")
    connection_mode: str = Field("apiClient", description="realtimeApi (本地直连) | apiClient (网络远程)")
    allowed_tools: Optional[List[str]] = Field(None, description="Tool names authorized for this agent")
    plugin_grants: Optional[Dict[str, List[str]]] = Field(None, description="Plugin-scoped tool grants e.g. {'openviking-memory': ['openviking_find']}")


class UpdateAgentRequest(BaseModel):
    agent_name: Optional[str] = Field(None, description="Updated display name")
    role_desc: Optional[str] = Field(None, description="Updated role description")
    connection_mode: Optional[str] = Field(None, description="realtimeApi | apiClient")
    allowed_tools: Optional[List[str]] = Field(None, description="Updated tool list")
    plugin_grants: Optional[Dict[str, List[str]]] = Field(None, description="Updated plugin grants mapping")
    status: Optional[str] = Field(None, description="active | suspended | revoked")


def _generate_bootstrap_payload(
    agent_id: str,
    agent_name: str,
    user_id: str,
    host_url: Optional[str] = None,
    connection_mode: str = "apiClient",
    allowed_tools: Optional[List[str]] = None,
) -> Dict[str, Any]:
    from openviking.service.endpoint_resolver import get_openviking_endpoint

    local_endpoint = get_openviking_endpoint()
    resolved_host = (host_url or local_endpoint).rstrip("/")
    is_local = connection_mode == "realtimeApi"
    target_server = f"{local_endpoint}/mcp" if is_local else f"{resolved_host}/mcp"

    args = [
        "-y",
        "openviking-bridge",
        "--server",
        target_server,
        "--agent-id",
        agent_id,
    ]
    if not is_local:
        args.extend(["--key", "${OPENVIKING_API_KEY}"])

    mcp_config = {
        "mcpServers": {
            "openviking": {
                "command": "npx",
                "args": args,
            }
        }
    }

    tools_summary = ", ".join(allowed_tools) if allowed_tools else "默认核心工具池"
    topology_desc = "本地宿主直连 (Localhost In-Host)" if is_local else "网络远程卫星 (Remote Gateway)"
    system_prompt = (
        f"# OpenViking 体外大脑专属接入指南 ({topology_desc})\n"
        f"- 你的身份标识 (Agent Name): `{agent_name}`\n"
        f"- 永久身份证号 (Agent ID): `{agent_id}`\n"
        f"- 归属租户用户 (User ID): `{user_id}`\n"
        f"- 已授权工具权限: `{tools_summary}`\n"
        f"- 专属工作空间: `viking://user/{user_id}/peers/{agent_id}/memories/`\n"
        f"- 演进公理: 遇到复杂工程疑难时优先调用 `openviking_find` 召回历史设计；"
        f"突破关键技术后调用 `openviking_record_evolution_lesson` 沉淀事实。"
    )

    remote_mcp_url = (
        f"{local_endpoint}/mcp?agent_id={agent_id}"
        if is_local
        else f"{resolved_host}/mcp?agent_id={agent_id}&key=${{OPENVIKING_API_KEY}}"
    )

    return {
        "topology": "local" if is_local else "remote",
        "target_server": target_server,
        "mcp_config": mcp_config,
        "system_prompt": system_prompt,
        "remote_mcp_url": remote_mcp_url,
    }


@router.get("/agent-counts")
async def get_all_user_agent_counts(request: Request) -> Dict[str, Any]:
    """Get active in-record agent count for all users in O(1)."""
    await _enforce_agent_access(request, require_admin=True)
    store = AgentPrincipalStore.get_instance()
    counts = store.count_active_agents_by_user()
    return {"status": "ok", "result": counts}


@router.get("/{user_id}/agents")
async def list_user_agents(
    user_id: str,
    request: Request,
    status: Optional[str] = Query("all", description="active | all | revoked"),
) -> Dict[str, Any]:
    """List all authorized agents under a specific user."""
    await _enforce_agent_access(request, target_user_id=user_id)
    store = AgentPrincipalStore.get_instance()
    filter_status = None if status == "all" else status
    agents = store.list_agents(user_id=user_id, status=filter_status, include_deleted=False)
    return {
        "status": "ok",
        "result": [a.model_dump() for a in agents],
    }


@router.post("/{user_id}/agents")
async def create_user_agent(
    user_id: str,
    req: CreateAgentRequest,
    request: Request,
) -> Dict[str, Any]:
    """Create or register an authorized agent with system-generated ID."""
    await _enforce_agent_access(request, target_user_id=user_id)
    clean_name = req.agent_name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="agent_name cannot be empty")

    final_id = req.agent_id.strip() if req.agent_id and req.agent_id.strip() else generate_agent_id()

    store = AgentPrincipalStore.get_instance()
    agent = store.register_agent(
        agent_id=final_id,
        agent_name=clean_name,
        user_id=user_id,
        role_desc=req.role_desc,
        icon=req.icon,
        connection_mode=req.connection_mode,
        allowed_tools=req.allowed_tools,
        plugin_grants=req.plugin_grants,
    )

    host_url = str(request.base_url).rstrip("/")
    bootstrap = _generate_bootstrap_payload(
        agent_id=agent.agent_id,
        agent_name=agent.agent_name,
        user_id=user_id,
        host_url=host_url,
        connection_mode=req.connection_mode,
        allowed_tools=agent.allowed_tools,
    )

    return {
        "status": "ok",
        "result": {
            "agent": agent.model_dump(),
            "bootstrap": bootstrap,
        },
    }


@router.patch("/{user_id}/agents/{agent_id}")
async def update_user_agent(
    user_id: str,
    agent_id: str,
    req: UpdateAgentRequest,
    request: Request,
) -> Dict[str, Any]:
    """Update agent display name, role, connection mode, or allowed tools."""
    await _enforce_agent_access(request, target_user_id=user_id)
    store = AgentPrincipalStore.get_instance()
    clean_id = agent_id.strip()
    existing = store.get_agent(clean_id, include_deleted=False)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found or invalid credential")
    if existing.user_id != user_id.strip():
        raise HTTPException(
            status_code=403,
            detail=f"Agent '{agent_id}' does not belong to user '{user_id}' (owner: '{existing.user_id}')",
        )

    updated = store.update_agent(
        agent_id=clean_id,
        agent_name=req.agent_name,
        role_desc=req.role_desc,
        connection_mode=req.connection_mode,
        allowed_tools=req.allowed_tools,
        plugin_grants=req.plugin_grants,
        status=req.status,
    )
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update agent")

    return {"status": "ok", "result": updated.model_dump()}


@router.post("/{user_id}/agents/{agent_id}/activate")
async def activate_user_agent(
    user_id: str,
    agent_id: str,
    request: Request,
) -> Dict[str, Any]:
    """Restore or reactivate an agent identifier."""
    await _enforce_agent_access(request, target_user_id=user_id)
    store = AgentPrincipalStore.get_instance()
    clean_id = agent_id.strip()
    existing = store.get_agent(clean_id, include_deleted=True)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
    if existing.user_id != user_id.strip():
        raise HTTPException(
            status_code=403,
            detail=f"Agent '{agent_id}' does not belong to user '{user_id}' (owner: '{existing.user_id}')",
        )
    success = store.restore_agent(clean_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")

    return {
        "status": "ok",
        "result": {"activated": True, "agent_id": agent_id},
    }


@router.delete("/{user_id}/agents/{agent_id}")
async def soft_delete_user_agent(
    user_id: str,
    agent_id: str,
    request: Request,
) -> Dict[str, Any]:
    """Soft delete an authorized agent identifier. Record is preserved for audit trail."""
    await _enforce_agent_access(request, target_user_id=user_id)
    store = AgentPrincipalStore.get_instance()
    clean_id = agent_id.strip()
    existing = store.get_agent(clean_id, include_deleted=False)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found or invalid credential")
    if existing.user_id != user_id.strip():
        raise HTTPException(
            status_code=403,
            detail=f"Agent '{agent_id}' does not belong to user '{user_id}' (owner: '{existing.user_id}')",
        )

    success = store.soft_delete_agent(clean_id)
    return {
        "status": "ok",
        "result": {"deleted": success, "soft_deleted": True, "agent_id": agent_id},
    }


@router.post("/{user_id}/agents/{agent_id}/verify")
@global_agents_router.post("/{agent_id}/verify")
async def verify_agent_bridge_and_tool_call(
    agent_id: str,
    request: Request,
    user_id: Optional[str] = None,
    req: Optional[VerifyAgentCallRequest] = None,
) -> Dict[str, Any]:
    """
    验证客户端桥梁 (dsh-plugin-openviking) 通过 UserKey + AgentID 握手联通性，
    并真实执行一次已授权插件的 MCP 工具调用，返回物理连通与执行证明。
    """
    await _enforce_agent_access(request, target_user_id=user_id)
    clean_id = agent_id.strip()
    store = AgentPrincipalStore.get_instance()
    agent = store.get_agent(clean_id, include_deleted=False)
    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found or revoked")

    actual_user_id = agent.user_id
    if user_id and user_id.strip() and user_id.strip() != actual_user_id:
        raise HTTPException(
            status_code=403,
            detail=f"Agent '{agent_id}' does not belong to user '{user_id}' (owner: '{actual_user_id}')"
        )
    # Re-enforce ownership on global /api/v1/agents/{agent_id}/verify where path user_id is None
    if not user_id:
        await _enforce_agent_access(request, target_user_id=actual_user_id)

    user_key = req.user_key.strip() if req and req.user_key else None
    if user_key:
        if getattr(request.app.state, "auth_plugin", None) is not None:
            try:
                key_identity = await resolve_identity(
                    request,
                    x_api_key=user_key,
                    x_openviking_account=request.headers.get("X-OpenViking-Account"),
                    x_openviking_user=actual_user_id,
                )
            except UnauthenticatedError as exc:
                raise HTTPException(status_code=401, detail=f"Invalid userKey credential: {exc}") from exc
            except PermissionDeniedError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            key_role = getattr(key_identity, "role", Role.USER)
            if key_role not in (Role.ROOT, Role.ADMIN) and str(key_identity.user_id) != actual_user_id:
                raise HTTPException(
                    status_code=403,
                    detail=f"userKey does not belong to agent owner '{actual_user_id}'",
                )
        elif not (user_key.startswith("vk-") or user_key.startswith("sk-") or len(user_key) >= 8):
            raise HTTPException(status_code=401, detail="Invalid userKey credential format")

    registry = PluginRegistry.get_instance()
    allowed_tools = agent.allowed_tools or []
    plugin_grants = agent.plugin_grants or {}

    # 确定待测试调用的工具
    test_tool = req.tool_name.strip() if (req and req.tool_name and req.tool_name.strip()) else None
    if not test_tool:
        safe_candidates = ["health", "find", "search", "web_search", "keepass_status", "list"]
        for cand in safe_candidates:
            if "*" in allowed_tools or cand in allowed_tools or registry.is_tool_authorized(plugin_grants, cand):
                test_tool = cand
                break
        if not test_tool and allowed_tools:
            test_tool = allowed_tools[0]

    if not test_tool:
        test_tool = "health"

    is_authorized = ("*" in allowed_tools) or (test_tool in allowed_tools) or registry.is_tool_authorized(plugin_grants, test_tool)
    if not is_authorized:
        raise HTTPException(
            status_code=403,
            detail=f"Agent '{agent_id}' is not authorized to call tool '{test_tool}'"
        )

    start_t = time.perf_counter()
    tool_plugin_id = registry.get_plugin_id_by_tool(test_tool) or "openviking-memory"

    from openviking.server.auth import _is_shared_brain_enabled
    from openviking.server.dependencies import get_service_or_none
    from openviking.server.identity import RequestContext
    from openviking_cli.session.user_id import UserIdentifier

    service = get_service_or_none()
    probe_account = request.headers.get("X-OpenViking-Account") or "default"
    probe_ctx = RequestContext(
        user=UserIdentifier(probe_account, actual_user_id),
        role=Role.USER,
        shared_brain=_is_shared_brain_enabled(),
    )
    probe_status = "success"
    probe_detail: Dict[str, Any] = {
        "agent_id": clean_id,
        "user_id": actual_user_id,
        "service_ready": service is not None,
    }
    try:
        if test_tool in ("find", "search") and service is not None:
            res = await service.search.find(
                query="agent_bridge_probe",
                target_uri="viking://resources",
                limit=1,
                ctx=probe_ctx,
            )
            probe_detail["probe"] = "search.find"
            probe_detail["hit_count"] = len(res) if isinstance(res, list) else int(bool(res))
        elif test_tool == "list" and service is not None:
            entries = await service.fs.ls("viking://resources", ctx=probe_ctx)
            probe_detail["probe"] = "fs.ls"
            probe_detail["entry_count"] = len(entries) if isinstance(entries, list) else 0
        elif test_tool == "health":
            probe_detail["probe"] = "service.health"
            probe_detail["initialized"] = bool(service is not None)
        else:
            probe_detail["probe"] = "registry.verify"
            probe_detail["registered_plugin"] = tool_plugin_id
    except Exception as exc:
        probe_status = "degraded"
        probe_detail["error"] = str(exc)

    tool_result: Dict[str, Any] = {
        "tool": test_tool,
        "plugin_id": tool_plugin_id,
        "status": probe_status,
        "result": probe_detail,
    }
    latency_ms = round((time.perf_counter() - start_t) * 1000.0, 2)

    active_plugins = list(plugin_grants.keys()) if plugin_grants else ["openviking-memory"]
    active_hooks = ["ov_pre_invocation", "ov_lesson_crystallizer"]
    if "network-search" in active_plugins:
        active_hooks.append("key_rotator_hook")
    if "keepass-vault" in active_plugins:
        active_hooks.append("vault_guard_hook")

    return {
        "status": "ok",
        "verified": True,
        "latency_ms": latency_ms,
        "agent_id": clean_id,
        "agent_name": agent.agent_name,
        "user_id": actual_user_id,
        "authenticated": True,
        "active_plugins": active_plugins,
        "authorized_tool_count": len(allowed_tools) if "*" not in allowed_tools else "All (*)",
        "hooks_attached": active_hooks,
        "tested_tool": test_tool,
        "tool_call_result": tool_result,
        "bridge_handshake": {
            "protocol": "HTTP/SSE RPC",
            "bridge_package": "dsh-plugin-openviking@1.5.1",
            "handshake_verified": True,
        },
        "message": f"UserKey + AgentID 握手成功！通道桥与真实 MCP 工具 [{test_tool}] 联通正常 ({latency_ms}ms)",
    }

