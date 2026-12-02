# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for unified SQLiteStoreBase, data-dir resolution, and KeyedSingletonRegistry."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from openviking.storage.sqlite_base import SQLiteStoreBase, resolve_openviking_data_dir
from openviking.utils.singleton_registry import KeyedSingletonRegistry


class _StoreA(SQLiteStoreBase):
    def __init__(self, db_path: Path | None = None) -> None:
        super().__init__(db_path=db_path, default_rel_path="a.db")

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, val TEXT);")


class _StoreB(SQLiteStoreBase):
    def __init__(self, db_path: Path | None = None) -> None:
        super().__init__(db_path=db_path, default_rel_path="b.db")

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, val TEXT);")


def test_sqlite_store_base_singleton_isolation_and_wal(tmp_path: Path) -> None:
    _StoreA.reset_instance()
    _StoreB.reset_instance()

    a = _StoreA.get_instance(db_path=tmp_path / "a.db")
    b = _StoreB.get_instance(db_path=tmp_path / "b.db")
    assert a is not b
    assert _StoreA.get_instance() is a
    assert _StoreB.get_instance() is b

    with a._connection() as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

    _StoreA.reset_instance()
    _StoreB.reset_instance()


def test_sqlite_store_base_closes_connections_after_context(tmp_path: Path) -> None:
    store = _StoreA(db_path=tmp_path / "leak_check.db")
    conns = []
    orig_connect = __import__("sqlite3").connect

    def _tracking_connect(*args, **kwargs):
        c = orig_connect(*args, **kwargs)
        conns.append(c)
        return c

    with patch("openviking.storage.sqlite_base.sqlite3.connect", side_effect=_tracking_connect):
        for i in range(25):
            with store._connection() as conn:
                conn.execute("INSERT INTO items(val) VALUES (?)", (f"v{i}",))

    assert len(conns) == 25
    # Verify every connection was physically closed (calling execute raises ProgrammingError)
    import sqlite3
    for c in conns:
        try:
            c.execute("SELECT 1")
            raise AssertionError("Connection was not closed!")
        except sqlite3.ProgrammingError:
            pass


def test_resolve_openviking_data_dir_env_override(tmp_path: Path, monkeypatch) -> None:
    custom = tmp_path / "custom_data"
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(custom))
    assert resolve_openviking_data_dir() == custom.resolve()
    assert resolve_openviking_data_dir("sub/test.db") == custom.resolve() / "sub/test.db"


def test_keyed_singleton_registry_on_existing() -> None:
    reg: KeyedSingletonRegistry[str, dict] = KeyedSingletonRegistry()
    first = reg.get_or_create("k1", lambda: {"v": 1})
    second = reg.get_or_create(
        "k1",
        lambda: {"v": 99},
        on_existing=lambda obj: obj.update({"upgraded": True}),
    )
    assert first is second
    assert first["v"] == 1
    assert first["upgraded"] is True
    assert len(reg) == 1
    reg.clear()
    assert len(reg) == 0
