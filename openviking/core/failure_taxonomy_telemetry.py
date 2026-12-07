# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Failure Taxonomy & Whitelist Preservation Telemetry (Card-Observability-FailureTaxonomy-WhitelistSensor / v1.5.11)

Provides real-time, thread-safe telemetry and live interactive probe for:
1. Three-tier Failure Taxonomy:
   - Transient (Rate limit / 429 / 503 / Timeout -> exponential backoff)
   - Deterministic (400 / 404 / schema error -> anti-loop barrier & reflection)
   - Fatal (Permission / sandbox escape / OOM -> immediate halt)
2. Anti-Loop Barrier & Retry Budget Monitoring:
   - Tracks unique parameter fingerprints blocked from infinite repetition
   - Tracks retry budget consumption per tool
3. Abstract Workspace (AFS) Compression Whitelist Sensor:
   - Tracks TaskPlan, SubAgentTracker, and AuthGrants protected from lossy compaction
   - Real-time token preservation estimation and 100% fidelity invariants
"""

from dataclasses import asdict, dataclass, field
import json
import threading
import time
from typing import Any, Dict, List, Optional

from openviking.utils.token_estimation import estimate_text_tokens

from openviking.core.failure_classifier import (
    ClassificationDecision,
    FailureCategory,
    FailureClassifier,
)
from openviking.core.spec_driven_fs import (
    CompressionWhitelist,
    ProtectedPayload,
    WhitelistType,
)
from openviking.telemetry.kv_state_store import (
    clear_kv_state,
    load_kv_state,
    resolve_default_kv_db_path,
    save_kv_state,
)


@dataclass
class FailureTaxonomySnapshot:
    """Strongly typed telemetry snapshot for failure taxonomy and whitelist sensor."""
    # 1. 失败三分法画像 (Failure Taxonomy Profile)
    transient_count: int = 0
    deterministic_count: int = 0
    fatal_count: int = 0
    total_failures: int = 0

    # 2. 重试预算与防死循环门锁 (Retry Budget & Anti-Loop Barrier)
    blocked_fingerprints_count: int = 0
    transient_retries_used: int = 0
    max_transient_retries: int = 3
    anti_loop_interceptions: int = 0

    # 3. 免压缩白名单保真度 (Whitelist Preservation Sensor)
    whitelist_items_count: int = 0
    whitelist_by_type: Dict[str, int] = field(default_factory=dict)
    whitelist_preservation_rate: Optional[float] = None
    estimated_tokens_saved: int = 0

    # 4. 实时事件流与审计 (Audit Events)
    recent_events: List[Dict[str, Any]] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    status: str = "healthy"


class FailureTaxonomyTelemetry:
    """Thread-safe singleton collector for Failure Taxonomy and Whitelist Sensor."""

    _instance: Optional["FailureTaxonomyTelemetry"] = None
    _lock = threading.Lock()
    _KV_NS = "failure_taxonomy_telemetry"

    def __new__(cls) -> "FailureTaxonomyTelemetry":
        cur_db = resolve_default_kv_db_path()
        with cls._lock:
            if cls._instance is None or getattr(cls._instance, "_db_path", None) != cur_db:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._data_lock = threading.Lock()
        self._db_path = resolve_default_kv_db_path()
        self._classifier = FailureClassifier(max_transient_retries=3, base_backoff_sec=0.1)
        self._whitelist = CompressionWhitelist()

        self._transient_count = 0
        self._deterministic_count = 0
        self._fatal_count = 0
        self._anti_loop_interceptions = 0
        self._transient_retries_used = 0
        self._estimated_tokens_saved = 0

        self._recent_events: List[Dict[str, Any]] = []
        self._load_persisted_state()
        self._initialized = True

    def _load_persisted_state(self) -> None:
        saved = load_kv_state(self._KV_NS, db_path=self._db_path)
        if not saved:
            return
        self._transient_count = int(saved.get("transient_count", 0))
        self._deterministic_count = int(saved.get("deterministic_count", 0))
        self._fatal_count = int(saved.get("fatal_count", 0))
        self._anti_loop_interceptions = int(saved.get("anti_loop_interceptions", 0))
        self._transient_retries_used = int(saved.get("transient_retries_used", 0))
        self._estimated_tokens_saved = int(saved.get("estimated_tokens_saved", 0))
        events = saved.get("recent_events", [])
        if isinstance(events, list):
            self._recent_events = events[-20:]

    def _persist_locked(self) -> None:
        save_kv_state(
            self._KV_NS,
            {
                "transient_count": self._transient_count,
                "deterministic_count": self._deterministic_count,
                "fatal_count": self._fatal_count,
                "anti_loop_interceptions": self._anti_loop_interceptions,
                "transient_retries_used": self._transient_retries_used,
                "estimated_tokens_saved": self._estimated_tokens_saved,
                "recent_events": self._recent_events[-20:],
            },
            db_path=self._db_path,
        )

    @classmethod
    def get_instance(cls) -> "FailureTaxonomyTelemetry":
        return cls()

    @classmethod
    def reset_instance(cls) -> None:
        with cls._lock:
            cls._instance = None

    def record_evaluation(
        self,
        category: FailureCategory,
        tool_name: str,
        reason: str,
        blocked: bool = False,
    ) -> None:
        """Record a failure classification evaluation."""
        with self._data_lock:
            if category == FailureCategory.TRANSIENT:
                self._transient_count += 1
                self._transient_retries_used += 1
            elif category == FailureCategory.DETERMINISTIC:
                self._deterministic_count += 1
            elif category == FailureCategory.FATAL:
                self._fatal_count += 1

            if blocked:
                self._anti_loop_interceptions += 1

            self._append_event({
                "type": "evaluation",
                "category": category.value,
                "tool_name": tool_name,
                "reason": reason,
                "blocked": blocked,
                "timestamp": time.time(),
            })

    def record_anti_loop_interception(self, tool_name: str) -> None:
        """Record an explicit Anti-Loop Barrier block event."""
        with self._data_lock:
            self._anti_loop_interceptions += 1
            self._append_event({
                "type": "anti_loop_block",
                "category": FailureCategory.DETERMINISTIC.value,
                "tool_name": tool_name,
                "reason": "Duplicate failing call physically blocked by Anti-Loop Barrier.",
                "blocked": True,
                "timestamp": time.time(),
            })

    def record_whitelist_registration(
        self,
        whitelist_type: WhitelistType,
        payload_id: str,
        token_estimate: int = 400,
    ) -> None:
        """Record registration of a protected whitelist payload."""
        with self._data_lock:
            self._estimated_tokens_saved += token_estimate
            self._append_event({
                "type": "whitelist_registered",
                "whitelist_type": whitelist_type.value,
                "payload_id": payload_id,
                "reason": f"Payload '{payload_id}' exempted from context compaction.",
                "timestamp": time.time(),
            })

    def _append_event(self, event: Dict[str, Any]) -> None:
        self._recent_events.append(event)
        if len(self._recent_events) > 20:
            self._recent_events.pop(0)
        self._persist_locked()

    def get_snapshot(self) -> FailureTaxonomySnapshot:
        """Retrieve the current telemetry snapshot."""
        with self._data_lock:
            total_failures = self._transient_count + self._deterministic_count + self._fatal_count
            blocked_fps = len(self._classifier._blocked_fingerprints)

            # Whitelist counts by type (via public list_by_type API)
            task_plan_items = self._whitelist.list_by_type(WhitelistType.TASK_PLAN)
            subagent_items = self._whitelist.list_by_type(WhitelistType.SUBAGENT_TRACKER)
            auth_grant_items = self._whitelist.list_by_type(WhitelistType.AUTH_GRANTS)
            type_counts = {
                WhitelistType.TASK_PLAN.value: len(task_plan_items),
                WhitelistType.SUBAGENT_TRACKER.value: len(subagent_items),
                WhitelistType.AUTH_GRANTS.value: len(auth_grant_items),
            }
            all_items = [*task_plan_items, *subagent_items, *auth_grant_items]
            total_whitelisted = len(all_items)

            if total_whitelisted > 0:
                protected_count = sum(1 for it in all_items if getattr(it, "is_protected", True))
                preservation_rate: Optional[float] = round((protected_count / total_whitelisted) * 100.0, 2)
            else:
                preservation_rate = None

            return FailureTaxonomySnapshot(
                transient_count=self._transient_count,
                deterministic_count=self._deterministic_count,
                fatal_count=self._fatal_count,
                total_failures=total_failures,
                blocked_fingerprints_count=blocked_fps,
                transient_retries_used=self._transient_retries_used,
                max_transient_retries=self._classifier.max_transient_retries,
                anti_loop_interceptions=self._anti_loop_interceptions,
                whitelist_items_count=total_whitelisted,
                whitelist_by_type=type_counts,
                whitelist_preservation_rate=preservation_rate,
                estimated_tokens_saved=self._estimated_tokens_saved,
                recent_events=list(reversed(self._recent_events)),
                timestamp=time.time(),
                status="healthy",
            )

    def execute_probe(
        self,
        action: str,
        tool_name: str = "example_tool",
        error_msg: Optional[str] = None,
        whitelist_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute an interactive verification probe.
        Simulates transient, deterministic, fatal, or whitelist actions safely in an isolated sandbox
        without polluting production failure taxonomy counters.
        """
        with self._data_lock:
            if action == "simulate_transient":
                err = error_msg or "HTTP 429 Too Many Requests (Rate limit exceeded)"
                sandbox_clf = FailureClassifier(max_transient_retries=self._classifier.max_transient_retries)
                decision = sandbox_clf.evaluate(tool_name, {"query": "probe_transient"}, err)
                return {
                    "action": action,
                    "category": decision.category.value,
                    "can_retry": decision.can_retry,
                    "backoff_sec": decision.backoff_sec,
                    "reason": decision.reason,
                    "reflection_prompt": decision.reflection_prompt,
                    "production_isolated": True,
                }

            elif action == "simulate_deterministic":
                err = error_msg or "ValidationError: Missing required parameter 'tenant_id'"
                sandbox_clf = FailureClassifier(max_transient_retries=self._classifier.max_transient_retries)
                decision = sandbox_clf.evaluate(tool_name, {"arg": "bad_param"}, err)
                return {
                    "action": action,
                    "category": decision.category.value,
                    "can_retry": decision.can_retry,
                    "blocked_by_barrier": True,
                    "reason": decision.reason,
                    "reflection_prompt": decision.reflection_prompt,
                    "production_isolated": True,
                }

            elif action == "simulate_fatal":
                err = error_msg or "SecurityException: Sandbox escape attempt detected outside workspace root"
                sandbox_clf = FailureClassifier(max_transient_retries=self._classifier.max_transient_retries)
                decision = sandbox_clf.evaluate(tool_name, {"target": "/etc/passwd"}, err)
                return {
                    "action": action,
                    "category": decision.category.value,
                    "can_retry": False,
                    "halt_execution": True,
                    "reason": decision.reason,
                    "production_isolated": True,
                }

            elif action == "register_whitelist":
                w_type_str = whitelist_type or "TaskPlan"
                try:
                    w_type = WhitelistType(w_type_str)
                except ValueError:
                    w_type = WhitelistType.TASK_PLAN

                probe_id = f"probe_{w_type.value}_{int(time.time() * 1000)}"
                probe_content = {"probe": True, "ts": time.time(), "whitelist_type": w_type.value}
                tokens_preserved = max(1, estimate_text_tokens(json.dumps(probe_content)))
                payload = self._whitelist.register(
                    payload_id=probe_id,
                    whitelist_type=w_type,
                    content=probe_content,
                    metadata={"source": "interactive_probe", "token_weight": tokens_preserved},
                )
                self._estimated_tokens_saved += tokens_preserved
                self._append_event({
                    "type": "probe_whitelist",
                    "whitelist_type": w_type.value,
                    "payload_id": probe_id,
                    "reason": f"Interactive probe registered {w_type.value} into compression whitelist.",
                    "timestamp": time.time(),
                })
                return {
                    "action": action,
                    "payload_id": payload.payload_id,
                    "whitelist_type": payload.whitelist_type.value,
                    "is_protected": payload.is_protected,
                    "tokens_preserved": tokens_preserved,
                    "message": f"Successfully registered {w_type.value} into physical compression exemption whitelist.",
                }

            elif action == "reset":
                self._db_path = resolve_default_kv_db_path()
                self._classifier.reset()
                self._whitelist.clear()
                self._transient_count = 0
                self._deterministic_count = 0
                self._fatal_count = 0
                self._anti_loop_interceptions = 0
                self._transient_retries_used = 0
                self._estimated_tokens_saved = 0
                self._recent_events.clear()
                clear_kv_state(self._KV_NS, db_path=self._db_path)
                return {"action": "reset", "status": "reset_completed"}

            else:
                return {"error": f"Unknown probe action: {action}"}


def get_failure_taxonomy_telemetry() -> FailureTaxonomyTelemetry:
    """Convenience accessor for FailureTaxonomyTelemetry singleton."""
    return FailureTaxonomyTelemetry.get_instance()
