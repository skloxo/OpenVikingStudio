# -*- coding: utf-8 -*-
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Task Card Manager for Autonomous Issue Filing and Lifecycle Governance.

Implements the Charlie Munger Inversion & Occam's Razor System:
1. Decentralized Ingestion: Any satellite or local agent can file bug reports via MCP.
2. Anti-Card-Storm: Semantic fingerprint deduplication collapses cascades into single cards.
3. Blame-Shift Defense: 4xx client parameter errors are rejected at the gate.
4. Clean Inbox Decoupling: Avoids concurrent Git mutation on REFACTORING_PLAN.md.
5. Structured Lifecyle: Pending -> Triaged -> Resolved with commit and tag traceability.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("openviking.service.task_card_manager")


@dataclass
class IssueTaskCard:
    """Strongly-typed DTO for issue task card filing."""
    title: str
    module: str
    symptom: str
    hypothesis: str = ""
    reproduce_steps: str = ""
    suggested_action: str = ""
    reporting_agent: str = "agent"
    priority: str = "P1"


class TaskCardManager:
    """Singleton manager for autonomous issue filing, deduplication, and lifecycle tracking."""

    _instance: Optional["TaskCardManager"] = None
    _lock = threading.Lock()

    def __init__(self, base_dir: Optional[Path] = None):
        if base_dir is None:
            base_dir = Path.home() / ".openviking" / "data" / "viking" / "default" / "resources" / "task_cards"
        self._inbox_dir = base_dir / "inbox"
        self._resolved_dir = base_dir / "resolved"
        self._inbox_dir.mkdir(parents=True, exist_ok=True)
        self._resolved_dir.mkdir(parents=True, exist_ok=True)
        self._rw_lock = threading.RLock()
        self._pending_fingerprint_index: Dict[str, str] = {}
        self._initialized_dbs: set[Path] = set()
        self._init_db()
        self._build_inbox_index()

    @property
    def _db_path(self) -> Path:
        return self._inbox_dir.parent / "task_cards.db"

    def _init_db(self) -> None:
        from openviking.storage.sqlite_base import SQLiteManager

        db_path = self._db_path
        if db_path in self._initialized_dbs and db_path.exists():
            return
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with SQLiteManager.open(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_cards (
                    card_id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    last_seen_at REAL NOT NULL,
                    resolved_at REAL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_task_cards_fp_status ON task_cards (fingerprint, status)"
            )
        self._initialized_dbs.add(db_path)

    def _upsert_card_db(self, data: Dict[str, Any]) -> None:
        from openviking.storage.sqlite_base import SQLiteManager

        self._init_db()
        with SQLiteManager.open(self._db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO task_cards (
                    card_id, fingerprint, status, payload_json, last_seen_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    data["card_id"],
                    data["fingerprint"],
                    data.get("status", "pending"),
                    json.dumps(data, ensure_ascii=False),
                    float(data.get("last_seen_at") or time.time()),
                    data.get("resolved_at"),
                ),
            )

    def _build_inbox_index(self) -> None:
        """Scan SQLite WAL (and migrate any legacy JSON files) to build O(1) fingerprint index."""
        from openviking.storage.sqlite_base import SQLiteManager

        self._pending_fingerprint_index.clear()
        with SQLiteManager.open(self._db_path) as conn:
            rows = conn.execute(
                "SELECT card_id, fingerprint FROM task_cards WHERE status = 'pending'"
            ).fetchall()
            for r in rows:
                self._pending_fingerprint_index[r["fingerprint"]] = r["card_id"]

        if not self._pending_fingerprint_index:
            for folder in (self._inbox_dir, self._resolved_dir):
                for json_path in folder.glob("*.json"):
                    try:
                        data = json.loads(json_path.read_text(encoding="utf-8"))
                        if "card_id" in data and "fingerprint" in data:
                            self._upsert_card_db(data)
                            if data.get("status") == "pending":
                                self._pending_fingerprint_index[data["fingerprint"]] = data["card_id"]
                    except Exception as e:
                        logger.warning("[TaskCardManager] Failed migrating legacy card %s: %s", json_path, e)

    @classmethod
    def get_instance(cls) -> "TaskCardManager":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def _compute_fingerprint(self, module: str, symptom: str) -> str:
        """Compute 12-char deterministic fingerprint from module and normalized symptom core."""
        norm_mod = module.strip().lower()
        # Strip timestamps, dynamic numbers, PIDs, and hex IDs from symptom signature
        norm_sym = symptom.strip().lower()
        norm_sym = re.sub(r"0x[0-9a-f]+", "", norm_sym)
        norm_sym = re.sub(r"\d{4}-\d{2}-\d{2}[t\s]\d{2}:\d{2}:\d{2}", "", norm_sym)
        norm_sym = re.sub(r"\d+\.\d+ms", "", norm_sym)
        # 脱敏进程 PID / 线程 ID，杜绝因进程号漂移引发卡片风暴
        norm_sym = re.sub(r"(pid|process|thread|task)[^0-9a-zA-Z]*\d+", r"\1 *", norm_sym, flags=re.IGNORECASE)
        # 脱敏浮点与百分比指标 (如 100.0% 或 98.5%)
        norm_sym = re.sub(r"\d+(\.\d+)?%", "*%", norm_sym)
        # 脱敏临时端口与连续多位数字
        norm_sym = re.sub(r":\d{4,5}\b", ":*", norm_sym)
        norm_sym = re.sub(r"\b\d{4,}\b", "*", norm_sym)
        signature = f"{norm_mod}::{norm_sym[:120]}"
        return hashlib.sha256(signature.encode("utf-8")).hexdigest()[:12]

    def _validate_blame_shift(self, symptom: str) -> None:
        """Reject obvious 4xx client bad requests to avoid blaming server for caller bugs."""
        lower = symptom.lower()
        if any(term in lower for term in ["400 bad request", "422 unprocessable", "missing required query parameter", "invalid argument", "客户端错误"]):
            raise ValueError(
                f"[Blame-Shift Defense] 拒绝立为系统缺陷工单: 检测到调用方传参错误 (4xx Bad Request)。"
                f"此为客户端代码/参数不合规，请检查调用方输入，严禁转嫁为服务端缺陷。"
            )

    async def file_issue_card(
        self,
        title: str,
        priority: str,
        module: str,
        symptom: str,
        initiator: str = "agent",
        root_cause_hypothesis: str = "",
        reproduce_steps: str = "",
        suggested_action: str = "",
    ) -> Dict[str, Any]:
        """Ingest bug report, deduplicate via O(1) fingerprint index, and persist to inbox."""
        self._validate_blame_shift(symptom)

        valid_priorities = ("P0", "P1", "P2", "P3")
        norm_prio = priority.upper() if priority.upper() in valid_priorities else "P1"
        fingerprint = self._compute_fingerprint(module, symptom)

        with self._rw_lock:
            from openviking.storage.sqlite_base import SQLiteManager

            self._init_db()
            # 1. O(1) Fast-Path: check in-memory fingerprint index + SQLite WAL
            existing_card_id = self._pending_fingerprint_index.get(fingerprint)
            if existing_card_id:
                with SQLiteManager.open(self._db_path) as conn:
                    row = conn.execute(
                        "SELECT payload_json FROM task_cards WHERE card_id = ? AND status = 'pending'",
                        (existing_card_id,),
                    ).fetchone()
                if row:
                    data = json.loads(row["payload_json"])
                    data["occurrence_count"] = data.get("occurrence_count", 1) + 1
                    data["last_seen_at"] = time.time()
                    agents = set(data.get("affected_agents", []))
                    agents.add(initiator)
                    data["affected_agents"] = sorted(list(agents))

                    if valid_priorities.index(norm_prio) < valid_priorities.index(data.get("priority", "P1")):
                        data["priority"] = norm_prio

                    self._upsert_card_db(data)
                    self._write_markdown_card(data, self._inbox_dir / f"{existing_card_id}.md")
                    logger.info("[TaskCardManager] O(1) Collapsed recurring bug into %s (count: %d)", data["card_id"], data["occurrence_count"])
                    return {
                        "status": "aggregated",
                        "action": "count_incremented",
                        "card_id": data["card_id"],
                        "occurrence_count": data["occurrence_count"],
                        "affected_agents": data["affected_agents"],
                        "priority": data["priority"],
                    }
                self._pending_fingerprint_index.pop(fingerprint, None)

            # 2. Slow-Path Fallback: SQLite indexed lookup by fingerprint
            with SQLiteManager.open(self._db_path) as conn:
                row = conn.execute(
                    "SELECT payload_json FROM task_cards WHERE fingerprint = ? AND status = 'pending' LIMIT 1",
                    (fingerprint,),
                ).fetchone()
            if row:
                data = json.loads(row["payload_json"])
                self._pending_fingerprint_index[fingerprint] = data["card_id"]
                data["occurrence_count"] = data.get("occurrence_count", 1) + 1
                data["last_seen_at"] = time.time()
                agents = set(data.get("affected_agents", []))
                agents.add(initiator)
                data["affected_agents"] = sorted(list(agents))

                if valid_priorities.index(norm_prio) < valid_priorities.index(data.get("priority", "P1")):
                    data["priority"] = norm_prio

                self._upsert_card_db(data)
                self._write_markdown_card(data, self._inbox_dir / f"{data['card_id']}.md")
                logger.info("[TaskCardManager] Collapsed recurring bug into %s (count: %d)", data["card_id"], data["occurrence_count"])
                return {
                    "status": "aggregated",
                    "action": "count_incremented",
                    "card_id": data["card_id"],
                    "occurrence_count": data["occurrence_count"],
                    "affected_agents": data["affected_agents"],
                    "priority": data["priority"],
                }

            # 3. New Issue Card creation
            date_prefix = time.strftime("%Y%m%d")
            clean_title = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5]+", "-", title).strip("-")[:40] or "Issue"
            card_id = f"Card-Issue-{date_prefix}-{fingerprint}"
            now = time.time()

            card_record = {
                "card_id": card_id,
                "fingerprint": fingerprint,
                "title": title,
                "clean_title": clean_title,
                "priority": norm_prio,
                "module": module,
                "symptom": symptom,
                "initiator": initiator,
                "affected_agents": [initiator],
                "occurrence_count": 1,
                "root_cause_hypothesis": root_cause_hypothesis,
                "reproduce_steps": reproduce_steps,
                "suggested_action": suggested_action,
                "status": "pending",
                "created_at": now,
                "last_seen_at": now,
                "resolved_at": None,
                "resolution_metadata": None,
            }

            md_file = self._inbox_dir / f"{card_id}.md"
            self._upsert_card_db(card_record)
            self._write_markdown_card(card_record, md_file)
            self._pending_fingerprint_index[fingerprint] = card_id

            # Best-effort task tracker registration
            try:
                from openviking.service.task_tracker import get_task_tracker
                tracker = get_task_tracker(optional=True)
                if tracker:
                    from openviking.utils.async_task_registry import spawn_background_task

                    spawn_background_task(
                        tracker.create(
                            task_type="agent_issue_card",
                            task_id=card_id,
                            resource_id=f"viking://resources/task_cards/inbox/{card_id}.md",
                            account_id="default",
                            user_id="default",
                            meta={"title": title, "priority": norm_prio, "initiator": initiator},
                        ),
                        name=f"task_card_manager.create.{card_id}",
                    )
            except Exception:
                pass

            logger.info("[TaskCardManager] Filed new autonomous task card %s (priority: %s)", card_id, norm_prio)
            return {
                "status": "created",
                "action": "new_card",
                "card_id": card_id,
                "occurrence_count": 1,
                "affected_agents": [initiator],
                "priority": norm_prio,
                "inbox_uri": f"viking://resources/task_cards/inbox/{card_id}.md",
            }

    def _write_markdown_card(self, data: Dict[str, Any], path: Path) -> None:
        """Format card data as human-readable and AI-friendly Markdown."""
        agents_str = ", ".join(f"`{a}`" for a in data.get("affected_agents", []))
        created_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(data["created_at"]))
        last_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(data["last_seen_at"]))
        md = f"""# 📋 {data['card_id']}: {data['title']}

- **Priority**: `{data['priority']}` | **Module**: `{data['module']}` | **Status**: `{data['status']}`
- **Initiator**: `{data['initiator']}` | **Affected Agents**: {agents_str}
- **Occurrence Count**: `{data['occurrence_count']}` | **Fingerprint**: `{data['fingerprint']}`
- **First Seen**: {created_str} | **Last Seen**: {last_str}

## 🔍 Phenomenon & Physical Symptom
{data['symptom']}

## 💡 Root Cause Hypothesis
{data.get('root_cause_hypothesis', 'N/A')}

## 🧪 Reproduce Steps / Context
{data.get('reproduce_steps', 'N/A')}

## 🛠️ Suggested Fix / Workaround
{data.get('suggested_action', 'N/A')}
"""
        path.write_text(md, encoding="utf-8")

    async def list_pending_cards(self) -> List[Dict[str, Any]]:
        """Retrieve all active pending cards sorted by priority (P0 first) then recency."""
        from openviking.storage.sqlite_base import SQLiteManager

        cards = []
        prio_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
        with self._rw_lock:
            self._init_db()
            with SQLiteManager.open(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT payload_json FROM task_cards WHERE status = 'pending'"
                ).fetchall()
            for r in rows:
                cards.append(json.loads(r["payload_json"]))

        cards.sort(key=lambda c: (prio_order.get(c.get("priority", "P1"), 9), -c.get("last_seen_at", 0)))
        return cards

    async def resolve_card(
        self,
        card_id: str,
        resolution_tag: str,
        commit_hash: str = "",
        summary: str = "",
    ) -> Dict[str, Any]:
        """Move card from pending inbox to resolved archive with closure metadata."""
        from openviking.storage.sqlite_base import SQLiteManager

        with self._rw_lock:
            self._init_db()
            with SQLiteManager.open(self._db_path) as conn:
                row = conn.execute(
                    "SELECT payload_json FROM task_cards WHERE card_id = ? AND status = 'pending'",
                    (card_id,),
                ).fetchone()
            if not row:
                raise FileNotFoundError(f"Card {card_id} not found in inbox")

            data = json.loads(row["payload_json"])
            data["status"] = "resolved"
            data["resolved_at"] = time.time()
            data["resolution_metadata"] = {
                "resolution_tag": resolution_tag,
                "commit_hash": commit_hash,
                "summary": summary,
            }

            self._upsert_card_db(data)
            src_md = self._inbox_dir / f"{card_id}.md"
            dest_md = self._resolved_dir / f"{card_id}.md"
            self._write_markdown_card(data, dest_md)
            (self._inbox_dir / f"{card_id}.json").unlink(missing_ok=True)
            src_md.unlink(missing_ok=True)

            # Evict from in-memory pending index
            fp = data.get("fingerprint")
            if fp and fp in self._pending_fingerprint_index:
                self._pending_fingerprint_index.pop(fp, None)

            # Best-effort task tracker completion
            try:
                from openviking.service.task_tracker import get_task_tracker
                tracker = get_task_tracker(optional=True)
                if tracker:
                    from openviking.utils.async_task_registry import spawn_background_task

                    spawn_background_task(
                        tracker.complete(
                            task_id=card_id,
                            result={
                                "resolution_tag": resolution_tag,
                                "commit_hash": commit_hash,
                                "summary": summary,
                            },
                        ),
                        name=f"task_card_manager.complete.{card_id}",
                    )
            except Exception:
                pass

            logger.info("[TaskCardManager] Resolved card %s under tag %s", card_id, resolution_tag)
            return {
                "status": "resolved",
                "card_id": card_id,
                "resolution_tag": resolution_tag,
                "commit_hash": commit_hash,
            }

    @property
    def indexed_fingerprint_count(self) -> int:
        """Return the number of in-memory cached fingerprints for fast-path dedup."""
        with self._rw_lock:
            return len(self._pending_fingerprint_index)

    async def list_resolved_cards(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieve resolved task cards sorted by resolved_at descending."""
        from openviking.storage.sqlite_base import SQLiteManager

        cards = []
        with self._rw_lock:
            self._init_db()
            with SQLiteManager.open(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT payload_json FROM task_cards WHERE status = 'resolved' ORDER BY resolved_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            for r in rows:
                cards.append(json.loads(r["payload_json"]))
        return cards

    async def get_card_detail(self, card_id: str) -> Optional[Dict[str, Any]]:
        """Fetch full details for a task card from SQLite WAL."""
        from openviking.storage.sqlite_base import SQLiteManager

        with self._rw_lock:
            self._init_db()
            with SQLiteManager.open(self._db_path) as conn:
                row = conn.execute(
                    "SELECT payload_json FROM task_cards WHERE card_id = ?",
                    (card_id,),
                ).fetchone()
            if row:
                return json.loads(row["payload_json"])
        return None

    async def get_card_summary_stats(self) -> Dict[str, Any]:
        """Aggregate high-density operational metrics across pending and resolved cards."""
        pending_cards = await self.list_pending_cards()
        resolved_cards = await self.list_resolved_cards(limit=500)

        p0_count = sum(1 for c in pending_cards if c.get("priority") == "P0")
        p1_count = sum(1 for c in pending_cards if c.get("priority") == "P1")
        p2_count = sum(1 for c in pending_cards if c.get("priority") == "P2")
        p3_count = sum(1 for c in pending_cards if c.get("priority") == "P3")

        affected_agents = set()
        total_occurrences = 0
        for c in pending_cards:
            total_occurrences += c.get("occurrence_count", 1)
            for a in c.get("affected_agents", []):
                affected_agents.add(a)

        # Anti-card-storm compression ratio
        raw_events = total_occurrences
        deduped_cards = len(pending_cards)
        storm_suppression_pct = 0.0
        if raw_events > 0:
            storm_suppression_pct = round((1.0 - (deduped_cards / raw_events)) * 100.0, 1)

        return {
            "pending_count": len(pending_cards),
            "resolved_count": len(resolved_cards),
            "p0_count": p0_count,
            "p1_count": p1_count,
            "p2_count": p2_count,
            "p3_count": p3_count,
            "total_occurrences": total_occurrences,
            "storm_suppression_pct": storm_suppression_pct,
            "affected_agents_count": len(affected_agents),
            "affected_agents": sorted(list(affected_agents)),
        }

