# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #509: core races, connection leaks, and silent exception swallowing."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openviking.core.agent_sensors import AgentSensorsAggregator
from openviking.observability.usage_audit.sqlite_store import SQLiteUsageAuditStore
from openviking.service.memory_lifecycle_fsm import (
    MemoryLifecycleRecord,
    MemoryLifecycleStore,
    MemoryStatus,
    _LifecycleRegistryProxy,
)
from openviking.session.memory.merge_op.patch_handler import MultiSearchReplaceDiffStrategy
from openviking.session.session import Session
from openviking_cli.exceptions import NotFoundError
from openviking_cli.session.user_id import UserIdentifier


def test_patch_handler_parses_start_line_header_correctly():
    """PatchHandler must parse ':start_line:42' to 42 (not 0)."""
    diff_text = (
        "<<<<<<< SEARCH\n"
        ":start_line:42\n"
        "-------\n"
        "old line\n"
        "=======\n"
        "new line\n"
        ">>>>>>> REPLACE\n"
    )
    handler = MultiSearchReplaceDiffStrategy()
    matches = handler._parse_diff_blocks(diff_text)
    assert len(matches) == 1
    assert matches[0]["startLine"] == 42
    assert matches[0]["searchContent"] == "old line"
    assert matches[0]["replaceContent"] == "new line"


@pytest.mark.asyncio
async def test_session_merge_archive_meta_propagates_io_error_and_quarantines_corrupt_json():
    """_merge_archive_meta must not overwrite .meta.json on transient I/O errors;
    corrupt JSON must be quarantined; NotFoundError initializes {}.
    """
    sess = Session.__new__(Session)
    sess._archive_meta_merge_lock = asyncio.Lock()
    sess.ctx = SimpleNamespace(user=UserIdentifier("acc", "usr"))

    # 1. Transient OSError -> must raise and NOT call write_file
    fs_io = MagicMock()
    fs_io.read_file = AsyncMock(side_effect=OSError("disk busy"))
    fs_io.write_file = AsyncMock()
    sess._viking_fs = fs_io
    with pytest.raises(OSError, match="disk busy"):
        await sess._merge_archive_meta("viking://session/s1/archive", {"k": 1})
    fs_io.write_file.assert_not_awaited()

    # 2. NotFoundError -> initializes {} and writes updates
    fs_nf = MagicMock()
    fs_nf.read_file = AsyncMock(side_effect=NotFoundError("meta", "file"))
    fs_nf.write_file = AsyncMock()
    sess._viking_fs = fs_nf
    await sess._merge_archive_meta("viking://session/s1/archive", {"k": 2})
    fs_nf.write_file.assert_awaited_once()
    assert json.loads(fs_nf.write_file.await_args.kwargs["content"]) == {"k": 2}

    # 3. Corrupt JSON -> quarantines original content then writes new dict
    fs_bad = MagicMock()
    fs_bad.read_file = AsyncMock(return_value="{broken json")
    fs_bad.write_file = AsyncMock()
    sess._viking_fs = fs_bad
    await sess._merge_archive_meta("viking://session/s1/archive", {"k": 3})
    assert fs_bad.write_file.await_count == 2
    first_uri = fs_bad.write_file.await_args_list[0].kwargs["uri"]
    assert ".meta.json.corrupt." in first_uri
    second_content = json.loads(fs_bad.write_file.await_args_list[1].kwargs["content"])
    assert second_content == {"k": 3}


def test_sqlite_audit_store_closes_connection_on_init_failure(tmp_path):
    """_initialize_sync must close sqlite3 connection when migration/schema init fails."""
    store = SQLiteUsageAuditStore(tmp_path / "audit.db")
    fake_conn = MagicMock()

    with (
        patch("sqlite3.connect", return_value=fake_conn),
        patch.object(store, "_migrate_legacy_sync", side_effect=RuntimeError("migrate boom")),
    ):
        with pytest.raises(RuntimeError, match="migrate boom"):
            store._initialize_sync()

    fake_conn.close.assert_called_once()
    assert store._conn is None


def test_lifecycle_registry_proxy_delitem_deletes_from_sqlite(tmp_path):
    """del proxy[uri] must physically delete from SQLite and raise KeyError when missing."""
    store = MemoryLifecycleStore(db_path=tmp_path / "lifecycle.db")
    uri = "viking://resources/card509_item.md"
    store.save_record(MemoryLifecycleRecord(uri=uri, status=MemoryStatus.ACTIVE))

    proxy = _LifecycleRegistryProxy()
    with patch.object(MemoryLifecycleStore, "get_instance", return_value=store):
        assert uri in proxy
        del proxy[uri]
        assert store.get_record(uri) is None
        with pytest.raises(KeyError):
            del proxy[uri]


def test_agent_sensors_record_telemetry_thread_safe_dedup(tmp_path):
    """Concurrent record_telemetry calls with identical payload must deduplicate cleanly."""
    engine = AgentSensorsAggregator(log_dir=str(tmp_path))
    barrier = threading.Barrier(8)
    results = []

    def worker() -> None:
        barrier.wait()
        pt = engine.record_telemetry(
            session_id="sess-race-509",
            effective_tokens=800,
            total_tokens=1000,
            top5_hits=4,
            interventions_count=0,
        )
        results.append(pt)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 8
    assert len(engine._history) == 1
    lines = (tmp_path / "agent_metrics.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
