# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #524a (Tududi #560, v1.8.21):
VLMCollector/TelemetryBridge zero-value counter guards, ObserverHealth/VikingDB stale hooks,
and TelemetryStore ISO-8601 window filtering & task_done ordering.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from openviking._version import __version__
from openviking.metrics.collectors.observer_health import ObserverHealthCollector
from openviking.metrics.collectors.telemetry_bridge import TelemetryBridgeCollector
from openviking.metrics.collectors.vikingdb import VikingDBCollector
from openviking.metrics.collectors.vlm import VLMCollector
from openviking.telemetry.telemetry_store import TelemetryStore


def test_vlm_collector_skips_zero_token_counter_increments():
    registry = MagicMock()
    collector = VLMCollector()
    collector.record_call(
        registry,
        provider="openai",
        model_name="mux-flash",
        duration_seconds=0.1,
        prompt_tokens=0,
        completion_tokens=0,
    )
    for call in registry.inc_counter.call_args_list:
        amount = call.kwargs.get("amount", 1)
        assert amount > 0, f"inc_counter must never be called with amount <= 0: {call}"
    assert __version__ == "1.8.21"


def test_telemetry_bridge_skips_zero_semantic_nodes():
    registry = MagicMock()
    collector = TelemetryBridgeCollector()
    collector.record_telemetry_summary(
        registry,
        {"operation": "commit", "semantic_nodes": {"processed": 0, "failed": 0, "created": 2}},
    )
    node_calls = [
        c
        for c in registry.inc_counter.call_args_list
        if c.args and c.args[0] == collector.SEMANTIC_NODES_TOTAL
    ]
    assert len(node_calls) == 1
    assert node_calls[0].kwargs["amount"] == 2


def test_observer_and_vikingdb_collectors_do_not_override_collect_error_hook():
    assert "collect_error_hook" not in ObserverHealthCollector.__dict__
    assert "collect_error_hook" not in VikingDBCollector.__dict__


def test_telemetry_store_harness_window_filters_iso8601_created_at(tmp_path):
    """get_harness_metrics_by_window must filter TEXT ISO-8601 created_at accurately (not >= float)."""
    usage_dir = tmp_path / "usage_audit"
    usage_dir.mkdir(parents=True, exist_ok=True)
    usage_db = usage_dir / "usage_audit.sqlite3"

    now_utc = datetime.now(timezone.utc)
    recent_iso = (now_utc - timedelta(hours=1)).isoformat()
    old_iso = (now_utc - timedelta(days=10)).isoformat()

    with sqlite3.connect(str(usage_db)) as uconn:
        uconn.execute(
            "CREATE TABLE request_audit (route TEXT, status_code INTEGER, created_at TEXT)"
        )
        uconn.execute(
            "INSERT INTO request_audit VALUES (?, ?, ?)", ("/api/v1/search/find", 200, recent_iso)
        )
        uconn.execute(
            "INSERT INTO request_audit VALUES (?, ?, ?)", ("/api/v1/search/find", 200, old_iso)
        )
        uconn.execute(
            "INSERT INTO request_audit VALUES (?, ?, ?)", ("/api/v1/content/write", 500, old_iso)
        )

    tel_dir = tmp_path / "telemetry"
    tel_dir.mkdir(parents=True, exist_ok=True)
    store = TelemetryStore(db_path=tel_dir / "telemetry.sqlite3")
    try:
        metrics_24h = store.get_harness_metrics_by_window("24h")
        metrics_all = store.get_harness_metrics_by_window("all")
        # 24h window should count ONLY the 1 recent row, NOT the 2 ten-day-old rows!
        assert metrics_24h["total_calls"] == 1
        assert metrics_24h["find_calls"] == 1
        assert metrics_all["total_calls"] == 3
    finally:
        store.shutdown()
