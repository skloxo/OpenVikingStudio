# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Hybrid Dense-Sparse Retriever & Telemetry Collector.

Key Principles:
1. Two-Way Parallel Stream: Dense Vector (semantic generalization) + SQLite FTS5 BM25 (exact symbols).
2. Reciprocal Rank Fusion: Non-parametric RRF k=60 combining candidates before reranking.
3. Provenance & Observability: Tracks Dense vs Sparse contribution and exact symbol boost.
4. Fail-Fast & Fallback: Graceful degradation if either stream has 0 candidates.
"""

import asyncio
import time
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field

from openviking.storage.bm25_fts_index import BM25FTSIndex, BM25Match
from openviking.storage.sqlite_base import SQLiteManager, resolve_openviking_data_dir
from openviking.retrieve.rrf_fusion import FusedCandidate, rrf_fuse


class HybridTelemetrySnapshot(BaseModel):
    """Aggregate metrics of hybrid retrieval performance."""
    total_hybrid_queries: int
    dense_candidates_total: int
    sparse_candidates_total: int
    hybrid_fused_total: int
    hybrid_overlap_rate: float
    exact_symbol_boost_count: int
    avg_latency_ms: float
    is_bm25_ready: bool
    rank_distribution: Dict[str, int] = Field(default_factory=dict)


class HybridRetrievalTelemetry:
    """Thread-safe SQLite-backed telemetry collector for hybrid search metrics."""

    _instance: Optional["HybridRetrievalTelemetry"] = None
    _lock = threading.Lock()

    def __init__(self, db_path: Optional[Union[str, Path]] = None):
        self._lock = threading.Lock()
        self._db_path = (
            Path(db_path).expanduser()
            if db_path is not None
            else resolve_openviking_data_dir("telemetry/hybrid_telemetry.db")
        )
        self.total_queries: int = 0
        self.dense_candidates: int = 0
        self.sparse_candidates: int = 0
        self.hybrid_fused: int = 0
        self.overlapping_candidates: int = 0
        self.exact_symbol_boosts: int = 0
        self.total_latency_ms: float = 0.0
        self.dense_only_count: int = 0
        self.sparse_only_count: int = 0
        self.hybrid_both_count: int = 0
        self._init_db()
        self._load_from_db()

    @classmethod
    def get_instance(cls, db_path: Optional[Union[str, Path]] = None) -> "HybridRetrievalTelemetry":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(db_path=db_path)
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        with cls._lock:
            cls._instance = None

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with SQLiteManager.open(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hybrid_telemetry_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    total_queries INTEGER NOT NULL DEFAULT 0,
                    dense_candidates INTEGER NOT NULL DEFAULT 0,
                    sparse_candidates INTEGER NOT NULL DEFAULT 0,
                    hybrid_fused INTEGER NOT NULL DEFAULT 0,
                    overlapping_candidates INTEGER NOT NULL DEFAULT 0,
                    exact_symbol_boosts INTEGER NOT NULL DEFAULT 0,
                    total_latency_ms REAL NOT NULL DEFAULT 0.0,
                    dense_only_count INTEGER NOT NULL DEFAULT 0,
                    sparse_only_count INTEGER NOT NULL DEFAULT 0,
                    hybrid_both_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )

    def _load_from_db(self) -> None:
        with SQLiteManager.open(self._db_path) as conn:
            row = conn.execute("SELECT * FROM hybrid_telemetry_state WHERE id = 1").fetchone()
            if row:
                self.total_queries = int(row["total_queries"])
                self.dense_candidates = int(row["dense_candidates"])
                self.sparse_candidates = int(row["sparse_candidates"])
                self.hybrid_fused = int(row["hybrid_fused"])
                self.overlapping_candidates = int(row["overlapping_candidates"])
                self.exact_symbol_boosts = int(row["exact_symbol_boosts"])
                self.total_latency_ms = float(row["total_latency_ms"])
                self.dense_only_count = int(row["dense_only_count"])
                self.sparse_only_count = int(row["sparse_only_count"])
                self.hybrid_both_count = int(row["hybrid_both_count"])

    def _save_to_db(self) -> None:
        with SQLiteManager.open(self._db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO hybrid_telemetry_state (
                    id, total_queries, dense_candidates, sparse_candidates, hybrid_fused,
                    overlapping_candidates, exact_symbol_boosts, total_latency_ms,
                    dense_only_count, sparse_only_count, hybrid_both_count
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.total_queries,
                    self.dense_candidates,
                    self.sparse_candidates,
                    self.hybrid_fused,
                    self.overlapping_candidates,
                    self.exact_symbol_boosts,
                    self.total_latency_ms,
                    self.dense_only_count,
                    self.sparse_only_count,
                    self.hybrid_both_count,
                ),
            )

    def record(
        self,
        dense_count: int,
        sparse_count: int,
        fused_count: int,
        overlap_count: int,
        symbol_boost: bool,
        latency_ms: float,
        dense_only: int = 0,
        sparse_only: int = 0,
    ):
        with self._lock:
            self.total_queries += 1
            self.dense_candidates += dense_count
            self.sparse_candidates += sparse_count
            self.hybrid_fused += fused_count
            self.overlapping_candidates += overlap_count
            self.hybrid_both_count += overlap_count
            self.dense_only_count += dense_only
            self.sparse_only_count += sparse_only
            if symbol_boost:
                self.exact_symbol_boosts += 1
            self.total_latency_ms += latency_ms
            self._save_to_db()

    def get_snapshot(self, is_bm25_ready: bool = True) -> HybridTelemetrySnapshot:
        with self._lock:
            q = max(1, self.total_queries)
            total_fused = max(1, self.hybrid_fused)
            overlap_rate = (self.overlapping_candidates / total_fused) if self.total_queries > 0 else 0.0
            distribution = {
                "hybrid_overlap": self.hybrid_both_count,
                "dense_only": self.dense_only_count,
                "sparse_only": self.sparse_only_count,
            }
            return HybridTelemetrySnapshot(
                total_hybrid_queries=self.total_queries,
                dense_candidates_total=self.dense_candidates,
                sparse_candidates_total=self.sparse_candidates,
                hybrid_fused_total=self.hybrid_fused,
                hybrid_overlap_rate=round(overlap_rate, 4),
                exact_symbol_boost_count=self.exact_symbol_boosts,
                avg_latency_ms=round(self.total_latency_ms / q, 2),
                is_bm25_ready=is_bm25_ready,
                rank_distribution=distribution,
            )


class HybridRetriever:
    """Orchestrator combining Vector Store and SQLite FTS5 BM25 with RRF."""

    def __init__(self, bm25_index: Optional[BM25FTSIndex] = None):
        self.bm25_index = bm25_index or BM25FTSIndex.get_instance()
        self.telemetry = HybridRetrievalTelemetry.get_instance()

    async def retrieve_hybrid(
        self,
        query: str,
        dense_candidates: List[Dict[str, Any]],
        limit: int = 10,
        context_type: Optional[str] = None,
        target_directories: Optional[List[str]] = None,
        k: int = 60,
        exclude_superseded: bool = False,
        preserve_entailment: bool = True,
        max_entailment_hops: int = 2,
        max_entailment_extra: int = 5,
    ) -> List[FusedCandidate]:
        """
        Blend pre-fetched dense vector candidates with fast FTS5 BM25 matches via RRF.
        """
        t0 = time.monotonic()

        # Run BM25 search in thread pool to prevent blocking asyncio loop
        sparse_matches: List[BM25Match] = await asyncio.to_thread(
            self.bm25_index.search,
            query=query,
            limit=limit * 2,
            context_type=context_type,
            target_directories=target_directories,
        )

        sparse_candidates = [
            {
                "uri": m.uri,
                "title": m.title,
                "level": m.level,
                "context_type": m.context_type,
                "bm25_score": m.bm25_score,
                "snippet": m.snippet,
            }
            for m in sparse_matches
        ]

        # Reciprocal Rank Fusion
        fused = rrf_fuse(
            dense_results=dense_candidates,
            sparse_results=sparse_candidates,
            k=k,
            top_k=limit * 2,
        )

        # Apply asymmetric lifecycle decay & demotion (superseded 0.20x, disputed 0.50x)
        from openviking.retrieve.asymmetric_decay import AsymmetricDecayEngine
        from openviking.service.memory_lifecycle_fsm import get_lifecycle_records_batch
        decay_engine = AsymmetricDecayEngine()

        # Batch query physical FSM store off the event loop to eliminate data schism
        uris_to_check = [item.uri for item in fused]
        fsm_records = await asyncio.to_thread(get_lifecycle_records_batch, uris_to_check)

        for item in fused:
            # Prefer physical FSM persistent status over stale vector metadata
            fsm_rec = fsm_records.get(item.uri)
            if fsm_rec:
                status = fsm_rec.status.value
                if fsm_rec.superseded_by:
                    item.extra_metadata["superseded_by"] = fsm_rec.superseded_by
                item.extra_metadata["valid_from"] = fsm_rec.valid_from
                item.extra_metadata["valid_to"] = fsm_rec.valid_to
                item.extra_metadata["temporally_valid"] = fsm_rec.is_valid_at()
            else:
                meta = item.extra_metadata
                nested_meta = meta.get("extra_metadata") if isinstance(meta.get("extra_metadata"), dict) else {}
                status = str(meta.get("status") or nested_meta.get("status") or "active")

            meta = item.extra_metadata
            nested_meta = meta.get("extra_metadata") if isinstance(meta.get("extra_metadata"), dict) else {}
            updated_ts = meta.get("updated_ts") or nested_meta.get("updated_ts")
            active_count = int(meta.get("active_count") or nested_meta.get("active_count") or 0)
            memory_type = meta.get("memory_type") or nested_meta.get("memory_type")
            assessment = decay_engine.evaluate_candidate(
                uri=item.uri,
                raw_score=item.dense_score or item.normalized_score,
                updated_ts=updated_ts,
                status=status,
                active_count=active_count,
                memory_type=memory_type,
            )
            item.extra_metadata["status"] = status
            item.extra_metadata["decay_factor"] = assessment.decay_factor
            item.extra_metadata["adjusted_score"] = assessment.adjusted_score
            item.extra_metadata["is_immune"] = assessment.is_immune
            item.extra_metadata["hit_boost"] = assessment.hit_boost
            item.extra_metadata["active_count"] = assessment.active_count
            item.extra_metadata["lambda_val"] = assessment.lambda_val
            item.normalized_score = assessment.adjusted_score
            item.rrf_score = round(item.rrf_score * assessment.decay_factor, 6)

        if exclude_superseded:
            fused = [
                item
                for item in fused
                if item.extra_metadata.get("status") != "superseded"
                and item.extra_metadata.get("temporally_valid", True)
            ]

        # Re-sort after decay demotion
        fused.sort(key=lambda x: x.rrf_score, reverse=True)
        fused = fused[:limit]
        for idx, item in enumerate(fused, start=1):
            item.fused_rank = idx

        if preserve_entailment and fused:
            from openviking.retrieve.entailment_expander import expand_entailed_constraints

            entailed = await asyncio.to_thread(
                expand_entailed_constraints,
                [item.uri for item in fused],
                max_hops=max_entailment_hops,
                max_extra=max_entailment_extra,
            )
            for ec in entailed:
                fused.append(
                    FusedCandidate(
                        uri=ec.uri,
                        title="",
                        snippet=ec.reason,
                        origin="entailment_constraint",
                        rrf_score=0.0,
                        normalized_score=0.0,
                        fused_rank=len(fused) + 1,
                        extra_metadata={
                            "entailed_from": ec.entailed_from,
                            "constraint_link_type": ec.link_type,
                            "constraint_reason": ec.reason,
                            "constraint_hop": ec.hop,
                        },
                    )
                )

        latency_ms = (time.monotonic() - t0) * 1000.0

        # Telemetry accounting
        overlap_count = sum(1 for f in fused if f.origin == "hybrid")
        dense_only = sum(1 for f in fused if f.origin == "dense_only")
        sparse_only = sum(1 for f in fused if f.origin == "sparse_only")
        symbol_boost = any(f.origin == "sparse_only" and f.fused_rank <= 3 for f in fused)

        await asyncio.to_thread(
            self.telemetry.record,
            dense_count=len(dense_candidates),
            sparse_count=len(sparse_candidates),
            fused_count=len(fused),
            overlap_count=overlap_count,
            symbol_boost=symbol_boost,
            latency_ms=latency_ms,
            dense_only=dense_only,
            sparse_only=sparse_only,
        )

        return fused

    # Backwards-compatible alias
    retrieve = retrieve_hybrid
