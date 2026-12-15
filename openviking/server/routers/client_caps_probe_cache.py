# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Short-TTL in-memory cache for client-capabilities physical probes."""

from __future__ import annotations

import copy
import threading
import time
from typing import Any, Awaitable, Callable, Dict, Tuple

PROBE_CACHE_TTL_SECONDS = 30.0
_LOCK = threading.Lock()
_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}


def invalidate_probes_cache() -> None:
    """Clear all cached probe snapshots (called after user assembly updates)."""
    with _LOCK:
        _CACHE.clear()


async def get_or_run_probes(
    key: Tuple[Any, ...],
    runner: Callable[[], Awaitable[Dict[str, Any]]],
    *,
    force_refresh: bool = False,
    ttl_seconds: float = PROBE_CACHE_TTL_SECONDS,
) -> Dict[str, Any]:
    """Return cached probe results within TTL unless force_refresh is requested."""
    now = time.monotonic()
    if not force_refresh:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None and (now - hit[0]) < ttl_seconds:
                return copy.deepcopy(hit[1])

    fresh = await runner()
    with _LOCK:
        _CACHE[key] = (time.monotonic(), copy.deepcopy(fresh))
    return fresh
