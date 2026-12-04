"""
REST API router for Tencent Capability Pages and Negative Boundary Router.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from openviking.core.capability_page import (
    CapabilityPage,
    DiscriminativeBody,
    capability_store,
)
from openviking.core.negative_boundary_router import (
    NeighborContrastEngine,
    NeighborContrastResult,
    RouteDecision,
    boundary_router,
)

from openviking.server.auth import require_role
from openviking.server.identity import Role

router = APIRouter(
    prefix="/api/v1/capability-pages",
    tags=["CapabilityPages"],
    dependencies=[require_role(Role.ROOT, Role.ADMIN, Role.USER)],
)


class CreateCapabilityPageRequest(BaseModel):
    skill_id: str
    skill_name: str
    cluster_id: str = "ops"
    positive_triggers: List[str] = Field(default_factory=list)
    negative_boundaries: List[str] = Field(default_factory=list)
    summary: str
    prerequisites: List[str] = Field(default_factory=list)
    inputs: Dict[str, str] = Field(default_factory=dict)
    outputs: Dict[str, str] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ContrastNeighborsRequest(BaseModel):
    target_skill_id: str


class RouteRequest(BaseModel):
    query: str
    cluster_id: Optional[str] = None
    top_k: int = 5
    penalty_factor: float = 0.8


def _seed_initial_pages_if_empty() -> None:
    """Seeds capability pages from discovered local skills if store is empty."""
    if capability_store.count() > 0:
        return

    from openviking.service.harness_catalog import _get_active_skills_catalog

    for name, desc, path in _get_active_skills_catalog():
        skill_id = name.lower().replace("-", "_").replace(" ", "_")
        capability_store.upsert_page(
            CapabilityPage(
                skill_id=skill_id,
                skill_name=name,
                cluster_id="skills",
                positive_triggers=[name, desc[:80]] if desc else [name],
                negative_boundaries=[],
                discriminative_body=DiscriminativeBody(
                    summary=desc or f"Discovered skill {name}",
                    prerequisites=[],
                    inputs={"query": "string"},
                    outputs={"result": "string"},
                ),
                metadata={"source_path": path} if path else {},
            )
        )


_seed_initial_pages_if_empty()


@router.get("", response_model=List[CapabilityPage])
def list_capability_pages(cluster_id: Optional[str] = None) -> List[CapabilityPage]:
    """List all capability pages with optional cluster filter."""
    return capability_store.list_pages(cluster_id=cluster_id)


@router.get("/{skill_id}", response_model=CapabilityPage)
def get_capability_page(skill_id: str) -> CapabilityPage:
    """Get single capability page by skill_id."""
    page = capability_store.get_page(skill_id)
    if not page:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return page


@router.post("", response_model=CapabilityPage, dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def create_or_update_capability_page(req: CreateCapabilityPageRequest) -> CapabilityPage:
    """Create or update a three-segment capability page."""
    page = CapabilityPage(
        skill_id=req.skill_id,
        skill_name=req.skill_name,
        cluster_id=req.cluster_id,
        positive_triggers=req.positive_triggers,
        negative_boundaries=req.negative_boundaries,
        discriminative_body=DiscriminativeBody(
            summary=req.summary,
            prerequisites=req.prerequisites,
            inputs=req.inputs,
            outputs=req.outputs,
        ),
        metadata=req.metadata,
    )
    return capability_store.upsert_page(page)


@router.delete("/{skill_id}", dependencies=[require_role(Role.ROOT, Role.ADMIN)])
def delete_capability_page(skill_id: str) -> Dict[str, Any]:
    """Delete a capability page."""
    success = capability_store.delete_page(skill_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return {"success": True, "deleted_skill_id": skill_id}


@router.post("/contrast-neighbors", response_model=NeighborContrastResult)
def contrast_neighbors(req: ContrastNeighborsRequest) -> NeighborContrastResult:
    """Analyze cluster siblings to derive T- negative boundaries."""
    return NeighborContrastEngine.contrast_neighbors(req.target_skill_id, capability_store)


@router.post("/route", response_model=RouteDecision)
def route_query(req: RouteRequest) -> RouteDecision:
    """Execute two-stage negative boundary routing."""
    return boundary_router.route(
        query=req.query,
        cluster_id=req.cluster_id,
        top_k=req.top_k,
        penalty_factor=req.penalty_factor,
    )


@router.get("/metrics/summary")
def get_router_metrics() -> Dict[str, Any]:
    """Get boundary router operational metrics."""
    return boundary_router.get_metrics()
