# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Watchdog service for entropy inspection and on-demand evaluation (Stage 2.1).

Automated mutation-triggered 5-query storms and unsolicited auto-qg task generation
have been gracefully retired to protect system tranquility and 2080Ti compute stability.
Manual on-demand quality gate sweeps and strategy dispatches remain supported.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import httpx

logger = logging.getLogger("openviking.entropy_watchdog")

def _load_gold_queries() -> List[str]:
    """Load golden evaluation queries from OPENVIKING_GOLD_QUERIES env or data-dir JSON."""
    env_raw = os.environ.get("OPENVIKING_GOLD_QUERIES", "").strip()
    if env_raw:
        try:
            parsed = json.loads(env_raw)
            if isinstance(parsed, list):
                return [str(q).strip() for q in parsed if str(q).strip()]
        except Exception:
            return [q.strip() for q in env_raw.split(",") if q.strip()]
    try:
        from openviking.storage.sqlite_base import get_openviking_data_dir

        q_file = get_openviking_data_dir("entropy/gold_queries.json")
        if q_file.is_file():
            data = json.loads(q_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(q).strip() for q in data if str(q).strip()]
    except Exception:
        pass
    return []


GOLD_QUERIES: List[str] = _load_gold_queries()


def _resolve_api_key() -> str:
    """Resolve active OpenViking API key from environment, mcp config, or local ov.conf."""
    key = os.environ.get("OPENVIKING_API_KEY")
    if key:
        return key
    mcp_cfg = Path.home() / ".gemini" / "config" / "mcp_config.json"
    if mcp_cfg.exists():
        try:
            with open(mcp_cfg, "r", encoding="utf-8") as f:
                data = json.load(f)
            env_vars = data.get("mcpServers", {}).get("openviking", {}).get("env", {})
            found = env_vars.get("OPENVIKING_API_KEY") or env_vars.get("OPENVIKING_ROOT_API_KEY")
            if found:
                return found
        except Exception as e:
            logger.debug("[EntropyWatchdog] Failed reading API key from mcp_config.json: %s", e)
    from openviking.storage.sqlite_base import get_openviking_data_dir

    ov_conf_env = os.environ.get("OPENVIKING_CONFIG_FILE", "").strip()
    ov_conf = (
        Path(ov_conf_env).expanduser()
        if ov_conf_env
        else get_openviking_data_dir().parent / "ov.conf"
    )
    if ov_conf.exists():
        try:
            with open(ov_conf, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("api_key"):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception as e:
            logger.debug("[EntropyWatchdog] Failed reading API key from ov.conf: %s", e)
    return ""


def _make_task(task_id: str, task_type: str, resource_id: str, created_at: float, meta: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "task_id": task_id, "task_type": task_type, "status": "completed", "stage": "completed",
        "created_at": created_at, "updated_at": time.time(), "resource_id": resource_id,
        "account_id": "default", "user_id": "default", "meta": meta, "result": result,
        "error": None, "auth": {},
    }


class EntropyWatchdog:
    """Watchdog service for on-demand quality gate evaluation and strategy dispatch."""

    _instance: Optional["EntropyWatchdog"] = None

    def __init__(self) -> None:
        self._running = False
        self._loop_task: Optional[asyncio.Task[None]] = None
        self._cycle_lock: Optional[asyncio.Lock] = None
        self._tracker: Any = None
        self._last_activity_time: float = time.time()
        self._idle_threshold_seconds: float = 1800.0  # 30 minutes
        self._check_interval_seconds: float = 60.0

    @classmethod
    def get_instance(cls) -> "EntropyWatchdog":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _get_lock(self) -> asyncio.Lock:
        if self._cycle_lock is None:
            self._cycle_lock = asyncio.Lock()
        return self._cycle_lock

    def start(self, task_tracker: Any = None) -> None:
        """Start the watchdog daemon in passive mode (automated storms retired)."""
        if self._running:
            return
        self._running = True
        self._tracker = task_tracker
        self._last_activity_time = time.time()
        self._loop_task = asyncio.create_task(self._run_loop())
        logger.info("[EntropyWatchdog] Watchdog daemon started with autonomous idle cycle")

    def stop(self) -> None:
        """Stop the background watchdog gracefully."""
        self._running = False
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
        logger.info("[EntropyWatchdog] Watchdog daemon stopped")

    def notify_mutation(self, task_type: str = "mutation", resource_id: Optional[str] = None) -> None:
        """Passive mutation hook. Automated 5-query task storm is retired (Stage 2.1)."""
        self._last_activity_time = time.time()
        logger.debug(
            "[EntropyWatchdog] Mutation noted (%s, resource=%s). Automated evaluation is retired.",
            task_type,
            resource_id,
        )

    def notify_zero_hit(self, query: str) -> None:
        """Passive zero-hit hook. Automated task generation is retired."""
        logger.debug("[EntropyWatchdog] Zero-hit query observed: %s", query)

    def is_system_idle(self) -> bool:
        """Check if system has been idle for >= idle_threshold_seconds without active tasks."""
        now = time.time()
        if (now - self._last_activity_time) < self._idle_threshold_seconds:
            return False
        if self._tracker and hasattr(self._tracker, "get_active_task_count"):
            try:
                if self._tracker.get_active_task_count() > 0:
                    self._last_activity_time = now
                    return False
            except Exception:
                pass
        return True

    def trigger_crystallization_cycle(self, reason: str = "manual") -> Dict[str, Any]:
        """Trigger autonomous or manual crystallization and dreaming defect miner cycle."""
        try:
            from openviking.service.entropy_crystallizer import EntropyCrystallizer
            crystallizer = EntropyCrystallizer.get_instance()
            c_res = crystallizer.run_crystallization_cycle(reason=reason)
            try:
                from openviking.service.offline_dreamer import OfflineDreamer
                dream_res = OfflineDreamer.get_instance().run_dream_cycle(theme=reason)
                c_res["dream_consolidation"] = dream_res.model_dump()
            except Exception as d_exc:
                logger.debug("[EntropyWatchdog] Offline dreamer hook skipped: %s", d_exc)
            return c_res
        except Exception as exc:
            logger.warning("[EntropyWatchdog] Crystallization cycle error: %s", exc)
            return {"status": "error", "error": str(exc), "reason": reason}

    def check_and_enforce_dream_watchdog(self, dry_run: bool = False, force: bool = False) -> Dict[str, Any]:
        """Check high-watermark fragments and nightly REM low-load window, enforcing dream consolidation."""
        now = time.time()
        now_dt = datetime.now(timezone.utc)
        current_hour = now_dt.hour
        is_rem_window = 2 <= current_hour <= 6

        try:
            from openviking.service.memory_purity import MemoryPurityBenchmark
            from openviking.service.offline_dreamer import OfflineDreamer

            purity_bench = MemoryPurityBenchmark.get_instance()
            purity_report = purity_bench.compute_purity_report()
            dreamer = OfflineDreamer.get_instance()

            unconsolidated = purity_report.unconsolidated_fragments
            last_dream_ts = dreamer._last_dream_timestamp
            hours_since_last_dream = (now - last_dream_ts) / 3600.0 if last_dream_ts > 0 else 999.0

            should_trigger = False
            trigger_reason = "none"

            if force:
                should_trigger = True
                trigger_reason = "force_enforce"
            elif unconsolidated >= 100 and (now - self._last_activity_time) >= 900.0:
                should_trigger = True
                trigger_reason = "high_watermark_fragments"
            elif is_rem_window and hours_since_last_dream >= 6.0:
                should_trigger = True
                trigger_reason = "nightly_rem_window"

            result: Dict[str, Any] = {
                "triggered": should_trigger,
                "reason": trigger_reason,
                "current_hour_utc": current_hour,
                "is_rem_window": is_rem_window,
                "unconsolidated_fragments": unconsolidated,
                "hours_since_last_dream": round(hours_since_last_dream, 2),
                "purity_score": purity_report.purity_score,
                "snr_ratio": purity_report.snr_ratio,
            }

            if should_trigger:
                logger.info(
                    "[EntropyWatchdog] Automated dream watchdog triggered (reason=%s, unconsolidated=%d, rem=%s)",
                    trigger_reason, unconsolidated, is_rem_window,
                )
                cycle_res = dreamer.run_dream_cycle(theme=f"watchdog_{trigger_reason}", dry_run=dry_run)
                result["dream_cycle"] = cycle_res.model_dump()

            return result
        except Exception as e:
            logger.warning("[EntropyWatchdog] Dream watchdog enforcement check failed: %s", e)
            return {"triggered": False, "error": str(e), "timestamp": now}

    async def _run_loop(self) -> None:
        """Idle daemon loop: scans for system idle condition and triggers background crystallization & dreaming."""
        try:
            while self._running:
                await asyncio.sleep(self._check_interval_seconds)
                # 1. Periodic watchdog dream enforcement & cold-archive sweep
                try:
                    from openviking.service.memory_auto_archive import maybe_run_auto_cold_archive
                    self.check_and_enforce_dream_watchdog(dry_run=False, force=False)
                    maybe_run_auto_cold_archive(self)
                except Exception as w_e:
                    logger.debug("[EntropyWatchdog] Background watchdog enforcement skipped: %s", w_e)

                # 2. System idle check
                if self.is_system_idle():
                    logger.info("[EntropyWatchdog] System idle (>= %.0fs), triggering crystallization.", self._idle_threshold_seconds)
                    self.trigger_crystallization_cycle(reason="idle_auto_cycle")
                    self._last_activity_time = time.time()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug("[EntropyWatchdog] Loop exit: %s", e)

    async def _run_real_evaluation(self) -> List[Dict[str, Any]]:
        """Run real physical vector search against resolved OpenViking endpoint for gold queries."""
        from openviking.service.endpoint_resolver import get_openviking_endpoint

        endpoint = get_openviking_endpoint()
        api_key = _resolve_api_key()
        results: List[Dict[str, Any]] = []

        headers: Dict[str, str] = {
            "X-OpenViking-Account": "default",
            "X-OpenViking-User": "default",
            "X-OpenViking-Internal-Probe": "1",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        async with httpx.AsyncClient(trust_env=False, timeout=8.0) as client:
            for q in GOLD_QUERIES:
                t0 = time.time()
                try:
                    resp = await client.post(
                        f"{endpoint}/api/v1/search/find",
                        json={"query": q, "limit": 3, "mode": "fast"},
                        headers=headers,
                    )
                    latency_ms = round((time.time() - t0) * 1000, 1)
                    item: Dict[str, Any] = {"query": q, "hit": False, "total": 0, "top_score": 0.0, "top_uri": "", "latency_ms": latency_ms}
                    if resp.status_code == 200:
                        data = resp.json().get("result", {})
                        all_items = data.get("resources", []) + data.get("memories", []) + data.get("skills", [])
                        best = max(all_items, key=lambda x: float(x.get("score", 0.0))) if all_items else None
                        top_score = float(best.get("score", 0.0)) if best else 0.0
                        item.update({
                            "hit": len(all_items) > 0 and top_score > 0.0,
                            "total": data.get("total", len(all_items)),
                            "top_score": round(top_score, 4),
                            "top_uri": best.get("uri", "") if best else "",
                        })
                    else:
                        item["error"] = f"HTTP {resp.status_code}"
                    results.append(item)
                except Exception as e:
                    results.append({"query": q, "hit": False, "total": 0, "top_score": 0.0, "top_uri": "", "latency_ms": round((time.time() - t0) * 1000, 1), "error": str(e)})
        return results

    async def trigger_cycle(self, reason: str = "manual_trigger") -> Dict[str, Any]:
        """Execute on-demand Quality Gate evaluation when explicitly requested."""
        async with self._get_lock():
            now = time.time()
            date_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            logger.info("[EntropyWatchdog] Executing on-demand quality gate evaluation (reason=%s)...", reason)

            eval_results = await self._run_real_evaluation()
            total_cases = len(eval_results)
            hits = sum(1 for r in eval_results if r.get("hit"))
            hit_rate = round(hits / total_cases, 3) if total_cases > 0 else 0.0
            avg_top_score = round(sum(r.get("top_score", 0.0) for r in eval_results) / total_cases, 4) if total_cases > 0 else 0.0
            avg_latency = round(sum(r.get("latency_ms", 0.0) for r in eval_results) / total_cases, 1) if total_cases > 0 else 0.0

            fault_cases = [r for r in eval_results if not r.get("hit") or r.get("top_score", 0.0) < 0.50]
            if total_cases == 0:
                status_verdict = "skipped_no_gold_queries"
            else:
                is_healthy = len(fault_cases) == 0 and avg_top_score >= 0.65
                status_verdict = "healthy_pass" if is_healthy else f"drift_detected_{len(fault_cases)}_faults"

            qg_task_id = f"manual-qg-{date_str}-{str(uuid4())[:6]}"
            qg_metrics = {
                "evaluated_cases": total_cases, "total_cases": total_cases,
                "total_queries": total_cases, "completed_queries": total_cases,
                "composite_score": avg_top_score, "hit_rate": hit_rate,
                "avg_latency_ms": avg_latency, "fault_cases_count": len(fault_cases),
                "trigger_source": "EntropyWatchdog", "trigger_reason": reason,
                "query_breakdown": eval_results,
            }
            qg_task = _make_task(
                qg_task_id, "quality_gate", f"viking://benchmark/quality_gate/manual_sweep_{date_str}",
                now - 3.5, qg_metrics, {**qg_metrics, "status_verdict": status_verdict, "query_evaluations": eval_results},
            )
            await self._persist_task(qg_task)
            logger.info("[EntropyWatchdog] Quality gate record created: %s (composite=%.4f)", qg_task_id, avg_top_score)

            return {
                "quality_gate_task_id": qg_task_id,
                "status": "completed",
                "timestamp": now,
                "composite_score": avg_top_score,
                "fault_count": len(fault_cases),
            }

    async def dispatch_entropy_strategy(
        self,
        strategy: str,
        target: Optional[str] = None,
        account_id: str = "default",
        *,
        dry_run: bool = True,
    ) -> str:
        from openviking.service.entropy_strategies import dispatch_entropy_strategy
        return await dispatch_entropy_strategy(
            strategy, target, account_id=account_id, persist_fn=self._persist_task, dry_run=dry_run
        )

    async def dispatch_memory_dream(
        self, theme: str = "general_reflection", account_id: str = "default", *, dry_run: bool = True
    ) -> str:
        if not dry_run:
            try:
                from openviking.service.offline_dreamer import OfflineDreamer
                OfflineDreamer.get_instance().run_dream_cycle(theme=theme, account_id=account_id)
            except Exception as e:
                logger.debug("[EntropyWatchdog] OfflineDreamer dispatch skipped: %s", e)
        return await self.dispatch_entropy_strategy("memory_dream", target=theme, account_id=account_id, dry_run=dry_run)

    async def dispatch_memory_compaction(self, account_id: str = "default", *, dry_run: bool = True) -> str:
        return await self.dispatch_entropy_strategy("memory_compaction", account_id=account_id, dry_run=dry_run)

    async def dispatch_fact_mutation(
        self, source_doc: str = "session_stream", account_id: str = "default", *, dry_run: bool = True
    ) -> str:
        return await self.dispatch_entropy_strategy("fact_mutation", target=source_doc, account_id=account_id, dry_run=dry_run)

    async def dispatch_entity_summarization(
        self, entity: str = "OpenViking", account_id: str = "default", *, dry_run: bool = True
    ) -> str:
        return await self.dispatch_entropy_strategy("entity_summarization", target=entity, account_id=account_id, dry_run=dry_run)

    async def dispatch_four_tier_governance(
        self, topic: str = "vector_entropy", account_id: str = "default", *, dry_run: bool = True
    ) -> str:
        return await self.dispatch_entropy_strategy("four_tier_governance", target=topic, account_id=account_id, dry_run=dry_run)

    async def _persist_task(self, task_dict: Dict[str, Any]) -> None:
        """Persist task record to SQLite WAL and notify TaskTracker."""
        try:
            from openviking.storage.sqlite_base import SQLiteManager, get_openviking_data_dir

            db_path = get_openviking_data_dir("entropy_watchdog_tasks.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            with SQLiteManager.open(db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS watchdog_tasks (
                        task_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT OR REPLACE INTO watchdog_tasks (task_id, payload_json, created_at) VALUES (?, ?, ?)",
                    (
                        str(task_dict["task_id"]),
                        json.dumps(task_dict, ensure_ascii=False),
                        time.time(),
                    ),
                )

            if self._tracker and hasattr(self._tracker, "_store") and self._tracker._store:
                try:
                    await self._tracker._store.create(task_dict)
                except Exception as e:
                    logger.warning("[EntropyWatchdog] Failed to notify TaskTracker store for %s: %s", task_dict.get("task_id"), e)
        except Exception as e:
            logger.warning("[EntropyWatchdog] Failed to persist task %s: %s", task_dict.get("task_id"), e)


def get_entropy_watchdog() -> EntropyWatchdog:
    """Global accessor for EntropyWatchdog singleton."""
    return EntropyWatchdog.get_instance()
