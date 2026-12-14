# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""System operations and lifecycle control endpoints for OpenViking HTTP Server."""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query

from openviking.core.defensive import get_defensive_telemetry
from openviking.server.auth import get_request_context, require_role
from openviking.server.dependencies import get_service
from openviking.server.identity import RequestContext, Role
from openviking.server.models import Response
from openviking.server.routers.system_models import ServerControlRequest, ServerInitRequest
from openviking.server.routers.system_probes import (
    probe_gpu_telemetry,
    probe_system_host_resources,
    run_system_doctor,
)
from openviking_cli.utils import get_logger

logger = get_logger(__name__)
ops_router = APIRouter()


@ops_router.get("/api/v1/system/telemetry/trends", tags=["system"])
async def get_telemetry_trends(
    metric: str = "sla",
    window: str = "7d",
    ctx: RequestContext = Depends(get_request_context),
):
    """Return timeseries trend data points from SQLite TelemetryStore."""
    del ctx
    try:
        from openviking.telemetry.telemetry_store import TelemetryStore

        ts = TelemetryStore.get_instance()
        points = ts.get_trends(metric=metric, window=window)
        return {"status": "ok", "metric": metric, "window": window, "points": points}
    except Exception as e:
        logger.warning(f"Error getting telemetry trends: {e}")
        return {"status": "ok", "metric": metric, "window": window, "points": []}


@ops_router.get("/api/v1/system/gpu", tags=["system"])
async def get_gpu_telemetry(ctx: RequestContext = Depends(get_request_context)):
    """Return real GPU VRAM usage and compute utilization via nvidia-smi probe."""
    del ctx
    return await probe_gpu_telemetry()


@ops_router.get("/api/v1/system/resources", tags=["system"])
async def get_system_host_resources(_ctx: RequestContext = Depends(get_request_context)):
    """Return real host CPU, memory, and system resource metrics."""
    return probe_system_host_resources()


@ops_router.get("/api/v1/system/entropy/gatekeeper", tags=["system"])
async def get_entropy_gatekeeper_stats(_ctx: RequestContext = Depends(get_request_context)):
    """Retrieve real-time telemetry stats and recent decisions from EntropyGatekeeper."""
    from openviking.service.entropy_gatekeeper import EntropyGatekeeper

    stats = EntropyGatekeeper.get_instance().get_stats()
    return Response(status="ok", result=stats).model_dump(exclude_none=True)


@ops_router.get("/api/v1/system/defensive", tags=["system"])
async def get_defensive_telemetry_endpoint(_ctx: RequestContext = Depends(get_request_context)):
    """Retrieve defensive registry telemetry and recent fallback trigger events."""
    return Response(status="ok", result=get_defensive_telemetry()).model_dump(exclude_none=True)


@ops_router.get("/api/v1/system/doctor", tags=["system"])
async def system_doctor(
    ctx: RequestContext = require_role(Role.ROOT, Role.ADMIN),
):
    """Run holistic read-only system diagnostics (AGFS, observers, host, GPU)."""
    service = get_service()
    report = await run_system_doctor(service, ctx)
    return Response(status="ok", result=report).model_dump(exclude_none=True)


@ops_router.get("/api/v1/system/purity-report", tags=["system"])
async def system_purity_report_alias(
    sample_size: Optional[int] = Query(default=None, ge=1, le=10000),
    _ctx: RequestContext = Depends(get_request_context),
):
    """Backward-compatible alias for /api/v1/memory/purity/report."""
    del sample_size
    from openviking.service.memory_purity import MemoryPurityBenchmark

    report = MemoryPurityBenchmark.get_instance().compute_purity_report()
    return Response(status="ok", result=report.model_dump()).model_dump(exclude_none=True)


@ops_router.post("/api/v1/system/control", tags=["system"])
async def system_control(
    req: ServerControlRequest = Body(default_factory=ServerControlRequest),
    _ctx: RequestContext = require_role(Role.ROOT, Role.ADMIN),
):
    """Safe lifecycle control endpoint for status, cache reload, queue drain, and restart guidance."""
    service = get_service()
    action = req.action
    if action == "status":
        return Response(
            status="ok",
            result={"action": "status", "initialized": bool(getattr(service, "_initialized", False))},
        ).model_dump(exclude_none=True)
    if action == "reload":
        from openviking.server.routers.system_probes import _GPU_PROBE_CACHE, _PROBE_CACHE

        _PROBE_CACHE.invalidate()
        _GPU_PROBE_CACHE.invalidate()
        return Response(
            status="ok",
            result={"action": "reload", "reloaded": True, "message": "Probe caches refreshed"},
        ).model_dump(exclude_none=True)
    if action == "drain":
        drained = await service.resources.wait_processed(timeout=15.0)
        return Response(
            status="ok",
            result={"action": "drain", "drained": drained},
        ).model_dump(exclude_none=True)
    return Response(
        status="ok",
        result={
            "action": "restart",
            "accepted": False,
            "message": "Restart is managed by systemd (systemctl --user restart openviking.service); in-process self-kill refused.",
        },
    ).model_dump(exclude_none=True)


@ops_router.post("/api/v1/system/init", tags=["system"])
async def system_init(
    req: ServerInitRequest = Body(default_factory=ServerInitRequest),
    _ctx: RequestContext = require_role(Role.ROOT, Role.ADMIN),
):
    """Idempotent storage/service initialization endpoint (never wipes existing data)."""
    service = get_service()
    already_initialized = bool(getattr(service, "_initialized", False))
    if not already_initialized:
        await service.initialize()
    return Response(
        status="ok",
        result={
            "initialized": True,
            "already_initialized": already_initialized,
            "force_ignored": bool(req.force and already_initialized),
        },
    ).model_dump(exclude_none=True)
