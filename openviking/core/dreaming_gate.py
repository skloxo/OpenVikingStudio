# -*- coding: utf-8 -*-
"""Offline Asynchronous Dreaming Defect Miner & EntropyCrystallizer Fusion.

Card-Evolution-CICD-DreamingGate (v1.5.43)
Mines systemic defects from agent execution traces in offline low-traffic hours,
and executes unified tri-gate crystallization to eliminate timer conflicts.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from openviking.service.entropy_crystallizer import (
    EntropyCrystallizer,
    MemoryFragment,
)
from openviking.storage.sqlite_base import SQLiteStoreBase


@dataclass
class DreamingDefect:
    """Represents a cluster of systemic defects mined during offline dreaming."""
    defect_id: str
    cluster_topic: str
    severity: str  # "high", "medium", "low"
    failing_traces_count: int
    candidate_patch: str
    associated_crystal_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)


@dataclass
class DreamingJobStatus:
    """State tracking for asynchronous dreaming operations."""
    status: str = "idle"  # "idle", "running", "completed", "failed"
    last_run_timestamp: float = 0.0
    total_traces_scanned: int = 0
    defects_mined: int = 0
    crystals_fused: int = 0
    last_defect_ids: List[str] = field(default_factory=list)
    last_crystal_ids: List[str] = field(default_factory=list)


class DreamingDefectMiner(SQLiteStoreBase):
    """Engine executing offline trace clustering and tri-gate crystallization."""

    default_rel_path = "evolution/dreaming_gate.db"

    def __init__(self, db_path: Optional[Union[str, Path]] = None) -> None:
        super().__init__(db_path=db_path, default_rel_path="evolution/dreaming_gate.db")
        self.status = DreamingJobStatus()
        self.defects: Dict[str, DreamingDefect] = {}
        self._load_state()

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dreaming_defects (
                    defect_id TEXT PRIMARY KEY,
                    cluster_topic TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    failing_traces_count INTEGER NOT NULL,
                    candidate_patch TEXT NOT NULL,
                    associated_crystal_id TEXT,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dreaming_status (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    status TEXT NOT NULL,
                    last_run_timestamp REAL NOT NULL,
                    total_traces_scanned INTEGER NOT NULL,
                    defects_mined INTEGER NOT NULL,
                    crystals_fused INTEGER NOT NULL,
                    last_defect_ids_json TEXT NOT NULL,
                    last_crystal_ids_json TEXT NOT NULL
                )
                """
            )

    def _load_state(self) -> None:
        with self._connection() as conn:
            defect_rows = conn.execute(
                "SELECT defect_id, cluster_topic, severity, failing_traces_count, "
                "candidate_patch, associated_crystal_id, created_at FROM dreaming_defects"
            ).fetchall()
            for r in defect_rows:
                d = DreamingDefect(
                    defect_id=r["defect_id"],
                    cluster_topic=r["cluster_topic"],
                    severity=r["severity"],
                    failing_traces_count=int(r["failing_traces_count"]),
                    candidate_patch=r["candidate_patch"],
                    associated_crystal_id=r["associated_crystal_id"],
                    created_at=float(r["created_at"]),
                )
                self.defects[d.defect_id] = d

            st_row = conn.execute(
                "SELECT status, last_run_timestamp, total_traces_scanned, defects_mined, "
                "crystals_fused, last_defect_ids_json, last_crystal_ids_json "
                "FROM dreaming_status WHERE id = 1"
            ).fetchone()
            if st_row:
                self.status = DreamingJobStatus(
                    status=st_row["status"],
                    last_run_timestamp=float(st_row["last_run_timestamp"]),
                    total_traces_scanned=int(st_row["total_traces_scanned"]),
                    defects_mined=int(st_row["defects_mined"]),
                    crystals_fused=int(st_row["crystals_fused"]),
                    last_defect_ids=json.loads(st_row["last_defect_ids_json"] or "[]"),
                    last_crystal_ids=json.loads(st_row["last_crystal_ids_json"] or "[]"),
                )

    def _save_state(self, new_defects: List[DreamingDefect]) -> None:
        with self._connection() as conn:
            for d in new_defects:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO dreaming_defects (
                        defect_id, cluster_topic, severity, failing_traces_count,
                        candidate_patch, associated_crystal_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d.defect_id,
                        d.cluster_topic,
                        d.severity,
                        d.failing_traces_count,
                        d.candidate_patch,
                        d.associated_crystal_id,
                        d.created_at,
                    ),
                )
            conn.execute(
                """
                INSERT OR REPLACE INTO dreaming_status (
                    id, status, last_run_timestamp, total_traces_scanned,
                    defects_mined, crystals_fused, last_defect_ids_json, last_crystal_ids_json
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.status.status,
                    self.status.last_run_timestamp,
                    self.status.total_traces_scanned,
                    self.status.defects_mined,
                    self.status.crystals_fused,
                    json.dumps(self.status.last_defect_ids),
                    json.dumps(self.status.last_crystal_ids),
                ),
            )

    def run_dreaming_cycle(
        self,
        sample_traces: Optional[List[Dict[str, Any]]] = None,
        pending_fragments: Optional[List[MemoryFragment]] = None,
    ) -> Dict[str, Any]:
        """Execute unified Dreaming cycle: trace clustering + tri-gate fusion."""
        self.status.status = "running"
        now = time.time()
        self.status.last_run_timestamp = now

        traces = sample_traces or []
        self.status.total_traces_scanned = len(traces)
        mined_defects: List[DreamingDefect] = []
        fused_crystal_ids: List[str] = []

        # 1. Unified EntropyCrystallizer Execution (Eliminating redundant timers)
        crystallizer = EntropyCrystallizer.get_instance()
        if pending_fragments:
            try:
                c_res = crystallizer.distill_crystal(
                    fragments=pending_fragments,
                    axiom="Offline Dreaming: Crystallized consolidated cross-session learnings.",
                    version_range=">=1.5.0",
                )
                fused_crystal_ids.append(c_res.crystal.uri)
            except Exception:
                # Soft fault-isolation on crystallization step
                pass

        # 2. Trace Clustering & Defect Mining
        if not traces:
            try:
                from openviking.core.rsi_trajectory_store import RSITrajectoryStore

                rsi_store = RSITrajectoryStore.get_instance()
                with rsi_store._connection() as conn:
                    rows = conn.execute(
                        "SELECT session_id, turn_index, turn_data_json FROM rsi_trajectories "
                        "ORDER BY created_at DESC LIMIT 100"
                    ).fetchall()
                loaded_traces: List[Dict[str, Any]] = []
                for row in rows:
                    try:
                        turn_data = json.loads(row["turn_data_json"] if hasattr(row, "keys") else row[2])
                    except Exception:
                        continue
                    if isinstance(turn_data, dict):
                        loaded_traces.append(turn_data)
                traces = loaded_traces
            except Exception:
                traces = []

        self.status.total_traces_scanned = len(traces)

        if not traces:
            # No sample traces and no persisted trajectories -> mine 0 defects (never fabricate)
            pass
        else:
            # Cluster failures by common error keywords
            error_clusters: Dict[str, List[Dict[str, Any]]] = {}
            for tr in traces:
                if not tr.get("success", True):
                    cat = tr.get("category", "GeneralExecutionFailure")
                    error_clusters.setdefault(cat, []).append(tr)

            for cat, cluster_traces in error_clusters.items():
                def_id = f"def_{uuid.uuid4().hex[:8]}"
                cand_patch = (
                    f"--- a/skills/{cat.lower()}/SKILL.md\n"
                    f"+++ b/skills/{cat.lower()}/SKILL.md\n"
                    "@@ -5,3 +5,4 @@\n"
                    f"+- DO NOT repeat failure pattern in {cat}.\n"
                    "+- INSTEAD apply validated defensive precondition check.\n"
                )
                defect = DreamingDefect(
                    defect_id=def_id,
                    cluster_topic=f"Systemic Failure in {cat}",
                    severity="high" if len(cluster_traces) >= 3 else "medium",
                    failing_traces_count=len(cluster_traces),
                    candidate_patch=cand_patch,
                    associated_crystal_id=fused_crystal_ids[0] if fused_crystal_ids else None,
                )
                self.defects[def_id] = defect
                mined_defects.append(defect)

        self.status.status = "completed"
        self.status.defects_mined = len(mined_defects)
        self.status.crystals_fused = len(fused_crystal_ids)
        self.status.last_defect_ids = [d.defect_id for d in mined_defects]
        self.status.last_crystal_ids = fused_crystal_ids
        self._save_state(mined_defects)

        return {
            "status": "completed",
            "traces_scanned": self.status.total_traces_scanned,
            "defects_mined": len(mined_defects),
            "defects": [d.__dict__ for d in mined_defects],
            "crystals_fused": len(fused_crystal_ids),
            "crystal_ids": fused_crystal_ids,
        }
