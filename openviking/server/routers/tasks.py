# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Task tracking endpoints for OpenViking HTTP Server.

Provides observability for background operations (e.g. session commit
with ``wait=false``).  Callers receive a ``task_id`` and can poll these
endpoints to check completion, results, or errors.
"""

import logging
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel

logger = logging.getLogger("openviking.server.routers.tasks")

from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext, Role
from openviking.server.models import Response
from openviking.server.routers.tasks_pagination import (
    matches_task_query,
    paginate_tasks_cursor,
)
from openviking.service.task_store import SYSTEM_TASK_ACCOUNT_ID, SYSTEM_TASK_USER_ID
from openviking.service.task_tracker import TaskRecord, TaskStatus, TaskTracker, get_task_tracker
from openviking_cli.exceptions import (
    FailedPreconditionError,
    InvalidArgumentError,
    OpenVikingError,
    PermissionDeniedError,
)

router = APIRouter(prefix="/api/v1", tags=["tasks"])


def _scoped_user_id(ctx: RequestContext) -> Optional[str]:
    if ctx.role == Role.ROOT or getattr(ctx, "shared_brain", False):
        return None
    return ctx.user.user_id


class BusinessJobPayload(BaseModel):
    task_id: Optional[str] = None
    human_title: str
    task_type: str = "business_job"
    initiator: str = "Agent"
    status: str = "running"
    resource_id: Optional[str] = None
    stage: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None
    deliverable: Optional[Dict[str, Any]] = None
    message: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    meta_extra: Optional[Dict[str, Any]] = None


@router.post("/tasks/business")
async def report_business_job(
    payload: BusinessJobPayload,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Register or update an agent/business job with human-friendly title, progress, and deliverable."""
    tracker = get_task_tracker()
    account_id = "default" if _ctx.role == Role.ROOT else _ctx.account_id
    user_id = None if _ctx.role == Role.ROOT else _ctx.user.user_id

    tid = payload.task_id or f"biz_{uuid4().hex[:12]}"
    meta = {
        "is_business": True,
        "human_title": payload.human_title,
        "initiator": payload.initiator,
        "deliverable": payload.deliverable,
        "progress": payload.progress,
        "message": payload.message,
    }
    if payload.resource_id:
        meta["resource_id"] = payload.resource_id
    if payload.meta_extra:
        meta.update(payload.meta_extra)

    existing = await tracker.get(tid, account_id=account_id, user_id=user_id)
    if existing is None and _ctx.role == Role.ROOT:
        existing = await tracker.get(
            tid,
            account_id=SYSTEM_TASK_ACCOUNT_ID,
            user_id=SYSTEM_TASK_USER_ID,
        )

    res_data = payload.result or (
        {"deliverable": payload.deliverable, "progress": payload.progress, "message": payload.message}
        if payload.status == "completed"
        else None
    )

    if existing is None:
        rec = TaskRecord(
            task_id=tid,
            task_type=payload.task_type,
            status=TaskStatus.RUNNING if payload.status == "running" else (TaskStatus.COMPLETED if payload.status == "completed" else TaskStatus.FAILED),
            account_id=account_id,
            user_id=user_id,
            resource_id=payload.resource_id,
            stage=payload.stage or ("completed" if payload.status == "completed" else "running"),
            meta=meta,
            result=res_data,
        )
        await tracker._create_on_owner(rec, check_existing=False)
    else:
        existing.meta.update(meta)
        if payload.resource_id:
            existing.resource_id = payload.resource_id
        if payload.stage:
            existing.stage = payload.stage
        if payload.status == "completed":
            await tracker.complete(
                tid,
                result=res_data,
                account_id=existing.account_id,
                user_id=existing.user_id,
            )
        elif payload.status == "failed":
            await tracker.fail(
                tid,
                error=payload.message or "Task failed",
                account_id=existing.account_id,
                user_id=existing.user_id,
            )
        else:
            await tracker.update_stage(
                tid,
                stage="running",
                account_id=existing.account_id,
                user_id=existing.user_id,
            )

    return Response(
        status="ok",
        result={
            "task_id": tid,
            "status": payload.status,
            "human_title": payload.human_title,
        },
    )



