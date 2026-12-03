# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Atomic JSON writes and TTL queue pruning helpers for plugin hooks."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Iterator


@contextmanager
def file_lock(lock_path: Path) -> Iterator[None]:
    """Cross-platform advisory file lock (fcntl on POSIX, msvcrt on Windows)."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def atomic_write_json(
    target_path: Path,
    payload: Any,
    *,
    indent: int = 2,
    use_lock: bool = True,
) -> None:
    """Write JSON atomically using a cross-process lock, PID+UUID temp file, and `os.replace`."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    def _write_once() -> None:
        tmp_path = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=indent)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

    if use_lock:
        with file_lock(target.with_name(f".{target.name}.lock")):
            _write_once()
    else:
        _write_once()


def prune_pending_harvest(
    pending_dir: Path,
    *,
    ttl_seconds: float = 7 * 86400,
    max_files: int = 200,
) -> int:
    """Remove expired or overflow `harvest_*.json` files from `pending_harvest`."""
    if not pending_dir.exists():
        return 0
    now = time.time()
    removed = 0
    files = sorted(pending_dir.glob("harvest_*.json"), key=lambda p: p.stat().st_mtime)
    for fpath in list(files):
        try:
            age = now - fpath.stat().st_mtime
            if age > ttl_seconds:
                fpath.unlink()
                removed += 1
                files.remove(fpath)
        except OSError:
            pass
    while len(files) > max_files:
        oldest = files.pop(0)
        try:
            oldest.unlink()
            removed += 1
        except OSError:
            pass
    return removed
