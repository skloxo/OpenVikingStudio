# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Thread-safe monotonic TTL snapshot cache shared across server routers and probes."""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Generic, Optional, Tuple, TypeVar

T = TypeVar("T")


class TTLCache(Generic[T]):
    """In-memory monotonic TTL cache with optional stale-on-error fallback."""

    def __init__(self, default_ttl: float = 10.0) -> None:
        self._default_ttl = float(default_ttl)
        self._entries: Dict[str, Tuple[float, T]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[T]:
        """Return cached value if present and unexpired, else None."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and now < entry[0]:
                return entry[1]
            return None

    def set(self, key: str, value: T, ttl: Optional[float] = None) -> T:
        """Store `value` under `key` with monotonic expiration."""
        expires_at = time.monotonic() + (self._default_ttl if ttl is None else float(ttl))
        with self._lock:
            self._entries[key] = (expires_at, value)
        return value

    def get_or_compute(
        self,
        key: str,
        compute_fn: Callable[[], T],
        *,
        ttl: Optional[float] = None,
        fallback_stale_on_error: bool = False,
    ) -> T:
        """Return fresh cached value or compute and store a new one."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and now < entry[0]:
                return entry[1]
            stale = entry[1] if entry is not None else None
            has_stale = entry is not None

        try:
            value = compute_fn()
            return self.set(key, value, ttl=ttl)
        except Exception:
            if fallback_stale_on_error and has_stale:
                return stale  # type: ignore[return-value]
            raise

    def invalidate(self, key: Optional[str] = None) -> None:
        """Invalidate one key or clear the entire cache."""
        with self._lock:
            if key is None:
                self._entries.clear()
            else:
                self._entries.pop(key, None)