@router.get("/tasks/valet/ticket/{ticket_id}")
async def get_valet_ticket(ticket_id: str, _ctx: RequestContext = Depends(get_request_context)):
    """Retrieve ticket status from the Valet Ingestion Engine."""
    from openviking.server.routers.valet import _can_access_valet_ticket
    from openviking.service.valet_ingestion import ValetIngestionEngine
    from openviking_cli.exceptions import PermissionDeniedError

    engine = ValetIngestionEngine.get_instance()
    ticket = engine.get_ticket(ticket_id)
    if not ticket:
        raise OpenVikingError(
            f"Valet ticket not found: {ticket_id}",
            code="NOT_FOUND",
            details={"ticket_id": ticket_id},
        )
    if not _can_access_valet_ticket(_ctx, ticket):
        raise PermissionDeniedError(f"Access denied for valet ticket: {ticket_id}")
    return Response(status="ok", result=ticket.to_dict())


@router.get("/tasks/dual_track")
async def get_dual_track_tasks(
    limit: int = Query(50, le=200, description="Max tasks per track"),
    _ctx: RequestContext = Depends(get_request_context),
):
    """Retrieve tasks categorized into Human-Friendly Business Jobs and System Maintenance Ops."""
    from openviking.service.entropy_gatekeeper import EntropyGatekeeper

    tracker = get_task_tracker()
    raw_tasks = await tracker.list_tasks(limit=limit * 2)

    business_jobs = []
    system_ops = []
    completed_deliverables = 0

    # 1. First collect business jobs from active and recent Valet Ingestion tickets
    try:
        from pathlib import Path
        from openviking.service.valet_ingestion import ValetIngestionEngine

        valet_engine = ValetIngestionEngine.get_instance()
        valet_tickets = valet_engine.list_tickets(limit=limit)
        seen_tickets = set()
        for vt in valet_tickets:
            seen_tickets.add(vt.ticket_id)
            is_done = vt.status == "parked"
            is_parking = vt.status in ("accepted", "parking")
            progress = {
                "completed": 1 if is_done else 0,
                "total": 1,
                "unit": "个节点",
            }
            deliverable = None
            if vt.deliverable_uri:
                deliverable = {
                    "uri": vt.deliverable_uri,
                    "label": "成果物直达",
                    "action_type": "view_memory",
                }
            name = Path(vt.uri).name
            if name.endswith(".md"):
                name = name[:-3]
            title = name

            business_jobs.append({
                "task_id": vt.ticket_id,
                "task_type": "valet_parking",
                "status": "completed" if is_done else ("running" if is_parking else "failed"),
                "human_title": title,
                "initiator": vt.initiator or "Agent",
                "resource_id": vt.uri,
                "created_at": vt.created_at,
                "updated_at": vt.created_at,
                "deliverable": deliverable,
                "progress": progress,
                "message": vt.message,
            })
            if is_done and deliverable:
                completed_deliverables += 1
    except Exception as e:
        logger.debug("Failed to list valet tickets: %s", e)
        seen_tickets = set()

    for t in raw_tasks:
        if t.task_id in seen_tickets:
            continue
        td = t.to_dict()
        meta = td.get("meta") or {}
        res = td.get("result") or {}
        task_type = t.task_type

        # Check if it's a first-class business job
        is_business = meta.get("is_business") or task_type in {
            "valet_parking",
            "batch_digest",
            "official_digest",
            "node_rebuild",
            "session_distill",
        }

        # Deliverable link closure
        deliverable = res.get("deliverable") or meta.get("deliverable")
        if deliverable and t.status.value == "completed":
            completed_deliverables += 1

        if is_business:
            human_title = meta.get("human_title")
            if not human_title:
                human_title = f"业务作业：{task_type.replace('_', ' ').title()}"
            td["human_title"] = human_title
            td["initiator"] = meta.get("initiator", "Agent")
            td["deliverable"] = deliverable
            td["progress"] = res.get("progress") or meta.get("progress") or {
                "completed": 1 if t.status.value == "completed" else 0,
                "total": 1,
                "unit": "个节点",
            }
            business_jobs.append(td)
        else:
            # Humanize machine codes for system ops
            short_id = t.task_id.split("-")[-1] if "-" in t.task_id else t.task_id[-6:]
            type_label = {
                "admin_reindex": "后台增量向量重排",
                "quality_gate": "系统周期质检守护",
                "memory_dream": "长周期记忆反思整理",
                "memory_compaction": "存储空间压缩收敛",
                "fact_mutation": "知识状态机变异校验",
                "entity_summarization": "实体全局拓扑归纳",
                "four_tier_governance": "四层信息退火巡检",
                "knowledge_hygiene_audit": "知识卫生全量巡检",
            }.get(task_type, f"系统运维工序 ({task_type})")
            td["human_title"] = f"{type_label} #{short_id}"
            system_ops.append(td)

    # Compute KPI metrics
    gatekeeper = EntropyGatekeeper.get_instance()
    kpi = {
        "active_business_jobs": sum(1 for j in business_jobs if j.get("status") in ("pending", "running")),
        "completed_deliverables_today": completed_deliverables,
        "saved_bytes": gatekeeper._stats.get("saved_bytes", 0),
        "total_probes": gatekeeper._stats.get("total_probes", 0),
    }

    return Response(
        status="ok",
        result={
            "business_jobs": business_jobs[:limit],
            "system_ops": system_ops[:limit],
            "kpi": kpi,
        },
    )


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get the status of a single background task."""
    tracker = get_task_tracker()
    if _ctx.role == Role.ROOT:
        task = await tracker.get(task_id)
        if task is None:
            task = await tracker.get(
                task_id,
                account_id=SYSTEM_TASK_ACCOUNT_ID,
                user_id=SYSTEM_TASK_USER_ID,
            )
    else:
        task = await tracker.get(
            task_id,
            account_id=_ctx.account_id,
            user_id=_scoped_user_id(_ctx),
        )
    if not task:
        raise OpenVikingError(
            "Task not found or expired",
            code="NOT_FOUND",
            details={"resource": task_id, "type": "task"},
        )
    return Response(status="ok", result=task.to_dict())


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Request cooperative cancellation of a background task."""
    if _ctx.role == Role.ROOT:
        raise PermissionDeniedError("ROOT may not cancel tasks")
    tracker = get_task_tracker()
    try:
        task = await tracker.cancel(
            task_id,
            account_id=_ctx.account_id,
            user_id=_scoped_user_id(_ctx),
        )
    except ValueError as exc:
        raise FailedPreconditionError(str(exc)) from exc
    if task is None:
        raise OpenVikingError(
            "Task not found or expired",
            code="NOT_FOUND",
            details={"resource": task_id, "type": "task"},
        )
    return Response(status="ok", result=task.to_dict())


