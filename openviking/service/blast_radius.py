"""Read-only blast radius analyzer for batch graph & memory mutations (#627).

Implements the `plan -> blast radius -> apply` safety pattern: before deleting,
archiving, moving, or unlinking URIs, compute affected inbound/outbound edges,
constraint breaks (`requires`/`depends_on`/`constrains`), and risk level.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Literal, Optional, Set

from openviking.retrieve.entailment_expander import CONSTRAINT_LINK_TYPES
from openviking.service.memory_lifecycle_fsm import MemoryLifecycleStore, MemoryStatus
from openviking.storage.relations_store import RelationStore

BlastOperation = Literal["delete", "archive", "mv", "unlink", "supersede"]
RiskLevel = Literal["low", "medium", "high", "critical"]


@dataclass
class BlastRadiusReport:
    """Structured read-only impact report before applying a graph mutation."""

    operation: str
    target_uris: List[str]
    affected_uris_count: int
    active_memories_affected: int
    broken_inbound_links: List[Dict[str, Any]] = field(default_factory=list)
    outbound_links_affected: List[Dict[str, Any]] = field(default_factory=list)
    constraint_breaks_count: int = 0
    risk_level: RiskLevel = "low"
    requires_confirmation: bool = False
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_blast_radius(
    target_uris: Iterable[str],
    *,
    operation: str = "archive",
    max_affected: int = 10,
    relation_store: Optional[RelationStore] = None,
    lifecycle_store: Optional[MemoryLifecycleStore] = None,
) -> BlastRadiusReport:
    """Compute read-only blast radius for a batch of target URIs."""
    targets = list(dict.fromkeys(u.strip() for u in target_uris if u and u.strip()))
    if not targets:
        return BlastRadiusReport(
            operation=operation,
            target_uris=[],
            affected_uris_count=0,
            active_memories_affected=0,
            risk_level="low",
            requires_confirmation=False,
        )

    rel_store = relation_store or RelationStore.get_instance()
    lc_store = lifecycle_store or MemoryLifecycleStore.get_instance()
    constraint_types = set(CONSTRAINT_LINK_TYPES)

    affected_uris: Set[str] = set(targets)
    broken_inbound: List[Dict[str, Any]] = []
    outbound_affected: List[Dict[str, Any]] = []
    constraint_breaks = 0
    active_memories = 0

    lc_records = lc_store.get_records_batch(targets)
    for uri in targets:
        rec = lc_records.get(uri)
        if rec is not None and rec.status == MemoryStatus.ACTIVE and rec.is_valid_at():
            active_memories += 1
            if rec.superseded_by:
                affected_uris.add(rec.superseded_by)

        for edge in rel_store.get_inbound(uri, include_invalid=False):
            src = str(edge.get("uri") or "")
            ltype = str(edge.get("link_type") or "related_to").lower()
            is_constraint = ltype in constraint_types
            if is_constraint:
                constraint_breaks += 1
            if src:
                affected_uris.add(src)
            broken_inbound.append(
                {
                    "from_uri": src,
                    "to_uri": uri,
                    "link_type": ltype,
                    "reason": edge.get("reason", ""),
                    "is_constraint": is_constraint,
                }
            )

        for edge in rel_store.get_outbound(uri, include_invalid=False):
            dst = str(edge.get("uri") or "")
            if dst:
                affected_uris.add(dst)
            outbound_affected.append(
                {
                    "from_uri": uri,
                    "to_uri": dst,
                    "link_type": str(edge.get("link_type") or "related_to").lower(),
                    "reason": edge.get("reason", ""),
                }
            )

    total_affected = len(affected_uris)
    reasons: List[str] = []
    if constraint_breaks > 0:
        reasons.append(f"检测到 {constraint_breaks} 条强约束入边（requires/depends_on/constrains）将断链")
    if total_affected > max_affected:
        reasons.append(f"波及节点数 ({total_affected}) 超过安全阈值 ({max_affected})")
    if len(broken_inbound) > 0 and constraint_breaks == 0:
        reasons.append(f"存在 {len(broken_inbound)} 条现行入边依赖")

    if constraint_breaks >= 2 or (constraint_breaks >= 1 and total_affected > max_affected):
        risk_level: RiskLevel = "critical"
    elif constraint_breaks >= 1 or total_affected > max_affected:
        risk_level = "high"
    elif len(broken_inbound) > 0 or active_memories > 0:
        risk_level = "medium"
    else:
        risk_level = "low"

    requires_confirmation = risk_level in ("high", "critical")

    return BlastRadiusReport(
        operation=operation,
        target_uris=targets,
        affected_uris_count=total_affected,
        active_memories_affected=active_memories,
        broken_inbound_links=broken_inbound,
        outbound_links_affected=outbound_affected,
        constraint_breaks_count=constraint_breaks,
        risk_level=risk_level,
        requires_confirmation=requires_confirmation,
        reasons=reasons,
    )
