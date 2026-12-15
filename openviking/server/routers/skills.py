# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Agent-scope skill management endpoints for OpenViking HTTP Server."""

import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, WebSocket
from fastapi import Path as ApiPath
from fastapi.responses import StreamingResponse


from openviking.core.namespace import canonical_user_root
from openviking.core.path_variables import resolve_path_variables
from openviking.service.session_shared_brain import list_shared_user_ids
from openviking.core.skill_loader import validate_skill_format
from openviking.core.uri_validation import validate_request_viking_uri
from openviking.server.auth import get_request_context
from openviking.server.dependencies import get_service
from openviking.server.identity import RequestContext
from openviking.server.models import Response
from openviking.server.routers.skills_helpers import (
    _agent_skills_root,
    _entry_looks_like_skill,
    _list_skills_from_root,
    _require_skill,
    _run_skills_retina,
    _skill_md_uri,
    _skill_name_from_uri,
    _skill_root_uri,
    _skill_summary_from_hit,
    _sort_skills_by_roi,
    _validate_skill_name,
)
from openviking.server.routers.skills_models import (
    FindSkillsRequest,
    UpdateSkillRequest,
    ValidateSkillRequest,
)
from openviking.server.skill_source_metadata import (
    persist_skill_source_metadata,
    read_skill_source_metadata,
)
from openviking.server.routers.skills_list_cache import (
    get_cached_skills_response,
    invalidate_skills_list_cache,
    make_skills_cache_key,
    set_cached_skills_response,
)
from openviking.server.telemetry import run_operation
from openviking.service.skill_integrity import (
    _read_skill_detail,
)
from openviking.service.skill_telemetry import SkillTelemetryStore
from openviking.service.skill_updater import execute_skill_update
from openviking_cli.exceptions import InvalidArgumentError

router = APIRouter(prefix="/api/v1/skills", tags=["skills"])

__all__ = [
    "router",
    "UpdateSkillRequest",
    "FindSkillsRequest",
    "ValidateSkillRequest",
    "persist_skill_source_metadata",
    "read_skill_source_metadata",
    "_entry_looks_like_skill",
    "_require_skill",
    "_skill_root_uri",
    "_skill_md_uri",
    "_skill_name_from_uri",
    "_agent_skills_root",
    "_validate_skill_name",
    "_list_skills_from_root",
    "_read_skill_detail",
]


@router.get("")
async def list_skills(
    node_limit: int = 1000,
    target_uri: Optional[str] = None,
    sort_by: Optional[str] = None,
    _ctx: RequestContext = Depends(get_request_context),
):
    """List installed agent skills with optional ROI-based auto-promotion."""
    del node_limit
    service = get_service()
    if target_uri:
        resolved_uri = validate_request_viking_uri(
            resolve_path_variables(target_uri), _ctx, field_name="target_uri"
        )
        skills = await _list_skills_from_root(service, _ctx, resolved_uri)
        return Response(
            status="ok", result={"root_uri": resolved_uri, "skills": skills, "total": len(skills)}
        )
    # 核心公理：技能为公共能力资产，唯一真相源为 viking://agent/skills
    cache_key = make_skills_cache_key(service, _ctx, sort_by=sort_by)
    cached_result = get_cached_skills_response(cache_key)
    if cached_result is not None:
        return Response(status="ok", result=cached_result)

    agent_skills = await _list_skills_from_root(service, _ctx, "viking://agent/skills")
    if getattr(_ctx, "shared_brain", False) and getattr(service, "viking_fs", None) is not None:
        user_ids = await list_shared_user_ids(service.viking_fs, _ctx)
        user_skill_lists = await asyncio.gather(
            *[
                _list_skills_from_root(service, _ctx, f"viking://user/{uid}/skills")
                for uid in user_ids
            ]
        )
        user_skills = [s for batch in user_skill_lists for s in batch]
    else:
        user_skills = await _list_skills_from_root(
            service, _ctx, f"{canonical_user_root(_ctx)}/skills"
        )
    # 按技能名称强制全局唯一去重，彻底消除双作用域 404 幽灵重复
    seen_names = set()
    deduped_skills = []
    for s in [*agent_skills, *user_skills]:
        name = s.get("name")
        if name and name not in seen_names:
            seen_names.add(name)
            deduped_skills.append(s)

    if sort_by == "roi":
        _sort_skills_by_roi(deduped_skills)

    payload = {
        "root_uris": ["viking://agent/skills"],
        "skills": deduped_skills,
        "total": len(deduped_skills),
        "sort_by": sort_by or "default",
    }
    set_cached_skills_response(cache_key, payload)
    return Response(status="ok", result=payload)


