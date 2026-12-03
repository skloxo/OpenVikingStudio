# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
zg (zvec-grep) Code Semantic Search REST Router.
Exposes POST /api/v1/search/zg, GET /api/v1/search/zg/stats, and POST /api/v1/search/zg/reindex.
(Card-Retrieval-LocalFirst-zgSemanticSearch / v1.5.30)
"""

import asyncio
import json
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple, Union
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from openviking.search.tiered_fetch import TieredFetchSummary, TierLevel
from openviking.search.zg_engine import ZGSearchEngine, ZGStats
from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext
from openviking.storage.sqlite_base import SQLiteStoreBase
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/search/zg", tags=["zg-search"])


class ZGTelemetryStore(SQLiteStoreBase):
    """SQLite WAL-backed telemetry store for zg semantic search."""

    def __init__(self, db_path: Optional[Union[str, Path]] = None) -> None:
        super().__init__(db_path=db_path, default_rel_path="search/zg_telemetry.db")

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS zg_telemetry (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    total_queries INTEGER NOT NULL DEFAULT 0,
                    total_tokens_saved INTEGER NOT NULL DEFAULT 0,
                    depth_dist_json TEXT NOT NULL DEFAULT '{"0": 0, "1": 0, "2": 0}'
                )
                """
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO zg_telemetry (id, total_queries, total_tokens_saved, depth_dist_json)
                VALUES (1, 0, 0, '{"0": 0, "1": 0, "2": 0}')
                """
            )

    def record_query(self, tokens_saved: int, depth: int) -> None:
        effective_depth = min(2, max(0, depth))
        with self._connection() as conn:
            row = conn.execute(
                "SELECT total_queries, total_tokens_saved, depth_dist_json FROM zg_telemetry WHERE id = 1"
            ).fetchone()
            tot_q = int(row["total_queries"]) + 1 if row else 1
            tot_saved = int(row["total_tokens_saved"]) + int(tokens_saved) if row else int(tokens_saved)
            raw_dist = json.loads(row["depth_dist_json"]) if row else {"0": 0, "1": 0, "2": 0}
            key = str(effective_depth)
            raw_dist[key] = int(raw_dist.get(key, 0)) + 1
            conn.execute(
                """
                UPDATE zg_telemetry
                SET total_queries = ?, total_tokens_saved = ?, depth_dist_json = ?
                WHERE id = 1
                """,
                (tot_q, tot_saved, json.dumps(raw_dist)),
            )

    def get_snapshot(self) -> Tuple[int, int, Dict[int, int]]:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT total_queries, total_tokens_saved, depth_dist_json FROM zg_telemetry WHERE id = 1"
            ).fetchone()
        if not row:
            return 0, 0, {0: 0, 1: 0, 2: 0}
        raw_dist = json.loads(row["depth_dist_json"] or "{}")
        dist = {int(k): int(v) for k, v in raw_dist.items()}
        for d in (0, 1, 2):
            dist.setdefault(d, 0)
        return int(row["total_queries"]), int(row["total_tokens_saved"]), dist


class ZGSearchRequest(BaseModel):
    """Payload for zg code semantic search."""
    query: str = Field(..., min_length=1, description="Code symbol or semantic query")
    depth: int = Field(1, ge=0, le=3, description="TieredLazyFetch depth: 0=Meta, 1=Fingerprint (default), 2=Full block")
    limit: int = Field(10, ge=1, le=50, description="Max symbols to return")
    path_filter: Optional[str] = Field(None, description="Optional path substring filter")


class ZGStatsResponse(BaseModel):
    """Aggregate statistics for the zg engine and token shield."""
    total_symbols: int
    total_files: int
    total_lines: int
    avg_lines_per_symbol: float
    is_ready: bool
    last_indexed_ts: float
    total_queries: int
    total_tokens_saved: int
    depth_distribution: Dict[int, int]
    avg_savings_ratio: float


@router.post("", response_model=Dict[str, Any])
async def search_zg(
    req: ZGSearchRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Execute local-first AST code semantic search with TieredLazyFetch depth formatting."""
    engine = ZGSearchEngine.get_instance()
    summary: TieredFetchSummary = await asyncio.to_thread(
        engine.search,
        query=req.query,
        depth=req.depth,
        limit=req.limit,
        path_filter=req.path_filter,
    )

    # Persist telemetry to SQLite WAL
    ZGTelemetryStore.get_instance().record_query(
        tokens_saved=summary.total_tokens_saved,
        depth=req.depth,
    )

    return {
        "status": "ok",
        "result": summary.model_dump(),
        "error": None,
    }


@router.get("/stats", response_model=Dict[str, Any])
async def get_zg_stats(
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Return zg code index statistics and cumulative token shield telemetry."""
    engine = ZGSearchEngine.get_instance()
    stats: ZGStats = engine.get_stats()

    tot_queries, tot_saved, depth_dist = ZGTelemetryStore.get_instance().get_snapshot()

    # Estimate average token savings ratio based on depth distribution
    # depth=0: ~95% savings, depth=1: ~80% savings, depth=2: 0% savings
    if tot_queries > 0:
        weighted_savings = (depth_dist.get(0, 0) * 0.95 + depth_dist.get(1, 0) * 0.80) / max(1, tot_queries)
    else:
        weighted_savings = 0.0

    stats_dict = ZGStatsResponse(
        total_symbols=stats.total_symbols,
        total_files=stats.total_files,
        total_lines=stats.total_lines,
        avg_lines_per_symbol=stats.avg_lines_per_symbol,
        is_ready=stats.is_ready,
        last_indexed_ts=stats.last_indexed_ts,
        total_queries=tot_queries,
        total_tokens_saved=tot_saved,
        depth_distribution=depth_dist,
        avg_savings_ratio=round(weighted_savings, 3),
    ).model_dump()

    return {
        "status": "ok",
        "result": stats_dict,
        "error": None,
    }


@router.post("/reindex", response_model=Dict[str, Any])
async def trigger_zg_reindex(
    max_files: int = Query(500, ge=10, le=2000),
    ctx: RequestContext = Depends(get_request_context),
) -> Dict[str, Any]:
    """Trigger background AST scanning and index refresh."""
    engine = ZGSearchEngine.get_instance()
    indexed_count = await asyncio.to_thread(engine.index_directory, max_files=max_files)
    stats = engine.get_stats()

    return {
        "status": "ok",
        "result": {
            "indexed_symbols": indexed_count,
            "total_symbols": stats.total_symbols,
            "total_files": stats.total_files,
            "is_ready": stats.is_ready,
        },
        "error": None,
    }
