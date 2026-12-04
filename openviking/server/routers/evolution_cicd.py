# -*- coding: utf-8 -*-
"""REST API router for Evolution CI/CD Pipeline & Offline Dreaming Gate.

Card-Evolution-CICD-DreamingGate (v1.5.43)
Exposes endpoints for 7-stage evolution pipelines, Dreaming defect mining,
autonomy ladder controls, and emergency rollbacks.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from openviking.core.evolution_cicd import (
    AutonomousLevel,
    EvolutionCICDPipeline,
)
from openviking.core.dreaming_gate import (
    DreamingDefectMiner,
)
from openviking.server.auth import resolve_identity
from openviking_cli.exceptions import PermissionDeniedError, UnauthenticatedError


async def _require_cicd_auth(request: Request) -> None:
    """Enforce authentication on Evolution CI/CD routes whenever server auth is active."""
    if getattr(request.app.state, "auth_plugin", None) is None:
        return
    try:
        await resolve_identity(
            request,
            x_api_key=request.headers.get("X-API-Key"),
            authorization=request.headers.get("Authorization"),
            x_openviking_account=request.headers.get("X-OpenViking-Account"),
            x_openviking_user=request.headers.get("X-OpenViking-User"),
        )
    except UnauthenticatedError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


from openviking.server.auth import require_role
from openviking.server.identity import Role

router = APIRouter(
    prefix="/api/v1/evolution",
    tags=["evolution-cicd"],
    dependencies=[Depends(_require_cicd_auth)],
)


class CreatePackageRequest(BaseModel):
    target_skill: str = Field(..., description="Name of the skill being modified")
    diff_patch: str = Field("", description="Unified diff content of the modification")
    skill_dir: Optional[str] = Field(None, description="Optional skill bundle directory path")
    package_files: Optional[Dict[str, str]] = Field(None, description="Optional bundle file overlays (SKILL.md, scripts/, references/)")
    diagnosis: str = Field("", description="Root-cause failure diagnosis for SkillHone tracking")
    regression_commands: Optional[List[str]] = Field(None, description="Optional isolated regression commands")
    enforce_regression: bool = Field(False, description="Force isolated bundle + regression check")


class AdvancePackageRequest(BaseModel):
    package_id: str = Field(..., description="ID of the evolution package to advance")


class TriggerDreamingRequest(BaseModel):
    traces: Optional[List[Dict[str, Any]]] = Field(None, description="Optional traces to scan")


class SetAutonomyLevelRequest(BaseModel):
    level: AutonomousLevel = Field(..., description="Desired autonomy level (L0 to L3)")


class RollbackRequest(BaseModel):
    package_id: Optional[str] = Field(None, description="Optional specific package ID to revert")


@router.post("/pipeline/package", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def create_evolution_package(req: CreatePackageRequest) -> Dict[str, Any]:
    """Create a new candidate evolution package entering the pipeline."""
    pipeline = EvolutionCICDPipeline.get_instance()
    pkg = pipeline.create_package(
        target_skill=req.target_skill,
        diff_patch=req.diff_patch,
        skill_dir=req.skill_dir,
        package_files=req.package_files,
        diagnosis=req.diagnosis,
        regression_commands=req.regression_commands,
        enforce_regression=req.enforce_regression,
    )
    return {
        "status": "success",
        "package": {
            "package_id": pkg.package_id,
            "target_skill": pkg.target_skill,
            "line_count": pkg.line_count,
            "patch_fingerprint": pkg.patch_fingerprint,
            "prior_rejected_count": len(pkg.rejected_history_refs),
            "review_manifest": pkg.review_manifest,
            "current_stage": pkg.current_stage.value,
            "canary_traffic_pct": pkg.canary_traffic_pct,
            "passed_safety_gate": pkg.passed_safety_gate,
            "rolled_back": pkg.rolled_back,
        }
    }


@router.post("/pipeline/advance", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def advance_evolution_package(req: AdvancePackageRequest) -> Dict[str, Any]:
    """Advance a package through its current pipeline stage towards crystallization."""
    pipeline = EvolutionCICDPipeline.get_instance()
    success, msg = pipeline.advance_package(req.package_id)
    pkg = pipeline.packages.get(req.package_id)
    if not pkg:
        raise HTTPException(status_code=404, detail="Package not found.")

    return {
        "success": success,
        "message": msg,
        "package_id": pkg.package_id,
        "current_stage": pkg.current_stage.value,
        "canary_traffic_pct": pkg.canary_traffic_pct,
        "passed_safety_gate": pkg.passed_safety_gate,
        "rolled_back": pkg.rolled_back,
        "decision": pkg.decision,
        "rationale": pkg.rationale,
        "eval_evidence": pkg.eval_evidence,
    }


@router.get("/decisions")
def list_evolution_decisions(
    skill_name: Optional[str] = None,
    decision: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Retrieve persisted SkillHone evolution decisions and rejection rationales."""
    pipeline = EvolutionCICDPipeline.get_instance()
    items = pipeline.list_decisions(skill_name=skill_name, decision=decision, limit=limit)
    return {"total": len(items), "items": items}


