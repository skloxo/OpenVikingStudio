# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Atomic JSON writes and TTL queue pruning helpers for plugin hooks."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any


def atomic_write_json(target_path: Path, payload: Any, *, indent: int = 2) -> None:
    """Write JSON atomically using a PID+UUID unique temp file and `os.replace`."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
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
