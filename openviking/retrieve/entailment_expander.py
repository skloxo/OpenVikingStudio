"""Constraint-preserving graph expansion for retrieval (#626).

Ensures that when retrieval hits a node (e.g. a procedure or rule), active
pre-condition / dependency edges (`requires`, `depends_on`, `constrains`)
are carried along even if their target nodes were cut off by Top-K limits.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set, Tuple

from openviking.service.memory_lifecycle_fsm import MemoryLifecycleStore, MemoryStatus
from openviking.storage.relations_store import RelationStore
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

CONSTRAINT_LINK_TYPES: Tuple[str, ...] = ("requires", "depends_on", "constrains")


@dataclass(frozen=True)
class EntailedConstraint:
    """A prerequisite/constraint node brought in via active constraint edges."""

    uri: str
    entailed_from: str
    link_type: str
    reason: str
    hop: int
    valid_from: Optional[float] = None
    valid_to: Optional[float] = None


def expand_entailed_constraints(
    seed_uris: Iterable[str],
    *,
    relation_store: Optional[RelationStore] = None,
    lifecycle_store: Optional[MemoryLifecycleStore] = None,
    allowed_link_types: Tuple[str, ...] = CONSTRAINT_LINK_TYPES,
    max_hops: int = 2,
    max_extra: int = 5,
    as_of: Optional[float] = None,
) -> List[EntailedConstraint]:
    """Bounded BFS along active constraint edges starting from retrieved seed URIs."""
    seeds = [u.strip() for u in seed_uris if u and u.strip()]
    if not seeds or max_hops <= 0 or max_extra <= 0:
        return []

    allowed_set: Set[str] = {t.strip().lower() for t in allowed_link_types if t and t.strip()}
    if not allowed_set:
        return []

    try:
        rel_store = relation_store or RelationStore.get_instance()
        lc_store = lifecycle_store or MemoryLifecycleStore.get_instance()
    except Exception as exc:
        logger.warning("[EntailmentExpander] Store init fail-open degraded: %s", exc)
        return []

    visited: Set[str] = set(seeds)
    queue: deque[Tuple[str, int]] = deque((u, 0) for u in seeds)
    collected: List[EntailedConstraint] = []

    while queue and len(collected) < max_extra:
        curr_uri, depth = queue.popleft()
        if depth >= max_hops:
            continue

        try:
            outbound = rel_store.get_outbound(curr_uri, as_of=as_of, include_invalid=False)
        except Exception as exc:
            logger.warning("[EntailmentExpander] get_outbound fail-open for %s: %s", curr_uri, exc)
            continue

        for edge in outbound:
            if len(collected) >= max_extra:
                break
            ltype = str(edge.get("link_type") or "").strip().lower()
            if ltype not in allowed_set:
                continue
            target_uri = str(edge.get("uri") or "").strip()
            if not target_uri or target_uri in visited:
                continue

            visited.add(target_uri)

            # Skip superseded or temporally invalid target nodes
            try:
                lc_rec = lc_store.get_record(target_uri)
                if lc_rec is not None:
                    if lc_rec.status == MemoryStatus.SUPERSEDED or not lc_rec.is_valid_at(as_of):
                        continue
            except Exception:
                pass

            collected.append(
                EntailedConstraint(
                    uri=target_uri,
                    entailed_from=curr_uri,
                    link_type=ltype,
                    reason=str(edge.get("reason") or ""),
                    hop=depth + 1,
                    valid_from=edge.get("valid_from"),
                    valid_to=edge.get("valid_to"),
                )
            )
            if depth + 1 < max_hops:
                queue.append((target_uri, depth + 1))

    return collected
