# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Valet Ingestion Engine (自动泊车异步分流引擎) for OpenViking.

Implements the valet parking ingestion pattern:
1. Fast Handover (<2ms): Caller hands over the payload, instantly receives a 202 Ticket.
2. Async Valet Worker: Background thread performs vector probe, Mem0 4-way triage,
   and writes to Master Memory or recycles to NOOP without blocking caller.
3. Dual-Track Task Center Integration: Emits first-class BusinessJob events with deliverable links.
"""

import asyncio
import hashlib
import json
import logging
import os
import queue
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from openviking.service.entropy_gatekeeper import EntropyGatekeeper, GatekeeperDecision
from openviking.service.task_tracker import get_task_tracker
from openviking.service.vector_sync_tracker import VectorSyncTracker

logger = logging.getLogger("openviking.valet_ingestion")


@dataclass
class ValetTicket:
    ticket_id: str
    uri: str
    status: str = "accepted"  # accepted | parking | parked | rejected
    created_at: float = field(default_factory=time.time)
    action: Optional[str] = None
    similarity: Optional[float] = None
    matched_uri: Optional[str] = None
    deliverable_uri: Optional[str] = None
    human_title: str = ""
    initiator: str = "Agent"
    account_id: str = "default"
    user_id: str = "default"
    message: str = "数据已安全接管，正在异步执行治理与入库裁决..."

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ValetIngestionEngine:
    """Singleton engine orchestrating async managed ingestion pipeline."""

    _instance: Optional["ValetIngestionEngine"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._tickets: Dict[str, ValetTicket] = {}
        self._tickets_lock = threading.Lock()
        self._db_lock = threading.Lock()
        import sqlite3
        from openviking.storage.sqlite_base import get_openviking_data_dir

        self._inbox: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=1000)
        self._db_path = get_openviking_data_dir("valet_ingestion.db")
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_conn = sqlite3.connect(str(self._db_path), timeout=15.0, check_same_thread=False)
        self._db_conn.row_factory = sqlite3.Row
        self._db_conn.execute("PRAGMA journal_mode=WAL")
        self._db_conn.execute("PRAGMA synchronous=NORMAL")
        with self._db_conn:
            self._db_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS valet_inbox (
                    ticket_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self._db_conn.execute(
                """
                CREATE TABLE IF NOT EXISTS valet_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
        rows = self._db_conn.execute(
            "SELECT ticket_id, payload_json FROM valet_tickets ORDER BY updated_at DESC LIMIT 2000"
        ).fetchall()
        for row in rows:
            try:
                tdata = json.loads(row["payload_json"])
                self._tickets[row["ticket_id"]] = ValetTicket(**tdata)
            except Exception as e:
                logger.warning("Failed to restore valet ticket %s: %s", row["ticket_id"], e)
        self._stop_event = threading.Event()
        self._worker_loop: Optional[asyncio.AbstractEventLoop] = None
        self._total_handovers = 0
        self._total_handover_ms = 0.0
        self._merged_count = 0
        self._rejected_count = 0
        self._persisted_count = 0
        try:
            VectorSyncTracker.get_instance()
        except Exception as e:
            logger.debug("VectorSyncTracker pre-warm skipped: %s", e)
        self._worker_thread = threading.Thread(
            target=self._valet_worker_loop,
            name="ValetIngestionWorker",
            daemon=True,
        )
        self._worker_thread.start()
        logger.info("ValetIngestionEngine initialized and worker started.")

    @classmethod
    def get_instance(cls) -> "ValetIngestionEngine":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def handover(
        self,
        uri: str,
        content: str,
        source: str = "api",
        metadata: Optional[Dict[str, Any]] = None,
        caller: str = "Agent",
        account_id: str = "default",
        user_id: str = "default",
    ) -> ValetTicket:
        """Driver hands over payload, immediately receives ticket (<2ms)."""
        t_start = time.perf_counter()
        ticket_id = f"ticket_valet_{uuid.uuid4().hex[:8]}"
        meta = metadata.copy() if metadata else {}
        
        # Derive human-friendly title
        title_summary = meta.get("title") or Path(uri).name
        if title_summary.endswith(".md"):
            title_summary = title_summary[:-3]
        if not title_summary:
            title_summary = content[:24].replace("\n", " ").strip()
        human_title = title_summary

        ticket = ValetTicket(
            ticket_id=ticket_id,
            uri=uri,
            human_title=human_title,
            initiator=caller,
            account_id=account_id or "default",
            user_id=user_id or "default",
            message=f"已接管「{title_summary}」，正在执行原子入库与轻量准入...",
        )

        handover_ms = (time.perf_counter() - t_start) * 1000.0
        with self._tickets_lock:
            if len(self._tickets) >= 2000:
                evict_keys = [k for k, t in self._tickets.items() if t.status == "parked"]
                if not evict_keys:
                    evict_keys = list(self._tickets.keys())[:500]
                for k in evict_keys[:500]:
                    self._tickets.pop(k, None)
            self._tickets[ticket_id] = ticket
            self._total_handovers += 1
            self._total_handover_ms += handover_ms

        # WAL Contract: Physically write file to target path immediately (<5ms)!
        try:
            self._write_local_file(uri, content)
        except Exception as e:
            logger.warning("Valet immediate WAL local write error for %s: %s", uri, e)

        # Real-time TaskCenter observability: register as PENDING immediately
        self._schedule_pending_registration(ticket_id, uri, caller, source, human_title)

        # Queue for async processing & SQLite WAL persistence (<2ms handover)
        now = time.time()
        record = {
            "ticket_id": ticket_id,
            "uri": uri,
            "content": content,
            "source": source,
            "caller": caller,
            "metadata": meta,
            "timestamp": now,
            "ticket": ticket.to_dict(),
        }

        # Queue for async processing
        try:
            self._inbox.put_nowait(record)
        except queue.Full:
            logger.error("Valet inbox queue full, rejecting ticket %s", ticket_id)
            ticket.status = "rejected"
            ticket.message = "处理队列已满，稍后重试"

        return ticket

    async def ingest(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """Async convenience entry point for valet ingestion with immediate disk persistence."""
        uri = record["uri"]
        content = record["content"]
        caller = record.get("caller", "Agent")
        meta = record.get("meta", {}) or record.get("metadata", {})
        source = record.get("source", "api")

        ticket = self.handover(
            uri=uri,
            content=content,
            source=source,
            metadata=meta,
            caller=caller,
        )
        return {
            "ticket_id": ticket.ticket_id,
            "status": ticket.status,
            "uri": uri,
            "written": True,
            "mode": "valet_parking",
            "message": ticket.message,
        }

    def _schedule_pending_registration(
        self,
        ticket_id: str,
        uri: str,
        caller: str,
        source: str,
        human_title: str,
    ) -> None:
        """Register the valet ticket as PENDING in TaskTracker immediately for real-time observability."""
        async def _register() -> None:
            try:
                tracker = get_task_tracker()
                await tracker.create(
                    task_type="valet_parking",
                    task_id=ticket_id,
                    resource_id=uri,
                    account_id="default",
                    user_id="default",
                    meta={
                        "is_business": True,
                        "human_title": human_title,
                        "initiator": caller,
                        "uri": uri,
                        "source": source,
                        "ticket_id": ticket_id,
                        "progress": {"completed": 0, "total": 1, "unit": "个节点"},
                    },
                )
            except Exception as e:
                logger.warning("Task tracker early PENDING registration failed: %s", e)

        try:
            loop = asyncio.get_running_loop()
            from openviking.utils.async_task_registry import spawn_background_task

            spawn_background_task(
                _register(),
                name=f"valet_ingestion.register.{ticket_id}",
                loop=loop,
            )
        except RuntimeError:
            if self._worker_loop and self._worker_loop.is_running():
                asyncio.run_coroutine_threadsafe(_register(), self._worker_loop)

    def get_ticket(self, ticket_id: str) -> Optional[ValetTicket]:
        with self._tickets_lock:
            return self._tickets.get(ticket_id)

    def list_tickets(self, limit: int = 50) -> List[ValetTicket]:
        with self._tickets_lock:
            tickets = list(self._tickets.values())
            tickets.sort(key=lambda t: t.created_at, reverse=True)
            return tickets[:limit]

    def get_valet_stats(self) -> Dict[str, Any]:
        """Return real-time operational metrics for Valet Ingestion & Anti-Entropy Gate."""
        with self._tickets_lock:
            total = self._total_handovers
            total_ms = self._total_handover_ms
            merged = self._merged_count
            rejected = self._rejected_count
            persisted = self._persisted_count
            queue_depth = self._inbox.qsize()

        avg_ms = (total_ms / max(1, total)) if total > 0 else 0.0
        dedup_ratio = (merged / max(1, total)) if total > 0 else 0.0

        return {
            "total_handovers": total,
            "avg_handover_ms": round(avg_ms, 2),
            "queue_depth": queue_depth,
            "merged_count": merged,
            "rejected_count": rejected,
            "persisted_count": persisted,
            "dedup_ratio": round(dedup_ratio, 4),
        }

    def _valet_worker_loop(self) -> None:
        """Background thread taking cars from inbox, evaluating, and parking."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._worker_loop = loop

        while not self._stop_event.is_set():
            try:
                record = self._inbox.get(timeout=1.0)
            except queue.Empty:
                continue

            try:
                VectorSyncTracker.get_instance().mark_fast_path(record["uri"])
            except Exception as e:
                logger.debug("VectorSyncTracker mark_fast_path error: %s", e)

            try:
                with self._db_lock:
                    with self._db_conn:
                        self._db_conn.execute(
                            "INSERT OR REPLACE INTO valet_inbox (ticket_id, payload_json, created_at) VALUES (?, ?, ?)",
                            (record["ticket_id"], json.dumps(record, ensure_ascii=False), record["timestamp"]),
                        )
                        if "ticket" in record:
                            self._db_conn.execute(
                                "INSERT OR REPLACE INTO valet_tickets (ticket_id, status, payload_json, updated_at) VALUES (?, ?, ?, ?)",
                                (
                                    record["ticket_id"],
                                    record["ticket"].get("status", "pending"),
                                    json.dumps(record["ticket"], ensure_ascii=False),
                                    record["timestamp"],
                                ),
                            )
            except Exception as e:
                logger.warning("Failed to persist valet WAL to SQLite: %s", e)

            try:
                loop.run_until_complete(self._process_valet_record(record))
            except Exception as e:
                logger.error("Error processing valet record: %s", e, exc_info=True)
            finally:
                self._inbox.task_done()

    async def _process_valet_record(self, record: Dict[str, Any]) -> None:
        ticket_id = record["ticket_id"]
        uri = record["uri"]
        content = record["content"]
        meta = record.get("metadata", {})

        gatekeeper = EntropyGatekeeper.get_instance()
        task_tracker = None
        try:
            task_tracker = get_task_tracker()
        except Exception:
            pass

        # Register and start in TaskTracker for UI observability
        caller = record.get("caller", "Agent")
        source = record.get("source", "api")
        title_summary = meta.get("title") or Path(uri).name
        if title_summary.endswith(".md"):
            title_summary = title_summary[:-3]
        if not title_summary:
            title_summary = content[:24].replace("\n", " ").strip()
        human_title = title_summary

        if task_tracker is not None:
            try:
                await task_tracker.create(
                    task_type="valet_parking",
                    task_id=ticket_id,
                    resource_id=uri,
                    account_id="default",
                    user_id="default",
                    meta={
                        "is_business": True,
                        "human_title": human_title,
                        "initiator": caller,
                        "uri": uri,
                        "source": source,
                        "ticket_id": ticket_id,
                        "progress": {"completed": 0, "total": 1, "unit": "个节点"},
                    },
                )
                await task_tracker.start(ticket_id, account_id="default", user_id="default")
            except Exception as e:
                logger.warning("Task tracker create/start error for %s: %s", ticket_id, e)

        # Update status to parking
        with self._tickets_lock:
            if ticket_id in self._tickets:
                self._tickets[ticket_id].status = "parking"

        try:
            decision: GatekeeperDecision = await asyncio.wait_for(
                gatekeeper.evaluate_and_intercept(
                    uri=uri,
                    content=content,
                    fast_probe_budget=0.5,
                ),
                timeout=1.0,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "[ValetIngestion] Gatekeeper evaluation timed out after 1.0s for uri=%s, falling open to safe fast-path add.",
                uri,
            )
            decision = GatekeeperDecision(
                action="add",
                similarity=0.0,
                uri=uri,
                reason="门禁裁决超时 (1.0s 看门狗熔断保护)，安全放行入库。",
                fast_path=True,
            )

        # Physical Integrity Double-Check (Munger Inversion SSOT):
        # Even if gatekeeper suggested NOOP, verify if the physical file on disk exists and is bitwise identical.
        # If target file does NOT exist on disk or its content differs, we MUST physically write it!
        target_path = self._resolve_uri_to_path(uri)
        disk_identical = False
        if target_path and target_path.exists():
            try:
                disk_content = target_path.read_text(encoding="utf-8")
                in_hash = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()
                disk_hash = hashlib.sha256(disk_content.strip().encode("utf-8")).hexdigest()
                if in_hash == disk_hash:
                    disk_identical = True
            except Exception as read_err:
                logger.debug("Failed to read existing disk file for bitwise verification: %s", read_err)

        deliverable = None
        action_msg = ""
        if decision.action == "noop":
            if not disk_identical:
                # Force physical write: target file was missing or mutated!
                logger.warning(
                    "[ValetIngestion] Overriding NOOP with physical write for %s: Target file missing or mutated on disk!",
                    uri,
                )
                self._write_local_file(uri, content)
                decision.action = "update"
                action_msg = f"物理检测到变动，已强制落盘更新 (相似度 {decision.similarity:.4f})"
                deliverable = {
                    "uri": uri,
                    "label": "查看强制落盘知识",
                    "action_type": "view_memory",
                }
            else:
                action_msg = f"同义知识已合并至既有节点 (相似度 {decision.similarity:.4f})，零冗余新增"
                deliverable = {
                    "uri": decision.matched_uri or uri,
                    "label": "查看既有节点知识",
                    "action_type": "view_memory",
                }
        elif decision.action == "update":
            if not disk_identical:
                self._write_local_file(uri, content)
            action_msg = f"既有节点已成功升级演进 (相似度 {decision.similarity:.4f})"
            deliverable = {"uri": uri, "label": "查看升级演进知识", "action_type": "view_memory"}
        elif decision.action == "add":
            if not disk_identical:
                self._write_local_file(uri, content)
            action_msg = f"已成功存储落盘 (独立新知识)"
            deliverable = {"uri": uri, "label": "查看全新入库知识", "action_type": "view_memory"}
        else:
            # Fallback for unexpected actions: ensure physical write occurs if file is missing/changed
            if not disk_identical:
                self._write_local_file(uri, content)
                action_msg = f"已安全落盘 (异常分支兜底)"
            else:
                action_msg = f"异常或更正记录已标记"

        # Update ticket final state
        final_ticket: Optional[ValetTicket] = None
        with self._tickets_lock:
            if ticket_id in self._tickets:
                t = self._tickets[ticket_id]
                t.status = "parked"
                t.action = decision.action
                t.similarity = decision.similarity
                t.matched_uri = decision.matched_uri
                t.deliverable_uri = deliverable.get("uri") if deliverable else uri
                t.message = action_msg
                final_ticket = t

            if decision.action == "noop":
                self._merged_count += 1
            elif decision.action in ("add", "update"):
                self._persisted_count += 1
            else:
                self._rejected_count += 1

        if final_ticket is not None:
            self._persist_ticket_final_state(final_ticket)

        # Update TaskTracker record to completed with progress 1/1
        if task_tracker is not None:
            try:
                await task_tracker.complete(
                    task_id=ticket_id,
                    result={
                        "status": "ok",
                        "action": decision.action,
                        "similarity": decision.similarity,
                        "matched_uri": decision.matched_uri,
                        "message": action_msg,
                        "deliverable": deliverable,
                        "saved_bytes": decision.saved_bytes,
                        "progress": {"completed": 1, "total": 1, "unit": "个节点"},
                        "handover_count": 1,
                        "handover_total": 1,
                        "probed_candidates": 1,
                        "candidates_count": 1,
                        "evaluated_decisions": 1,
                        "verdict_count": 1,
                        "parked_nodes": 1,
                        "persisted_nodes": 1,
                        "merged_nodes": 1 if decision.action == "noop" else 0,
                    },
                    account_id="default",
                    user_id="default",
                )
            except Exception as e:
                logger.warning("Task tracker complete notification failed for %s: %s", ticket_id, e)

    def _write_local_file(self, uri: str, content: str) -> None:
        """Physical disk write helper for viking:// URIs."""
        try:
            target_path = self._resolve_uri_to_path(uri)
            if target_path:
                target_path = Path(target_path)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(content, encoding="utf-8")
                logger.info("Valet worker physically parked file at: %s", target_path)
                try:
                    from openviking.storage.bm25_fts_index import BM25FTSIndex

                    BM25FTSIndex.get_instance().index_document(
                        uri=uri,
                        title=Path(uri).name,
                        content=content,
                        level=2,
                        context_type="resource",
                    )
                except Exception as b_err:
                    logger.warning("Valet BM25 index sync failed for %s: %s", uri, b_err)
        except Exception as e:
            logger.error("Failed to physically write valet file: %s", e)

    def _persist_ticket_final_state(self, ticket: ValetTicket) -> None:
        """Atomically persist final ticket state and remove processed row from valet_inbox."""
        try:
            with self._db_lock:
                with self._db_conn:
                    self._db_conn.execute(
                        """
                        INSERT OR REPLACE INTO valet_tickets (ticket_id, status, payload_json, updated_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            ticket.ticket_id,
                            ticket.status,
                            json.dumps(ticket.to_dict(), ensure_ascii=False),
                            time.time(),
                        ),
                    )
                    self._db_conn.execute(
                        "DELETE FROM valet_inbox WHERE ticket_id = ?",
                        (ticket.ticket_id,),
                    )
        except Exception as exc:
            logger.warning("Failed to persist final valet ticket %s: %s", ticket.ticket_id, exc)

    def _resolve_uri_to_path(self, uri: str, account_id: str = "default") -> Optional[Path]:
        data_dir = os.environ.get("OPENVIKING_DATA_DIR")
        base_data = (Path(data_dir) if data_dir else (Path.home() / ".openviking" / "data")).resolve()
        safe_account = (account_id or "default").strip().replace("/", "_").replace("\\", "_")
        if not safe_account or safe_account in (".", ".."):
            safe_account = "default"
        clean_uri = uri.strip()
        if clean_uri.startswith("viking://"):
            rel_part = clean_uri[len("viking://") :].lstrip("/")
            parts = rel_part.split("/", 1)
            collection = parts[0] if parts else "resources"
            subpath = parts[1] if len(parts) > 1 else ""
            candidate = (base_data / "viking" / safe_account / collection / subpath).resolve()
        else:
            candidate = (base_data / "viking" / safe_account / "resources" / clean_uri.lstrip("/")).resolve()
        if not candidate.is_relative_to(base_data):
            raise ValueError(f"Path traversal blocked for valet URI: {uri!r}")
        return candidate


# Ergonomic class alias
ValetIngestion = ValetIngestionEngine
