# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #522 (v1.8.18):
embedding config hot-reload, Valet SQLite persistence & path traversal guard,
SkillSandboxRunner AST bypass blocking, TokenShift pass rate, and SearchKeyRotator lock safety.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from openviking._version import __version__
from openviking.config.manager import ConfigChangeReason
from openviking.service.core_runtime_config import _CoreRuntimeConfigMixin
from openviking.service.search_key_rotator import SearchKeyItem, SearchKeyRotator
from openviking.service.skill_sandbox_runner import SkillSandboxRunner
from openviking.service.tokenshift_engine import TokenShiftTelemetry
from openviking.service.valet_ingestion import ValetIngestionEngine, ValetTicket


@pytest.mark.asyncio
async def test_core_runtime_config_reloads_on_embedding_only_change():
    """Pure 'embedding' config change must trigger release_account_vector_resources."""

    class DummyCore(_CoreRuntimeConfigMixin):
        def __init__(self):
            self.release_account_vector_resources = AsyncMock()

    core = DummyCore()
    event = SimpleNamespace(
        reason=ConfigChangeReason.UPDATE,
        changed_sections={"embedding"},
        scope=SimpleNamespace(key="acc-522"),
    )
    await core._on_account_vector_config_change(event)
    core.release_account_vector_resources.assert_awaited_once_with("acc-522")
    assert __version__ == "1.8.18"


def test_valet_ingestion_stats_zero_and_path_traversal_and_sqlite_persist(tmp_path, monkeypatch):
    """ValetIngestionEngine must return 0.0 avg latency when empty, block ../ traversal,
    and persist final ticket state while deleting valet_inbox row.
    """
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    eng = ValetIngestionEngine()
    try:
        stats = eng.get_valet_stats()
        assert stats["avg_handover_ms"] == 0.0

        ok_path = eng._resolve_uri_to_path("viking://resources/a.md", account_id="tenant_a")
        assert ok_path is not None
        assert "tenant_a" in str(ok_path)

        with pytest.raises(ValueError, match="Path traversal"):
            eng._resolve_uri_to_path("viking://resources/../../../../etc/passwd", account_id="default")

        # Seed inbox row and verify _persist_ticket_final_state writes valet_tickets & deletes valet_inbox
        t = ValetTicket(
            ticket_id="ticket_valet_522",
            uri="viking://resources/doc.md",
            status="parked",
            action="add",
            account_id="tenant_a",
            user_id="alice",
        )
        with eng._db_lock:
            with eng._db_conn:
                eng._db_conn.execute(
                    "INSERT INTO valet_inbox (ticket_id, payload_json, created_at) VALUES (?, ?, ?)",
                    (t.ticket_id, "{}", 1.0),
                )
        eng._persist_ticket_final_state(t)

        with eng._db_lock:
            inbox_row = eng._db_conn.execute(
                "SELECT ticket_id FROM valet_inbox WHERE ticket_id = ?", (t.ticket_id,)
            ).fetchone()
            ticket_row = eng._db_conn.execute(
                "SELECT status, payload_json FROM valet_tickets WHERE ticket_id = ?", (t.ticket_id,)
            ).fetchone()
        assert inbox_row is None
        assert ticket_row is not None
        assert ticket_row["status"] == "parked"
        assert json.loads(ticket_row["payload_json"])["account_id"] == "tenant_a"
    finally:
        eng._db_conn.close()


@pytest.mark.parametrize(
    "snippet",
    [
        "from os import system\nsystem('id')",
        "from subprocess import Popen as p\np(['id'])",
        "__import__('os').system('id')",
        "import importlib\nimportlib.import_module('os')",
        "open('/tmp/evil.txt', 'w').write('x')",
        "open('/tmp/evil.txt', mode='a+').write('x')",
    ],
)
def test_skill_sandbox_runner_blocks_bypass_attempts(snippet):
    safe, issues = SkillSandboxRunner.inspect_code_safety(snippet)
    assert safe is False
    assert issues


def test_skill_sandbox_runner_allows_safe_read_only_code():
    safe, issues = SkillSandboxRunner.inspect_code_safety("x = [i * 2 for i in range(5)]\nprint(sum(x))")
    assert safe is True
    assert issues == []


def test_tokenshift_telemetry_tracks_invalid_calls_accurately():
    tel = TokenShiftTelemetry()
    tel.record(100, 50, valid=True)
    tel.record(100, 50, valid=False)
    tel.record(100, 50, valid=False)
    tel.record(100, 50, valid=True)
    stats = tel.get_stats()
    assert stats.total_calls == 4
    assert stats.syntax_pass_rate == 0.5
    tel.reset()
    assert tel.get_stats().total_calls == 0


def test_search_key_rotator_record_usage_audit_thread_safe():
    rotator = SearchKeyRotator.__new__(SearchKeyRotator)
    rotator._keys_lock = threading.Lock()
    item = SearchKeyItem("k1", "tavily", "test", "tvly-test-key-12345678", 1000.0)

    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        for _ in range(25):
            rotator.record_usage_audit("tavily", "web_search", item, 200, 0.01, 10.0)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert item.total_calls == 200
    assert item.failed_calls == 0