@router.get("/pipeline/packages")
def list_evolution_packages() -> Dict[str, Any]:
    """List all registered evolution packages and their stages."""
    pipeline = EvolutionCICDPipeline.get_instance()
    return {
        "total": len(pipeline.packages),
        "packages": [
            {
                "package_id": p.package_id,
                "target_skill": p.target_skill,
                "line_count": p.line_count,
                "current_stage": p.current_stage.value,
                "canary_traffic_pct": p.canary_traffic_pct,
                "passed_safety_gate": p.passed_safety_gate,
                "rolled_back": p.rolled_back,
                "created_at": p.created_at,
            }
            for p in sorted(pipeline.packages.values(), key=lambda x: x.created_at, reverse=True)
        ]
    }


@router.post("/dreaming/trigger", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def trigger_offline_dreaming(req: Optional[TriggerDreamingRequest] = None) -> Dict[str, Any]:
    """Trigger offline asynchronous Dreaming defect mining and tri-gate fusion."""
    miner = DreamingDefectMiner.get_instance()
    traces = req.traces if req else None
    result = miner.run_dreaming_cycle(sample_traces=traces)
    return {"status": "success", "result": result}


@router.get("/dreaming/status")
def get_dreaming_status() -> Dict[str, Any]:
    """Retrieve current status of offline Dreaming miner and mined defect clusters."""
    miner = DreamingDefectMiner.get_instance()
    return {
        "status": miner.status.status,
        "last_run_timestamp": miner.status.last_run_timestamp,
        "total_traces_scanned": miner.status.total_traces_scanned,
        "defects_mined": miner.status.defects_mined,
        "crystals_fused": miner.status.crystals_fused,
        "defects": [d.__dict__ for d in miner.defects.values()],
    }


@router.get("/governance")
def get_governance_state() -> Dict[str, Any]:
    """Retrieve autonomy level, second-order metrics, and kill-switch status."""
    pipeline = EvolutionCICDPipeline.get_instance()
    metrics = pipeline.metrics
    metrics.evaluate_drift()
    return {
        "autonomous_level": pipeline.autonomous_level.value,
        "emergency_kill_switch_tripped": pipeline.emergency_kill_switch_tripped,
        "auto_downgrade_count": pipeline.auto_downgrade_count,
        "second_order_metrics": {
            "output_length_ratio": metrics.output_length_ratio,
            "refusal_rate": metrics.refusal_rate,
            "retry_rate": metrics.retry_rate,
            "drift_detected": metrics.drift_detected,
        }
    }


@router.post("/governance/level", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def set_autonomy_level(req: SetAutonomyLevelRequest) -> Dict[str, Any]:
    """Set the system autonomy level (Human Inviolable Decision Right)."""
    pipeline = EvolutionCICDPipeline.get_instance()
    pipeline.set_autonomous_level(req.level)
    return {
        "status": "success",
        "new_level": pipeline.autonomous_level.value,
    }


@router.post("/governance/rollback", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def emergency_rollback(req: Optional[RollbackRequest] = None) -> Dict[str, Any]:
    """Execute immediate emergency kill-switch, roll back canary, and drop to Level 0."""
    pipeline = EvolutionCICDPipeline.get_instance()
    target_id = req.package_id if req else None
    result = pipeline.trigger_emergency_rollback(package_id=target_id)
    return result
