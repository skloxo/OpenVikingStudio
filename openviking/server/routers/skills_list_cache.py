# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Short-TTL in-memory cache for GET /api/v1/skills (#804)."""

from __future__ import annotations

import copy
import os
import threading
import time
from typing import Any, Dict, Optional, Tuple

_DEFAULT_TTL_SECONDS = float(os.environ.get("OPENVIKING_SKILLS_LIST_CACHE_TTL", "15.0"))
_LOCK = threading.Lock()
_CACHE: Dict[Tuple[Any, ...], Tuple[float, int, Dict[str, Any]]] = {}


def _bus_epoch() -> int:
    try:
        from openviking.service.skill_event_bus import SkillEventBus

        bus = SkillEventBus._instance
        return int(getattr(bus, "_total_emitted", 0)) if bus is not None else 0
    except Exception:
        return 0


def make_skills_cache_key(
    service: Any,
    ctx: Any,
    *,
    sort_by: Optional[str] = None,
) -> Tuple[Any, ...]:
    user_id = getattr(getattr(ctx, "user", None), "user_id", None) or "default"
    account_id = getattr(ctx, "account_id", None) or "default"
    shared_brain = bool(getattr(ctx, "shared_brain", False))
    return (id(service), account_id, user_id, shared_brain, sort_by or "default")


def get_cached_skills_response(key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    epoch = _bus_epoch()
    with _LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return None
        expires_at, cached_epoch, payload = entry
        if now >= expires_at or cached_epoch != epoch:
            _CACHE.pop(key, None)
            return None
        return copy.deepcopy(payload)


def set_cached_skills_response(
    key: Tuple[Any, ...],
    payload: Dict[str, Any],
    *,
    ttl_seconds: float = _DEFAULT_TTL_SECONDS,
) -> None:
    if ttl_seconds <= 0:
        return
    now = time.monotonic()
    epoch = _bus_epoch()
    with _LOCK:
        if len(_CACHE) >= 128:
            expired = [k for k, (exp, _, _) in _CACHE.items() if now >= exp]
            for k in expired:
                _CACHE.pop(k, None)
            if len(_CACHE) >= 128:
                _CACHE.clear()
        _CACHE[key] = (now + ttl_seconds, epoch, copy.deepcopy(payload))


def invalidate_skills_list_cache() -> None:
    with _LOCK:
        _CACHE.clear()