@router.get("/tasks")
async def list_tasks(
    task_type: Optional[str] = Query(None, description="Filter by task type (e.g. session_commit)"),
    status: Optional[str] = Query(
        None,
        description="Filter by status (pending/running/cancelling/completed/failed/cancelled)",
    ),
    resource_id: Optional[str] = Query(None, description="Filter by resource ID (e.g. session_id)"),
    q: Optional[str] = Query(None, description="Optional keyword filter"),
    pagination: Optional[str] = Query(None, description="Optional pagination mode ('cursor')"),
    cursor: Optional[str] = Query(None, description="Opaque cursor for pagination=cursor"),
    limit: int = Query(50, ge=1, le=200, description="Max results"),
    _ctx: RequestContext = Depends(get_request_context),
):
    """List background tasks with optional filters and optional cursor pagination."""
    if pagination is not None and pagination != "cursor":
        raise InvalidArgumentError(f"Unsupported pagination mode: {pagination}")

    tracker = get_task_tracker()
    fetch_limit = TaskTracker.MAX_TASKS if (pagination == "cursor" or q) else limit
    tasks_by_id = {}
    if _ctx.role == Role.ROOT:
        all_store_tasks = []
        if hasattr(tracker._store, "list_all"):
            try:
                for payload in await tracker._store.list_all():
                    all_store_tasks.append(tracker._record_from_payload(payload))
                tracker._merge_loaded_tasks(all_store_tasks)
            except Exception:
                pass
        system_tasks = await tracker.list_tasks(
            task_type=task_type,
            status=status,
            resource_id=resource_id,
            limit=fetch_limit,
            account_id=SYSTEM_TASK_ACCOUNT_ID,
            user_id=SYSTEM_TASK_USER_ID,
        )
        default_tasks = await tracker.list_tasks(
            task_type=task_type,
            status=status,
            resource_id=resource_id,
            limit=fetch_limit,
            account_id="default",
            user_id=None,
        )
        cached_tasks = await tracker.list_tasks(
            task_type=task_type,
            status=status,
            resource_id=resource_id,
            limit=fetch_limit,
        )
        for task in cached_tasks:
            tasks_by_id[task.task_id] = task
        for task in default_tasks:
            tasks_by_id[task.task_id] = task
        for task in system_tasks:
            tasks_by_id[task.task_id] = task
    else:
        user_tasks = await tracker.list_tasks(
            task_type=task_type,
            status=status,
            resource_id=resource_id,
            limit=fetch_limit,
            account_id=_ctx.account_id,
            user_id=_scoped_user_id(_ctx),
        )
        system_tasks = await tracker.list_tasks(
            task_type=task_type,
            status=status,
            resource_id=resource_id,
            limit=fetch_limit,
            account_id=SYSTEM_TASK_ACCOUNT_ID,
            user_id=SYSTEM_TASK_USER_ID,
        )
        for task in user_tasks:
            tasks_by_id[task.task_id] = task
        for task in system_tasks:
            tasks_by_id.setdefault(task.task_id, task)

    if pagination == "cursor":
        return Response(
            status="ok",
            result=paginate_tasks_cursor(
                tasks_by_id.values(),
                limit=limit,
                cursor=cursor,
                q=q,
            ),
        )

    tasks = [t for t in tasks_by_id.values() if matches_task_query(t, q)]
    tasks.sort(key=lambda task: task.created_at, reverse=True)
    return Response(status="ok", result=[t.to_dict() for t in tasks[:limit]])


