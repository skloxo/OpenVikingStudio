# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""REST Endpoints for Valet Ingestion Engine & Anti-Entropy Gate.

(Card-Memory-ValetIngestion-AntiEntropyGate / v1.5.36)
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from openviking.core.path_variables import resolve_path_variables
from openviking.core.uri_validation import validate_request_viking_uri
from openviking.server.auth import get_request_context
from openviking.server.dependencies import get_service_or_none
from openviking.server.identity import RequestContext, Role
from openviking.service.valet_ingestion import ValetIngestionEngine, ValetTicket
from openviking.storage.acl import AclAction
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/valet", tags=["valet-ingestion"])


def _can_access_valet_ticket(ctx: RequestContext, ticket: ValetTicket) -> bool:
    """Enforce tenant isolation while preserving seamless shared_brain access within an account."""
    if ctx.role in (Role.ROOT, Role.ADMIN):
        return True
    ticket_account = getattr(ticket, "account_id", "") or "default"
    ticket_user = getattr(ticket, "user_id", "") or "default"
    if ticket_account != ctx.user.account_id:
        return False
    if getattr(ctx, "shared_brain", False):
        return True
    return ticket_user == ctx.user.user_id


async def _ensure_valet_write_acl(uri: str, ctx: RequestContext) -> str:
    canonical_uri = validate_request_viking_uri(resolve_path_variables(uri), ctx)
    service = get_service_or_none()
    viking_fs = getattr(service, "viking_fs", None) if service is not None else None
    if viking_fs is not None and hasattr(viking_fs, "_ensure_access"):
        await viking_fs._ensure_access(canonical_uri, ctx, action=AclAction.WRITE)
    return canonical_uri


class HandoverRequest(BaseModel):
    uri: str = Field(..., description="Target canonical viking:// URI")
    content: str = Field(..., description="Payload markdown or text content")
    source: str = Field("api", description="Source channel (api, webdav, mcp, worker)")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Metadata key-value map")
    caller: str = Field("Agent", description="Caller identifier or agent name")


class HandoverItem(BaseModel):
    uri: str = Field(..., description="Target canonical viking:// URI")
    content: str = Field(..., description="Payload content")
    source: str = Field("batch", description="Source channel")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)
    caller: str = Field("BatchAgent")


class BatchHandoverRequest(BaseModel):
    items: List[HandoverItem] = Field(..., description="List of items for high-throughput batch handover")


@router.post("/handover", status_code=status.HTTP_202_ACCEPTED)
async def valet_handover(
    req: HandoverRequest,
    response: Response,
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Driver hands over payload, instantly returns HTTP 202 Ticket (<2ms)."""
    uri = await _ensure_valet_write_acl(req.uri, ctx)
    engine = ValetIngestionEngine.get_instance()
    ticket = engine.handover(
        uri=uri,
        content=req.content,
        source=req.source,
        metadata=req.metadata,
        caller=req.caller or (ctx.user.user_id if ctx.user else "Agent"),
        account_id=ctx.user.account_id,
        user_id=ctx.user.user_id,
    )
    response.status_code = status.HTTP_202_ACCEPTED
    return ticket.to_dict()


@router.get("/ticket/{ticket_id}")
async def get_ticket(
    ticket_id: str,
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Retrieve ticket status from the Valet Ingestion Engine."""
    engine = ValetIngestionEngine.get_instance()
    ticket = engine.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Valet ticket not found: {ticket_id}")
    if not _can_access_valet_ticket(ctx, ticket):
        raise HTTPException(status_code=403, detail=f"Access denied for valet ticket: {ticket_id}")
    return ticket.to_dict()


@router.get("/tickets")
async def list_tickets(
    limit: int = Query(50, ge=1, le=200, description="Maximum number of recent tickets to return"),
    ctx: RequestContext = Depends(get_request_context),
) -> List[Dict[str, Any]]:
    """List recent tickets processed by Valet Ingestion Engine."""
    engine = ValetIngestionEngine.get_instance()
    tickets = engine.list_tickets(limit=limit)
    return [t.to_dict() for t in tickets if _can_access_valet_ticket(ctx, t)]


@router.get("/stats")
async def get_valet_stats(
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Retrieve real-time metrics (throughput, handover latency, queue depth, dedup ratio)."""
    engine = ValetIngestionEngine.get_instance()
    return engine.get_valet_stats()


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED)
async def batch_valet_handover(
    req: BatchHandoverRequest,
    response: Response,
    ctx: RequestContext = Depends(get_request_context),
) -> List[Dict[str, Any]]:
    """Batch handover of multiple knowledge nodes with non-blocking 202 tickets."""
    engine = ValetIngestionEngine.get_instance()
    tickets: List[Dict[str, Any]] = []
    for item in req.items:
        uri = await _ensure_valet_write_acl(item.uri, ctx)
        t = engine.handover(
            uri=uri,
            content=item.content,
            source=item.source,
            metadata=item.metadata,
            caller=item.caller or (ctx.user.user_id if ctx.user else "BatchAgent"),
            account_id=ctx.user.account_id,
            user_id=ctx.user.user_id,
        )
        tickets.append(t.to_dict())
    response.status_code = status.HTTP_202_ACCEPTED
    return tickets
