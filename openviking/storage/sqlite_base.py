# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unified SQLite persistence base and data-directory resolution (SSOT)."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterator, Optional, Type, TypeVar

TStore = TypeVar("TStore", bound="SQLiteStoreBase")


def resolve_openviking_data_dir(subpath: Optional[str | Path] = None) -> Path:
    """Resolve the OpenViking data directory from env, OVConfig, or default home."""
    env_dir = os.environ.get("OPENVIKING_DATA_DIR", "").strip()
    if env_dir:
        base = Path(env_dir).expanduser().resolve()
    else:
        base = _resolve_workspace_from_config() or (Path.home() / ".openviking" / "data")
    return base / subpath if subpath is not None else base


get_openviking_data_dir = resolve_openviking_data_dir


class SQLiteManager:
    """Unified SQLite connection manager enforcing WAL mode and deterministic close()."""

    @staticmethod
    @contextmanager
    def open(
        db_path: Path | str,
        *,
        timeout: float = 15.0,
        row_factory: Any = sqlite3.Row,
        wal: bool = True,
        busy_timeout_ms: Optional[int] = None,
        foreign_keys: bool = False,
        check_same_thread: bool = True,
        ensure_parent: bool = True,
    ) -> Iterator[sqlite3.Connection]:
        """Open a SQLite connection, apply standard PRAGMAs, commit/rollback, and close."""
        path = Path(db_path).expanduser()
        if ensure_parent:
            path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=timeout, check_same_thread=check_same_thread)
        if row_factory is not None:
            conn.row_factory = row_factory
        try:
            if wal:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
            if busy_timeout_ms is not None:
                conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)};")
            if foreign_keys:
                conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()


def _resolve_workspace_from_config() -> Optional[Path]:
    """Return configured storage.workspace without forcing config load in bare tests."""
    try:
        from openviking_cli.utils.config.consts import (
            DEFAULT_OV_CONF,
            OPENVIKING_CONFIG_ENV,
        )
        from openviking_cli.utils.config.open_viking_config_singleton import (
            OpenVikingConfigSingleton,
        )

        cfg = OpenVikingConfigSingleton._instance
        if cfg is None:
            has_env_cfg = bool(os.environ.get(OPENVIKING_CONFIG_ENV, "").strip())
            has_default_cfg = DEFAULT_OV_CONF.exists()
            if has_env_cfg or has_default_cfg:
                cfg = OpenVikingConfigSingleton.get_instance()
        if cfg is not None and getattr(cfg, "storage", None) is not None:
            workspace = getattr(cfg.storage, "workspace", None)
            if workspace:
                return Path(workspace).expanduser().resolve()
    except Exception:
        pass
    return None


class SQLiteStoreBase:
    """Thread-safe SQLite store base with WAL mode, auto-close connections, and singleton lifecycle."""

    _instance: Optional[Any] = None
    _singleton_lock: threading.Lock = threading.Lock()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls._instance = None
        cls._singleton_lock = threading.Lock()

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        *,
        default_rel_path: Optional[str | Path] = None,
        timeout: float = 15.0,
        row_factory: Any = sqlite3.Row,
    ) -> None:
        if db_path is not None:
            resolved = Path(db_path).expanduser()
        elif default_rel_path is not None:
            resolved = resolve_openviking_data_dir(default_rel_path)
        else:
            raise ValueError("Either db_path or default_rel_path must be provided")

        resolved.parent.mkdir(parents=True, exist_ok=True)
        self._db_path: Path = resolved
        self._timeout: float = timeout
        self._row_factory: Any = row_factory
        self._db_lock: threading.Lock = threading.Lock()
        self._init_db()

    @classmethod
    def get_instance(cls: Type[TStore], db_path: Optional[Path | str] = None) -> TStore:
        """Double-checked locking singleton accessor."""
        if cls._instance is None:
            with cls._singleton_lock:
                if cls._instance is None:
                    cls._instance = cls(db_path=db_path)
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (for test isolation)."""
        with cls._singleton_lock:
            cls._instance = None

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Open a WAL-mode SQLite connection, commit/rollback on exit, and always close it."""
        with SQLiteManager.open(
            self._db_path,
            timeout=self._timeout,
            row_factory=self._row_factory,
            ensure_parent=False,
        ) as conn:
            yield conn

    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Compatibility alias for `_connection` context manager."""
        return self._connection()

    def _init_db(self) -> None:
        """Initialize schema tables and indexes (implemented by subclasses)."""
        raise NotImplementedError