@router.delete("/tasks/{task_id}")
async def delete_task_endpoint(
    task_id: str,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Delete a single terminal (completed/failed/cancelled) task record."""
    tracker = get_task_tracker()
    account_id = None if _ctx.role == Role.ROOT else _ctx.account_id
    user_id = _scoped_user_id(_ctx)
    try:
        deleted = await tracker.delete_task(
            task_id,
            account_id=account_id,
            user_id=user_id,
        )
    except RuntimeError as exc:
        raise FailedPreconditionError(str(exc)) from exc
    if not deleted:
        raise OpenVikingError(
            "Task not found or active",
            code="NOT_FOUND",
            details={"resource": task_id, "type": "task"},
        )
    return Response(status="ok", result={"task_id": task_id, "deleted": True})


@router.post("/tasks/clear-failed")
async def clear_failed_tasks(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Batch delete all failed and cancelled task records."""
    tracker = get_task_tracker()
    account_id = None if _ctx.role == Role.ROOT else _ctx.account_id
    user_id = _scoped_user_id(_ctx)
    deleted_count = await tracker.clear_terminal_tasks(
        account_id=account_id,
        user_id=user_id,
    )
    return Response(status="ok", result={"deleted_count": deleted_count})


class QualityGateTriggerRequest(BaseModel):
    mode: Optional[str] = None
    resource_id: Optional[str] = None
    threshold: Optional[float] = None
    queries: Optional[List[str]] = None
    reason: Optional[str] = None


@router.post("/tasks/trigger-quality-gate")
@router.post("/tasks/quality_gate")
async def trigger_quality_gate(
    reason: str = Query("manual_api_trigger", description="Reason for triggering"),
    body: Optional[QualityGateTriggerRequest] = Body(default=None),
    _ctx: RequestContext = Depends(get_request_context),
):
    """Trigger an immediate automated Quality Gate and Remediation cycle."""
    from openviking.service.entropy_watchdog import get_entropy_watchdog

    effective_reason = (
        (body.reason.strip() if body and body.reason else None)
        or (f"retry_{body.mode}" if body and body.mode else reason)
    )
    watchdog = get_entropy_watchdog()
    res = await watchdog.trigger_cycle(reason=effective_reason)
    if isinstance(res, dict) and "task_id" not in res and res.get("quality_gate_task_id"):
        res = {**res, "task_id": res["quality_gate_task_id"]}
    return Response(status="ok", result=res)


@router.post("/tasks/dispatch-anti-entropy")
async def dispatch_anti_entropy_task(
    task_type: str = Query(..., description="memory_dream | memory_compaction | fact_mutation | entity_summarization | four_tier_governance"),
    target: Optional[str] = Query(None, description="Optional target parameter (theme/URI/statement/entity/domain)"),
    dry_run: bool = Query(True, description="When true (default), scan and report metrics without mutating files"),
    _ctx: RequestContext = Depends(get_request_context),
):
    """Dispatch an anti-entropy task (memory_dream, memory_compaction, fact_mutation, entity_summarization, four_tier_governance)."""
    from openviking.service.entropy_watchdog import get_entropy_watchdog

    watchdog = get_entropy_watchdog()
    account_id = "default" if _ctx.role == Role.ROOT else _ctx.account_id

    if task_type == "memory_dream":
        tid = await watchdog.dispatch_memory_dream(theme=target or "general_reflection", account_id=account_id, dry_run=dry_run)
    elif task_type == "memory_compaction":
        tid = await watchdog.dispatch_memory_compaction(account_id=account_id, dry_run=dry_run)
    elif task_type == "fact_mutation":
        tid = await watchdog.dispatch_fact_mutation(source_doc=target or "session_stream", account_id=account_id, dry_run=dry_run)
    elif task_type == "entity_summarization":
        tid = await watchdog.dispatch_entity_summarization(entity=target or "OpenViking", account_id=account_id, dry_run=dry_run)
    elif task_type == "four_tier_governance":
        tid = await watchdog.dispatch_four_tier_governance(topic=target or "vector_entropy", account_id=account_id, dry_run=dry_run)
    else:
        raise OpenVikingError(f"Unsupported anti-entropy task type: {task_type}", code="INVALID_ARGUMENT")

    return Response(status="ok", result={"task_id": tid, "task_type": task_type, "dry_run": dry_run})


class TaskRetryPayload(BaseModel):
    reason: str = "manual_retry"


@router.post("/tasks/{task_id}/retry")
async def retry_task_endpoint(
    task_id: str,
    payload: Optional[TaskRetryPayload] = None,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Retry a failed or cancelled background task."""
    tracker = get_task_tracker()
    account_id = None if _ctx.role == Role.ROOT else _ctx.account_id
    user_id = _scoped_user_id(_ctx)
    reason = payload.reason if payload else "manual_retry"
    try:
        updated = await tracker.retry_task(
            task_id=task_id,
            reason=reason,
            account_id=account_id,
            user_id=user_id,
        )
        return Response(status="ok", result=updated.to_dict())
    except ValueError as exc:
        raise FailedPreconditionError(str(exc)) from exc


class FeishuReverseSyncPayload(BaseModel):
    feishu_task_id: str
    status: str  # todo | in_progress | done | failed | cancelled
    details: Optional[Dict[str, Any]] = None


@router.post("/tasks/feishu/reverse_sync")
async def feishu_reverse_sync_endpoint(
    payload: FeishuReverseSyncPayload,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Reflect external Feishu task status back into OpenViking task center."""
    from openviking.service.feishu_task_sync import FeishuTaskStatus, FeishuTaskSyncBridge

    bridge = FeishuTaskSyncBridge.get_instance()
    try:
        feishu_status = FeishuTaskStatus(payload.status)
    except ValueError:
        raise OpenVikingError(f"Invalid Feishu task status: {payload.status}", code="INVALID_ARGUMENT")

    updated = await bridge.trigger_reverse_sync_from_feishu(
        feishu_task_id=payload.feishu_task_id,
        new_status=feishu_status,
        details=payload.details,
    )
    if not updated:
        raise OpenVikingError(
            f"No linked internal task found for Feishu task: {payload.feishu_task_id}",
            code="NOT_FOUND",
        )
    return Response(status="ok", result=updated.to_dict())


@router.get("/tasks/feishu/sync_stats")
async def get_feishu_sync_stats(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get telemetry statistics and audit history for Feishu task synchronization."""
    from openviking.service.feishu_task_sync import FeishuTaskSyncBridge

    bridge = FeishuTaskSyncBridge.get_instance()
    return Response(
        status="ok",
        result={
            "stats": bridge.get_stats(),
            "history": bridge.get_history(limit=50),
            "is_configured": bridge.is_feishu_configured(),
        },
    )



