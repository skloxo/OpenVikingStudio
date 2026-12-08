# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Atomic JSON writes, PID locks, and TTL pruning helpers for plugin hooks."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import random
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

_REPLACE_RETRY_DELAYS = (0.010, 0.025, 0.050)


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
    fail_open: bool = False,
) -> bool:
    """Write JSON atomically via PID+TID+UUID temp file, fsync, and os.replace with PermissionError retries."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    def _write_once() -> None:
        tid = threading.get_ident()
        tmp_path = target.with_name(
            f".{target.name}.{os.getpid()}.{tid}.{uuid.uuid4().hex[:8]}.tmp"
        )
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=indent)
                f.flush()
                os.fsync(f.fileno())

            last_err: Exception | None = None
            for attempt in range(len(_REPLACE_RETRY_DELAYS) + 1):
                try:
                    os.replace(tmp_path, target)
                    last_err = None
                    break
                except PermissionError as err:
                    last_err = err
                    if attempt < len(_REPLACE_RETRY_DELAYS):
                        time.sleep(_REPLACE_RETRY_DELAYS[attempt] + random.uniform(0.0, 0.005))
            if last_err is not None:
                raise last_err
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

    try:
        if use_lock:
            with file_lock(target.with_name(f".{target.name}.lock")):
                _write_once()
        else:
            _write_once()
        return True
    except Exception:
        if fail_open:
            return False
        raise


def acquire_pid_lock(lock_path: Path, *, stale_seconds: float = 60.0) -> bool:
    """Acquire an atomic per-session PID lock via O_CREAT|O_EXCL with stale reclaim."""
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"pid": os.getpid(), "ts": time.time()}).encode("utf-8")

    for attempt in range(2):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            if attempt > 0:
                return False
            try:
                st = path.stat()
                age = time.time() - st.st_mtime
            except OSError:
                continue
            if age >= stale_seconds:
                try:
                    path.unlink()
                except OSError:
                    return False
                continue
            return False
        except OSError:
            return False
    return False


def release_pid_lock(lock_path: Path) -> None:
    """Release an atomic PID lock (best-effort)."""
    try:
        Path(lock_path).unlink()
    except OSError:
        pass


def prune_old_files(
    directory: Path,
    pattern: str,
    *,
    ttl_seconds: float = 7 * 86400,
    max_delete: int = 50,
) -> int:
    """Best-effort GC removing up to `max_delete` files matching `pattern` older than `ttl_seconds`."""
    target_dir = Path(directory)
    if not target_dir.exists():
        return 0
    now = time.time()
    removed = 0
    try:
        for fpath in target_dir.glob(pattern):
            if removed >= max_delete:
                break
            try:
                if not fpath.is_file():
                    continue
                if now - fpath.stat().st_mtime > ttl_seconds:
                    fpath.unlink()
                    removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed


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
