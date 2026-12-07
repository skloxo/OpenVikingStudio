# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Read/Write Decoupling Knowledge Engineering Desk (WeKnora & Karpathy Architecture).
Separates heavy graph compilation (Editorial Desk) from ultra-low latency reads (Serving Desk).
(Card-Knowledge-HG-RAG-HierarchicalCompass / v1.5.19 / OPT-02)

Architectural Boundary & SSOT Delegation:
- In-Memory Serving Layer: Serves as an immutable read-only memory snapshot with atomic
  pointer swaps for zero-contention reads during graph recompilation.
- Persistence & Concurrency SSOT: Persistent storage, ACID transactions, and multi-process
  concurrency remain strictly delegated to SQLite in WAL mode (Single Source of Truth via
  VikingFS). This desk does NOT replace database-level concurrency, strictly following
  Occam's Razor to avoid overengineering.
"""

import threading
import time
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from openviking.retrieve.compass_topology import (
    CompassNode,
    HierarchicalCompassNavigator,
    NavigationResult,
    CompassDirection,
)


class KnowledgeDeskStats(BaseModel):
    """Statistics for the read-write decoupled knowledge desk."""
    active_version: int = 1
    total_nodes: int = 0
    total_roots: int = 0
    max_depth: int = 0
    last_swap_ts: float = 0.0
    serving_desk_ready: bool = True


class KnowledgeDeskManager:
    """
    Read/Write Decoupled Knowledge Desk Manager.
    - Editorial Desk: Draft/Staging environment for tree assembly & batch updates.
    - Serving Desk: Immutable read-only snapshot for lock-free, zero-contention reads.
    - SSOT Delegation: Durability & persistence are strictly anchored in SQLite WAL mode.
    """

    _instance: Optional["KnowledgeDeskManager"] = None
    _lock = threading.RLock()

    def __init__(self):
        self._version = 1
        self._last_swap_ts = time.time()
        # Active Serving Desk Navigator
        self._serving_navigator = HierarchicalCompassNavigator()
        # Staging Editorial Desk Navigator
        self._editorial_navigator = HierarchicalCompassNavigator()
        self.reload_from_stores()

    @classmethod
    def get_instance(cls) -> "KnowledgeDeskManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (for test isolation)."""
        with cls._lock:
            cls._instance = None

    def rebuild_from_nodes(self, nodes: List[CompassNode]) -> KnowledgeDeskStats:
        """Rebuild editorial desk from `nodes` and atomically swap to serving desk."""
        with self._lock:
            nav = HierarchicalCompassNavigator()
            for node in nodes:
                nav.add_node(node)
            self._editorial_navigator = nav
            return self.swap_editorial_to_serving()

    def reload_from_stores(self, limit: int = 500) -> KnowledgeDeskStats:
        """Load hierarchical Compass topology dynamically from BM25FTSIndex and RelationStore."""
        nodes: List[CompassNode] = []
        uris: List[str] = []
        relation_reasons: Dict[str, str] = {}

        try:
            from openviking.storage.bm25_fts_index import BM25FTSIndex

            uris.extend(BM25FTSIndex.get_instance().list_all_uris()[:limit])
        except Exception as exc:
            import logging

            logging.getLogger(__name__).debug("Failed to load BM25 URIs for desk reload: %s", exc)

        try:
            from openviking.storage.relations_store import RelationStore

            with RelationStore.get_instance()._connection() as conn:
                rows = conn.execute(
                    "SELECT from_uri, to_uri, reason FROM relations ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                for row in rows:
                    f_uri = str(row["from_uri"])
                    t_uri = str(row["to_uri"])
                    reason = str(row["reason"] or "")
                    uris.extend([f_uri, t_uri])
                    if reason and t_uri not in relation_reasons:
                        relation_reasons[t_uri] = reason
        except Exception as exc:
            import logging

            logging.getLogger(__name__).debug("Failed to load BM25 URIs for desk reload: %s", exc)

        unique_uris = list(dict.fromkeys(u for u in uris if u))
        if not unique_uris:
            return self.rebuild_from_nodes([])

        # Group URIs into root -> category (e.g. resources/memories/skills) -> leaf nodes
        categories: Dict[str, List[str]] = {}
        for uri in unique_uris:
            stripped = uri.replace("viking://", "", 1).strip("/")
            parts = stripped.split("/") if stripped else ["default"]
            cat = parts[0] or "default"
            categories.setdefault(cat, []).append(uri)

        cat_ids = [f"cat_{cat}" for cat in categories]
        nodes.append(
            CompassNode(
                node_id="root",
                title="OpenViking Knowledge Topology",
                content_snippet=f"Indexed {len(unique_uris)} URIs across {len(categories)} categories.",
                depth=0,
                breadcrumbs=["OpenViking Knowledge Topology"],
                parent_id=None,
                children_ids=cat_ids,
            )
        )

        for idx, (cat, cat_uris) in enumerate(categories.items()):
            cat_id = f"cat_{cat}"
            child_ids = [f"uri_{i}_{cat}" for i in range(len(cat_uris))]
            nodes.append(
                CompassNode(
                    node_id=cat_id,
                    title=cat,
                    content_snippet=f"{len(cat_uris)} stored entries in {cat}",
                    depth=1,
                    breadcrumbs=["OpenViking Knowledge Topology", cat],
                    parent_id="root",
                    children_ids=child_ids,
                    sibling_prev_id=cat_ids[idx - 1] if idx > 0 else None,
                    sibling_next_id=cat_ids[idx + 1] if idx + 1 < len(cat_ids) else None,
                )
            )
            for c_idx, uri in enumerate(cat_uris):
                leaf_id = child_ids[c_idx]
                leaf_title = uri.rstrip("/").split("/")[-1] or uri
                nodes.append(
                    CompassNode(
                        node_id=leaf_id,
                        title=leaf_title,
                        content_snippet=relation_reasons.get(uri, uri),
                        depth=2,
                        breadcrumbs=["OpenViking Knowledge Topology", cat, leaf_title],
                        parent_id=cat_id,
                        children_ids=[],
                        sibling_prev_id=child_ids[c_idx - 1] if c_idx > 0 else None,
                        sibling_next_id=child_ids[c_idx + 1] if c_idx + 1 < len(child_ids) else None,
                    )
                )

        return self.rebuild_from_nodes(nodes)

    def get_serving_navigator(self) -> HierarchicalCompassNavigator:
        """Get the active read-only serving desk navigator."""
        return self._serving_navigator

    def swap_editorial_to_serving(self) -> KnowledgeDeskStats:
        """
        Atomic swap: Publish editorial staging graph to the serving desk.
        Zero downtime, lock-free swap.
        """
        with self._lock:
            # Atomic pointer swap
            self._serving_navigator = self._editorial_navigator
            self._version += 1
            self._last_swap_ts = time.time()
            # Clone new editorial desk for subsequent edits
            self._editorial_navigator = HierarchicalCompassNavigator(
                dict(self._serving_navigator._nodes)
            )
            return self.get_stats()

    def get_stats(self) -> KnowledgeDeskStats:
        """Get current knowledge desk operational statistics."""
        nav = self._serving_navigator
        nodes = nav._nodes.values()
        roots = sum(1 for n in nodes if n.parent_id is None)
        max_d = max((n.depth for n in nodes), default=0)

        return KnowledgeDeskStats(
            active_version=self._version,
            total_nodes=nav.total_nodes,
            total_roots=roots,
            max_depth=max_d,
            last_swap_ts=self._last_swap_ts,
            serving_desk_ready=True,
        )
