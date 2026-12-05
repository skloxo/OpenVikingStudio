# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Reciprocal Rank Fusion (RRF) Engine for Hybrid Dense-Sparse Retrieval.

Key Principles:
1. Non-Parametric Rank Fusion: Combines dense vector similarity and sparse BM25 scores.
2. Standard Constant k=60: Industry consensus (Cormack et al.) preventing top ranks from dominating.
3. Provenance Tracking: Accurately labels each candidate as 'hybrid', 'dense_only', or 'sparse_only'.
4. Linear Complexity: O(N log N) rank merge with zero extra dependencies.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class FusedCandidate(BaseModel):
    """Hybrid candidate fused from dense and sparse rankings."""
    uri: str
    title: str = ""
    level: int = 2
    context_type: str = "resource"
    snippet: str = ""
    origin: str = "dense_only"  # "hybrid" | "dense_only" | "sparse_only"
    dense_rank: Optional[int] = None
    sparse_rank: Optional[int] = None
    dense_score: float = 0.0
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    normalized_score: float = 0.0
    fused_rank: int = 0
    extra_metadata: Dict[str, Any] = Field(default_factory=dict)


def rrf_fuse(
    dense_results: List[Dict[str, Any]],
    sparse_results: List[Dict[str, Any]],
    k: int = 60,
    top_k: int = 10,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
) -> List[FusedCandidate]:
    """
    Perform Reciprocal Rank Fusion on dense and sparse results.

    Args:
        dense_results: Ordered list of dicts with 'uri', 'score' (higher is better)
        sparse_results: Ordered list of dicts with 'uri', 'score'/'bm25_score'
        k: Smoothing constant (standard k=60)
        top_k: Maximum number of fused items to return
        dense_weight: Weight multiplier for dense stream
        sparse_weight: Weight multiplier for sparse BM25 stream

    Returns:
        Sorted list of FusedCandidate ordered by descending rrf_score.
    """
    candidates_by_uri: Dict[str, FusedCandidate] = {}
    seen_dense: set[str] = set()
    seen_sparse: set[str] = set()

    def _extract_score(item: Dict[str, Any], *keys: str) -> float:
        for key in keys:
            val = item.get(key)
            if val is not None:
                return float(val)
        return 0.0

    # 1. Ingest Dense Stream (deduplicate by keeping highest rank / first occurrence)
    dense_rank = 0
    for item in dense_results:
        uri = item.get("uri") or item.get("id")
        if not uri or uri in seen_dense:
            continue
        seen_dense.add(uri)
        dense_rank += 1

        dense_score = _extract_score(item, "score", "_score", "similarity")
        rrf_contrib = dense_weight / (k + dense_rank)

        candidates_by_uri[uri] = FusedCandidate(
            uri=uri,
            title=item.get("title") or item.get("name") or "",
            level=int(item.get("level", 2)),
            context_type=item.get("context_type", "resource"),
            snippet=item.get("snippet") or item.get("abstract") or item.get("text") or "",
            origin="dense_only",
            dense_rank=dense_rank,
            dense_score=dense_score,
            rrf_score=rrf_contrib,
            extra_metadata={
                k_meta: v_meta
                for k_meta, v_meta in item.items()
                if k_meta not in ("uri", "title", "level", "context_type", "snippet", "score", "_score")
            },
        )

    # 2. Ingest Sparse BM25 Stream (deduplicate by keeping highest rank / first occurrence)
    sparse_rank = 0
    for item in sparse_results:
        uri = item.get("uri") or item.get("id")
        if not uri or uri in seen_sparse:
            continue
        seen_sparse.add(uri)
        sparse_rank += 1

        sparse_score = _extract_score(item, "bm25_score", "score", "_score")
        rrf_contrib = sparse_weight / (k + sparse_rank)

        if uri in candidates_by_uri:
            cand = candidates_by_uri[uri]
            cand.origin = "hybrid"
            cand.sparse_rank = sparse_rank
            cand.bm25_score = sparse_score
            cand.rrf_score += rrf_contrib
            if not cand.snippet and (item.get("snippet") or item.get("text")):
                cand.snippet = item.get("snippet") or item.get("text") or ""
        else:
            candidates_by_uri[uri] = FusedCandidate(
                uri=uri,
                title=item.get("title") or item.get("name") or "",
                level=int(item.get("level", 2)),
                context_type=item.get("context_type", "resource"),
                snippet=item.get("snippet") or item.get("text") or "",
                origin="sparse_only",
                sparse_rank=sparse_rank,
                bm25_score=sparse_score,
                rrf_score=rrf_contrib,
                extra_metadata={
                    k_meta: v_meta
                    for k_meta, v_meta in item.items()
                    if k_meta not in ("uri", "title", "level", "context_type", "snippet", "bm25_score", "score", "_score")
                },
            )

    # 3. Sort by rrf_score descending
    sorted_candidates = sorted(
        candidates_by_uri.values(),
        key=lambda c: c.rrf_score,
        reverse=True,
    )

    # 4. Assign fused ranks and normalized scores
    top_candidates = sorted_candidates[:top_k]
    max_rrf = top_candidates[0].rrf_score if top_candidates and top_candidates[0].rrf_score > 0 else 1.0
    for final_rank, cand in enumerate(top_candidates, start=1):
        cand.fused_rank = final_rank
        cand.normalized_score = round(cand.rrf_score / max_rrf, 4)
        cand.rrf_score = round(cand.rrf_score, 6)

    return top_candidates
