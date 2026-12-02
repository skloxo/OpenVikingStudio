# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Thread-safe retrieval statistics accumulator.

Collects per-query metrics from the ``HierarchicalRetriever`` so that
the ``RetrievalObserver`` can report aggregate health and quality data
via the observer API.
"""

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from openviking.storage.sqlite_base import resolve_openviking_data_dir


def _resolve_retrieval_stats_file() -> Path:
    """Resolve persistent retrieval stats file path from env or OVConfig data dir."""
    env_path = os.environ.get("OPENVIKING_RETRIEVAL_STATS_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return resolve_openviking_data_dir("retrieval_stats.json")


@dataclass
class RetrievalStats:
    """Accumulated retrieval statistics.

    All counters are monotonically increasing within a server lifetime.
    The observer reads them to compute rates and averages.
    """

    total_queries: int = 0
    total_results: int = 0
    zero_result_queries: int = 0
    total_score_sum: float = 0.0
    max_score: float = 0.0
    min_score: float = float("inf")
    queries_by_type: Dict[str, int] = field(default_factory=dict)
    rerank_used: int = 0
    rerank_fallback: int = 0
    total_latency_ms: float = 0.0
    max_latency_ms: float = 0.0

    @property
    def avg_results_per_query(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return self.total_results / self.total_queries

    @property
    def zero_result_rate(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return self.zero_result_queries / self.total_queries

    @property
    def avg_score(self) -> float:
        if self.total_results == 0:
            return 0.0
        return self.total_score_sum / self.total_results

    @property
    def avg_latency_ms(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return self.total_latency_ms / self.total_queries

    def to_dict(self) -> dict:
        """Serialize stats for API responses."""
        return {
            "total_queries": self.total_queries,
            "total_results": self.total_results,
            "zero_result_queries": self.zero_result_queries,
            "zero_result_rate": round(self.zero_result_rate, 4),
            "avg_results_per_query": round(self.avg_results_per_query, 2),
            "avg_score": round(self.avg_score, 4),
            "max_score": round(self.max_score, 4) if self.total_results > 0 else 0.0,
            "min_score": round(self.min_score, 4) if self.total_results > 0 else 0.0,
            "queries_by_type": dict(self.queries_by_type),
            "rerank_used": self.rerank_used,
            "rerank_fallback": self.rerank_fallback,
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "max_latency_ms": round(self.max_latency_ms, 1),
        }


class RetrievalStatsCollector:
    """Thread-safe singleton that accumulates retrieval metrics with disk persistence."""

    def __init__(self, persistence_file: Optional[Path] = None, auto_load: bool = False) -> None:
        self._lock = threading.Lock()
        self._stats = RetrievalStats()
        self._persistence_file = persistence_file or _resolve_retrieval_stats_file()
        if auto_load:
            self.load_from_disk()

    def load_from_disk(self, file_path: Optional[Path] = None) -> None:
        """Load persistent retrieval statistics from JSON file."""
        target_path = file_path or self._persistence_file
        if not target_path or not target_path.is_file():
            return
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            with self._lock:
                self._stats.total_queries = data.get("total_queries", 0)
                self._stats.total_results = data.get("total_results", 0)
                self._stats.zero_result_queries = data.get("zero_result_queries", 0)
                self._stats.total_score_sum = data.get("total_score_sum", 0.0)
                self._stats.max_score = data.get("max_score", 0.0)
                self._stats.min_score = data.get("min_score", float("inf"))
                self._stats.queries_by_type = dict(data.get("queries_by_type", {}))
                self._stats.rerank_used = data.get("rerank_used", 0)
                self._stats.rerank_fallback = data.get("rerank_fallback", 0)
                self._stats.total_latency_ms = data.get("total_latency_ms", 0.0)
                self._stats.max_latency_ms = data.get("max_latency_ms", 0.0)
        except Exception:
            pass

    def save_to_disk(self, file_path: Optional[Path] = None) -> None:
        """Persist current retrieval statistics to JSON file."""
        target_path = file_path or self._persistence_file
        if not target_path:
            return
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = target_path.with_suffix(".tmp")
            with self._lock:
                data = {
                    "total_queries": self._stats.total_queries,
                    "total_results": self._stats.total_results,
                    "zero_result_queries": self._stats.zero_result_queries,
                    "total_score_sum": self._stats.total_score_sum,
                    "max_score": self._stats.max_score,
                    "min_score": self._stats.min_score,
                    "queries_by_type": self._stats.queries_by_type,
                    "rerank_used": self._stats.rerank_used,
                    "rerank_fallback": self._stats.rerank_fallback,
                    "total_latency_ms": self._stats.total_latency_ms,
                    "max_latency_ms": self._stats.max_latency_ms,
                }
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            tmp_path.replace(target_path)
        except Exception:
            pass

    def record_query(
        self,
        context_type: str,
        result_count: int,
        scores: list[float],
        latency_ms: float = 0.0,
        rerank_used: bool = False,
        rerank_fallback: bool = False,
    ) -> None:
        """Record metrics from a single retrieval query."""
        with self._lock:
            self._stats.total_queries += 1
            self._stats.total_results += result_count

            if result_count == 0:
                self._stats.zero_result_queries += 1

            for s in scores:
                self._stats.total_score_sum += s
                if s > self._stats.max_score:
                    self._stats.max_score = s
                if s < self._stats.min_score:
                    self._stats.min_score = s

            self._stats.queries_by_type[context_type] = (
                self._stats.queries_by_type.get(context_type, 0) + 1
            )

            if rerank_used:
                self._stats.rerank_used += 1
            if rerank_fallback:
                self._stats.rerank_fallback += 1

            self._stats.total_latency_ms += latency_ms
            if latency_ms > self._stats.max_latency_ms:
                self._stats.max_latency_ms = latency_ms

        self.save_to_disk()

        try:
            from openviking.metrics.datasources import RetrievalStatsDataSource

            RetrievalStatsDataSource.record_retrieval(
                context_type=str(context_type or "unknown"),
                result_count=int(result_count),
                latency_seconds=latency_ms / 1000.0,
                rerank_used=bool(rerank_used),
                rerank_fallback=bool(rerank_fallback),
            )
        except Exception:
            pass

    def snapshot(self) -> RetrievalStats:
        """Return a copy of the current stats."""
        with self._lock:
            import copy

            return copy.deepcopy(self._stats)

    def reset(self) -> None:
        """Reset all counters (useful for testing)."""
        with self._lock:
            self._stats = RetrievalStats()


# Module-level singleton.
_collector: RetrievalStatsCollector | None = None
_collector_lock = threading.Lock()


def get_stats_collector() -> RetrievalStatsCollector:
    """Return the global stats collector singleton."""
    global _collector
    if _collector is None:
        with _collector_lock:
            if _collector is None:
                _collector = RetrievalStatsCollector(auto_load=True)
    return _collector
