# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Thread-safe keyed singleton registry for process-global session components."""

from __future__ import annotations

import threading
from typing import Callable, Dict, Generic, Hashable, Optional, TypeVar

K = TypeVar("K", bound=Hashable)
T = TypeVar("T")


class KeyedSingletonRegistry(Generic[K, T]):
    """Thread-safe registry mapping composite keys to process-global instances."""

    def __init__(self) -> None:
        self._items: Dict[K, T] = {}
        self._lock = threading.RLock()

    def get_or_create(
        self,
        key: K,
        factory: Callable[[], T],
        on_existing: Optional[Callable[[T], None]] = None,
    ) -> T:
        """Return existing instance for `key`, or create and register a new one."""
        with self._lock:
            existing = self._items.get(key)
            if existing is not None:
                if on_existing is not None:
                    on_existing(existing)
                return existing
            instance = factory()
            self._items[key] = instance
            return instance

    def get(self, key: K) -> Optional[T]:
        """Return existing instance for `key` if registered."""
        with self._lock:
            return self._items.get(key)

    def remove_value(self, value: T) -> int:
        """Remove all registry entries pointing to ``value`` (by identity)."""
        with self._lock:
            keys = [k for k, v in self._items.items() if v is value]
            for k in keys:
                self._items.pop(k, None)
            return len(keys)

    def clear(self) -> None:
        """Clear all registered instances (primarily for test isolation)."""
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
