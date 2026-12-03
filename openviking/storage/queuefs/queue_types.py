# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Queue types, status models, and abstract base classes for QueueFS.
Decoupled to respect single-file size limits and maintain high cohesion.
"""

import abc
import collections
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
from uuid import uuid4


@dataclass
class QueueError:
    """Error record for failed queue processing."""

    timestamp: datetime
    message: str
    data: Optional[Dict[str, Any]] = None
    retried: bool = False
    retry_count: int = 0


@dataclass
class DLQEntry:
    """Dead-Letter Queue entry for auditing and self-healing replay."""

    id: str
    queue: str
    timestamp: str
    error: str
    data: Optional[Dict[str, Any]] = None
    retryable: bool = False
    retried: bool = False
    retry_count: int = 0


@dataclass
class QueueStatus:
    """Queue status representation with active health indicators."""

    pending: int = 0
    in_progress: int = 0
    processed: int = 0
    requeue_count: int = 0
    error_count: int = 0
    errors: List[QueueError] = field(default_factory=list)
    recent_error_rate: float = 0.0
    is_healthy: bool = True
    has_active_errors: bool = False

    @property
    def has_errors(self) -> bool:
        """Active error status aligned with first principles.

        Returns True only if the queue suffers from an active or critical error condition.
        Completed queues with minor historical transient errors (e.g. 5 errors in 5192 tasks)
        do not latch into an error state.
        """
        return self.has_active_errors

    @property
    def is_complete(self) -> bool:
        """Check if queue has drained all pending and in-progress work."""
        return self.pending == 0 and self.in_progress == 0


def evaluate_queue_health(
    in_progress: int,
    processed: int,
    error_count: int,
    recent_outcomes: Sequence[bool],
    pending: int = 0,
) -> Tuple[bool, bool, float]:
    """Evaluate queue health from first principles.

    Returns:
        tuple[is_healthy: bool, has_active_errors: bool, recent_error_rate: float]
    """
    total_finished = processed + error_count
    is_active = (pending > 0 or in_progress > 0)

    if is_active:
        if len(recent_outcomes) >= 5:
            recent_failures = sum(1 for ok in recent_outcomes if not ok)
            recent_rate = recent_failures / len(recent_outcomes)
            active_errors = recent_rate > 0.20
        elif processed == 0 and error_count >= 3:
            active_errors = True
            recent_rate = 1.0
        else:
            active_errors = False
            recent_rate = 0.0
    else:
        recent_rate = 0.0
        if total_finished == 0:
            active_errors = False
        elif processed == 0 and error_count > 0:
            active_errors = True
        else:
            active_errors = (error_count / total_finished) > 0.10

    return not active_errors, active_errors, recent_rate


class DLQStore:
    """SQLite-backed dead-letter queue storage delegated to DLQManager."""

    def __init__(
        self,
        queue_name: str,
        max_items: int = 1000,
        dlq_manager: Optional[Any] = None,
    ):
        self.queue_name = queue_name
        self.max_items = max_items
        self._dlq_manager = dlq_manager

    def _manager(self):
        if self._dlq_manager is not None:
            return self._dlq_manager
        from openviking.storage.queuefs.dlq_manager import DLQManager
        return DLQManager.get_instance()

    @staticmethod
    def _row_to_entry(row: Dict[str, Any]) -> Dict[str, Any]:
        payload = row.get("payload")
        has_data = isinstance(payload, dict) and len(payload) > 0
        ts = row.get("created_at")
        ts_iso = datetime.fromtimestamp(float(ts)).isoformat() if isinstance(ts, (int, float)) else str(ts or "")
        note = str(row.get("resolution_note") or "")
        new_msg_id = note.split("retried:", 1)[1] if note.startswith("retried:") else None
        entry: Dict[str, Any] = {
            "id": row.get("msg_id") or str(row.get("id")),
            "queue": row.get("queue_name"),
            "timestamp": ts_iso,
            "error": row.get("error_message", ""),
            "data": payload if has_data else None,
            "retryable": has_data,
            "retried": int(row.get("resolved") or 0) != 0,
            "retry_count": int(row.get("retry_count") or 0),
        }
        if new_msg_id:
            entry["new_msg_id"] = new_msg_id
        return entry

    def record(self, error_msg: str, data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        msg_id = f"dlq_{uuid4().hex[:12]}"
        uri = data.get("uri") if isinstance(data, dict) else None
        account_id = data.get("account_id") if isinstance(data, dict) else None
        self._manager().record_dead_letter(
            queue_name=self.queue_name,
            msg_id=msg_id,
            payload=data or {},
            error_type="QUEUE_PROCESSING_ERROR",
            error_message=error_msg,
            uri=uri,
            account_id=account_id,
        )
        return {
            "id": msg_id,
            "queue": self.queue_name,
            "timestamp": datetime.now().isoformat(),
            "error": error_msg,
            "data": data,
            "retryable": data is not None,
            "retried": False,
            "retry_count": 0,
        }

    def get_entries(self, include_retried: bool = False, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self._manager().list_dead_letters(
            queue_name=self.queue_name,
            resolved=None if include_retried else 0,
            limit=max(1, limit),
        )
        # list_dead_letters returns DESC; reverse to preserve chronological append order
        return [self._row_to_entry(r) for r in reversed(rows)]

    def get_retry_candidates(
        self,
        entry_ids: Optional[List[str]] = None,
        max_items: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        fetch_limit = self.max_items if entry_ids is not None else (max_items or self.max_items)
        rows = self._manager().list_dead_letters(
            queue_name=self.queue_name,
            resolved=0,
            limit=max(1, fetch_limit),
        )
        candidates: List[Dict[str, Any]] = []
        for r in reversed(rows):
            entry = self._row_to_entry(r)
            if not entry.get("retryable", False):
                continue
            if entry_ids is not None and entry.get("id") not in entry_ids:
                continue
            candidates.append(entry)
            if max_items is not None and max_items > 0 and len(candidates) >= max_items:
                break
        return candidates

    def mark_retried(self, entry_id: str, new_msg_id: str) -> None:
        self._manager().mark_retried_by_msg_id(self.queue_name, entry_id, new_msg_id)

    def clear(self) -> int:
        return self._manager().clear_queue(self.queue_name)


class EnqueueHookBase(abc.ABC):
    """Enqueue hook base class."""

    @abc.abstractmethod
    async def on_enqueue(self, data: Union[str, Dict[str, Any]]) -> Union[str, Dict[str, Any]]:
        """Called before message enqueue."""
        return data


class DequeueHandlerBase(abc.ABC):
    """Dequeue handler base class with callback reporting."""

    _success_callback: Optional[Callable[[], None]] = None
    _requeue_callback: Optional[Callable[[], None]] = None
    _error_callback: Optional[Callable[[str, Optional[Dict[str, Any]]], None]] = None

    def set_callbacks(
        self,
        on_success: Callable[[], None],
        on_requeue: Callable[[], None],
        on_error: Callable[[str, Optional[Dict[str, Any]]], None],
    ) -> None:
        self._success_callback = on_success
        self._requeue_callback = on_requeue
        self._error_callback = on_error

    def report_success(self) -> None:
        if self._success_callback:
            self._success_callback()

    def report_requeue(self) -> None:
        if self._requeue_callback:
            self._requeue_callback()

    def report_error(self, error_msg: str, data: Optional[Dict[str, Any]] = None) -> None:
        if self._error_callback:
            self._error_callback(error_msg, data)

    async def on_cancelled(self, data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        self.report_success()
        return None

    @abc.abstractmethod
    async def on_dequeue(self, data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not data:
            return None
        return data
