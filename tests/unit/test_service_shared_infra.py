# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for #496 shared infra: SQLiteManager, TTLCache, QuarantineBackupManager."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from openviking.service.quarantine_backup import QuarantineBackupManager
from openviking.storage.sqlite_base import SQLiteManager, get_openviking_data_dir
from openviking.utils.ttl_cache import TTLCache


def test_sqlite_manager_open_wal_and_close(tmp_path: Path) -> None:
    db_file = tmp_path / "nested" / "mgr.db"
    with SQLiteManager.open(db_file) as conn:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT);")
        conn.execute("INSERT INTO t(name) VALUES ('ok');")
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")

    with SQLiteManager.open(db_file, wal=False, ensure_parent=False) as conn2:
        row = conn2.execute("SELECT name FROM t;").fetchone()
        assert row["name"] == "ok"


def test_ttl_cache_hit_expiry_and_stale_fallback() -> None:
    cache: TTLCache[str] = TTLCache(default_ttl=60.0)
    calls = 0

    def _ok() -> str:
        nonlocal calls
        calls += 1
        return f"val-{calls}"

    assert cache.get_or_compute("k", _ok) == "val-1"
    assert cache.get_or_compute("k", _ok) == "val-1"
    assert calls == 1

    # Force expiry and verify fallback_stale_on_error
    cache._entries["k"] = (0.0, "stale-val")

    def _boom() -> str:
        raise RuntimeError("boom")

    assert cache.get_or_compute("k", _boom, fallback_stale_on_error=True) == "stale-val"
    cache.invalidate("k")
    assert cache.get("k") is None


def test_quarantine_backup_manager_uses_data_dir_and_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    mgr = QuarantineBackupManager("test_ns")
    assert mgr.backup_root == get_openviking_data_dir(Path("quarantine") / "test_ns")
    assert mgr.backup_root.is_dir()

    src = tmp_path / "sample.md"
    src.write_text("# hello", encoding="utf-8")
    snap = mgr.snapshot_file(src, "demo/slug", suffix=".bak.md")
    assert snap is not None
    assert snap.exists()
    assert snap.read_text(encoding="utf-8") == "# hello"