@router.post("/find")
async def find_skills(
    request: FindSkillsRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Find agent skills by semantic search."""
    service = get_service()
    target_uri = request.target_uri
    if target_uri:
        resolved_uri = validate_request_viking_uri(
            resolve_path_variables(target_uri), _ctx, field_name="target_uri"
        )
        execution = await run_operation(
            operation="skills.find",
            telemetry=request.telemetry,
            fn=lambda: service.search.find(
                query=request.query,
                ctx=_ctx,
                target_uri=resolved_uri,
                limit=request.limit,
                score_threshold=request.score_threshold,
                level=request.level,
            ),
        )
        result = execution.result
        result_dict = result.to_dict() if hasattr(result, "to_dict") else dict(result or {})
        hits = [_skill_summary_from_hit(hit) for hit in result_dict.get("skills", [])]
        return Response(
            status="ok",
            result={"root_uri": resolved_uri, "skills": hits, "total": len(hits)},
            telemetry=execution.telemetry,
        ).model_dump(exclude_none=True)

    user_root = (
        "viking://user"
        if getattr(_ctx, "shared_brain", False)
        else f"{canonical_user_root(_ctx)}/skills"
    )
    agent_root = "viking://agent/skills"

    user_execution, agent_execution = await asyncio.gather(
        run_operation(
            operation="skills.find",
            telemetry=request.telemetry,
            fn=lambda: service.search.find(
                query=request.query,
                ctx=_ctx,
                target_uri=user_root,
                limit=request.limit,
                score_threshold=request.score_threshold,
                level=request.level,
            ),
        ),
        run_operation(
            operation="skills.find",
            telemetry=request.telemetry,
            fn=lambda: service.search.find(
                query=request.query,
                ctx=_ctx,
                target_uri=agent_root,
                limit=request.limit,
                score_threshold=request.score_threshold,
                level=request.level,
            ),
        ),
    )

    user_result = user_execution.result
    user_result_dict = (
        user_result.to_dict() if hasattr(user_result, "to_dict") else dict(user_result or {})
    )
    user_hits = [_skill_summary_from_hit(hit) for hit in user_result_dict.get("skills", [])]

    agent_result = agent_execution.result
    agent_result_dict = (
        agent_result.to_dict() if hasattr(agent_result, "to_dict") else dict(agent_result or {})
    )
    agent_hits = [_skill_summary_from_hit(hit) for hit in agent_result_dict.get("skills", [])]

    seen_hit_names = set()
    deduped_hits = []
    for hit in [*agent_hits, *user_hits]:
        name = hit.get("name")
        if name and name not in seen_hit_names:
            seen_hit_names.add(name)
            deduped_hits.append(hit)

    if deduped_hits:
        q_lower = request.query.lower()
        def _hit_sort_key(hit):
            base_score = float(hit.get("score", 0.0) or 0.0)
            triggers = hit.get("triggers", []) or []
            matched_len = sum(len(t) for t in triggers if t and str(t).lower() in q_lower)
            return (base_score + 0.005 * matched_len, base_score)
        deduped_hits.sort(key=_hit_sort_key, reverse=True)

    return Response(
        status="ok",
        result={
            "root_uris": [agent_root],
            "skills": deduped_hits,
            "total": len(deduped_hits),
        },
        telemetry=agent_execution.telemetry,
    ).model_dump(exclude_none=True)


@router.post("/validate")
async def validate_skill(
    request: ValidateSkillRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Validate a SKILL.md payload using Agent Skills formatting rules."""
    del _ctx
    result = validate_skill_format(
        request.data,
        strict=request.strict,
        skill_dir_name=request.skill_dir_name,
        source_path=request.source_path,
    )
    return Response(status="ok", result=result)


@router.get("/telemetry/roi")
async def get_skill_roi_telemetry(
    days: int = 30,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Retrieve skill invocation telemetry, ROI ranking, and dormant/zombie warnings."""
    registered_names = []
    try:
        service = get_service()
        agent_skills = await _list_skills_from_root(service, _ctx, "viking://agent/skills")
        registered_names = [s.get("name") for s in agent_skills if s.get("name")]
    except Exception:
        pass
    report = SkillTelemetryStore.get_instance().get_telemetry_report(
        days=days,
        all_registered_skills=registered_names,
    )
    return Response(status="ok", result=report)


@router.post("/telemetry/record")
async def record_skill_telemetry_event(
    payload: Dict[str, Any],
    _ctx: RequestContext = Depends(get_request_context),
):
    """Record a skill execution event (invocations, tokens saved, latency) from agents."""
    skill_id = payload.get("skill_id") or ""
    if not skill_id:
        raise InvalidArgumentError("Missing required field: skill_id")
    event_id = SkillTelemetryStore.get_instance().record_event(
        skill_id=skill_id,
        bundle_name=payload.get("bundle_name"),
        event_type=payload.get("event_type", "invoke"),
        success=bool(payload.get("success", True)),
        tokens_saved=int(payload.get("tokens_saved", 0)),
        latency_ms=float(payload.get("latency_ms", 0.0)),
        caller_agent=payload.get("caller_agent", getattr(_ctx, "agent_id", "unknown")),
    )
    return Response(status="ok", result={"event_id": event_id})


@router.get("/retina/status")
async def get_skill_retina_status(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get audit and physical identity status for skills roots."""
    return Response(
        status="ok",
        result=await _run_skills_retina(get_service(), _ctx, heal=False),
    )


@router.post("/retina/audit")
async def audit_skills_retina(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Trigger physical retina audit on skills roots."""
    return Response(
        status="ok",
        result=await _run_skills_retina(get_service(), _ctx, heal=False),
    )


@router.post("/retina/heal")
async def heal_skills_retina(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Trigger physical retina self-healing on skills roots."""
    return Response(
        status="ok",
        result=await _run_skills_retina(get_service(), _ctx, heal=True),
    )


@router.get("/events")
async def stream_skill_events(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Stream real-time skill mutation events via SSE."""
    del _ctx
    from openviking.service.skill_event_bus import SkillEventBus
    bus = SkillEventBus.get_instance()
    return StreamingResponse(
        bus.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.websocket("/ws")
async def websocket_skill_events(websocket: WebSocket) -> None:
    """Full-duplex WebSocket endpoint for real-time skill mutation and pipeline events."""
    from openviking.server.auth import resolve_identity
    from openviking_cli.exceptions import InvalidArgumentError, PermissionDeniedError, UnauthenticatedError

    try:
        api_key = websocket.headers.get("x-api-key") or websocket.query_params.get("api_key")
        await resolve_identity(
            websocket,  # type: ignore[arg-type]
            x_api_key=api_key,
            authorization=websocket.headers.get("authorization"),
            x_openviking_account=websocket.headers.get("x-openviking-account"),
            x_openviking_user=websocket.headers.get("x-openviking-user"),
        )
    except (UnauthenticatedError, PermissionDeniedError, InvalidArgumentError):
        await websocket.close(code=1008)
        return

    from openviking.service.skill_event_bus import SkillEventBus
    bus = SkillEventBus.get_instance()
    await bus.subscribe_ws(websocket)


@router.get("/{skill_name}")
async def get_skill(
    skill_name: str = ApiPath(..., description="Skill name"),
    target_uri: Optional[str] = None,
    include_content: Optional[bool] = None,
    include_files: bool = True,
    include_integrity: bool = False,
    include_source: bool = False,
    level: Optional[int] = None,
    compact: bool = False,
    budget_tokens: Optional[int] = None,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Show one installed agent skill with optional runtime compact injection."""
    if level is not None and level not in {0, 1, 2}:
        raise InvalidArgumentError(
            "Skill show level must be 0, 1, or 2",
            details={"field": "level", "allowed": [0, 1, 2]},
        )
    from openviking.service.skill_aliasing_router import EXPLICIT_ALIASES
    effective_name = EXPLICIT_ALIASES.get(skill_name, skill_name)
    result = None
    try:
        service = get_service()
        root_uri = await _require_skill(service, _ctx, effective_name, target_uri)
        result = await _read_skill_detail(
            service,
            _ctx,
            skill_name=effective_name,
            root_uri=root_uri,
            include_content=include_content,
            include_files=include_files,
            include_integrity=include_integrity,
            include_source=include_source,
            level=level,
        )
        if result and isinstance(result, dict) and skill_name != effective_name:
            result["alias_of"] = effective_name
            result["requested_name"] = skill_name
    except Exception as exc:
        # Fallback to SkillAliasingRouter virtual projection
        from openviking.service.skill_aliasing_router import SkillAliasingRouter
        aliasing_router = SkillAliasingRouter()
        virtual_skill = aliasing_router.get_virtual_skill(skill_name)
        if virtual_skill:
            result = virtual_skill
        else:
            raise exc


    if result and isinstance(result, dict) and (compact or budget_tokens):
        from openviking.service.skill_injection_service import SkillInjectionService
        SkillInjectionService.get_instance().inject_into_dict(
            result, compact=compact, budget_tokens=budget_tokens
        )

    # Record JIT telemetry event (fail-open)
    if result and isinstance(result, dict):
        try:
            tokens_saved = int(result.get("tokens_saved", 500 if (compact or budget_tokens) else 0))
            SkillTelemetryStore.get_instance().record_event(
                skill_id=skill_name,
                bundle_name=result.get("parent_bundle") or skill_name,
                event_type="jit_read",
                success=True,
                tokens_saved=tokens_saved,
                caller_agent=getattr(_ctx, "agent_id", "unknown"),
            )
        except Exception:
            pass

    return Response(status="ok", result=result)



@router.put("/{skill_name}")
async def update_skill(
    http_request: Request,
    request: UpdateSkillRequest,
    skill_name: str = ApiPath(..., description="Skill name"),
    _ctx: RequestContext = Depends(get_request_context),
):
    """Replace an existing agent skill with new content."""
    service = get_service()
    root_uri = await _require_skill(service, _ctx, skill_name, request.target_uri)
    execution = await execute_skill_update(
        http_request=http_request,
        request=request,
        skill_name=skill_name,
        root_uri=root_uri,
        ctx=_ctx,
        service=service,
        persist_metadata_fn=persist_skill_source_metadata,
    )
    from openviking.service.skill_event_bus import SkillEventBus, SkillEvent
    SkillEventBus.get_instance().emit(SkillEvent.SKILL_UPDATED, {"name": skill_name})
    invalidate_skills_list_cache()
    return Response(
        status="ok",
        result=execution.result,
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.delete("/{skill_name}")
async def delete_skill(
    skill_name: str = ApiPath(..., description="Skill name"),
    target_uri: Optional[str] = None,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Remove one installed agent skill."""
    service = get_service()
    root_uri = await _require_skill(service, _ctx, skill_name, target_uri)
    result = await service.fs.rm(root_uri, ctx=_ctx, recursive=True)
    privacy_deleted = False
    privacy = service.privacy_configs
    if privacy is not None:
        privacy_deleted = await privacy.delete(_ctx, "skill", skill_name)
    response_result: Dict[str, Any] = {"name": skill_name, "uri": root_uri, "root_uri": root_uri}
    if isinstance(result, dict) and "estimated_deleted_count" in result:
        response_result["estimated_deleted_count"] = result["estimated_deleted_count"]
    response_result["privacy_deleted"] = privacy_deleted

    from openviking.service.skill_event_bus import SkillEventBus, SkillEvent
    SkillEventBus.get_instance().emit(SkillEvent.SKILL_DELETED, {"name": skill_name})
    invalidate_skills_list_cache()

    return Response(status="ok", result=response_result)

