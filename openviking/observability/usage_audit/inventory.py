# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Context inventory provider for product dashboard counts."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from openviking.core.namespace import canonical_user_root
from openviking.pyagfs.exceptions import AGFSNotFoundError
from openviking.server.identity import RequestContext
from openviking.service.session_shared_brain import list_shared_user_ids
from openviking_cli.exceptions import NotFoundError

logger = logging.getLogger(__name__)


class ContextInventoryProvider:
    """Best-effort current-state context counter with a short TTL cache."""

    def __init__(self, service: Any, *, ttl_seconds: float = 10.0) -> None:
        self._service = service
        self._ttl_seconds = max(float(ttl_seconds), 0.0)
        self._cache: dict[tuple[str, str], tuple[float, dict[str, int]]] = {}
        self._lock = asyncio.Lock()

    async def get_counts(self, ctx: RequestContext) -> dict[str, int]:
        """Return current context counts for the caller's tenant scope."""
        scope_key = "__shared_brain__" if getattr(ctx, "shared_brain", False) else ctx.user.user_id
        key = (ctx.account_id, scope_key)
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached and now - cached[0] < self._ttl_seconds:
            return dict(cached[1])

        async with self._lock:
            cached = self._cache.get(key)
            if cached and now - cached[0] < self._ttl_seconds:
                return dict(cached[1])
            counts = await self._read_counts(ctx)
            self._cache[key] = (time.monotonic(), counts)
            return dict(counts)

    async def _read_counts(self, ctx: RequestContext) -> dict[str, int]:
        if getattr(ctx, "shared_brain", False):
            viking_fs = getattr(self._service, "viking_fs", None)
            user_ids = (
                await list_shared_user_ids(viking_fs, ctx)
                if viking_fs is not None
                else [ctx.user.user_id]
            )
            user_roots = [f"viking://user/{uid}" for uid in user_ids]
            files, *mem_and_skill = await asyncio.gather(
                self._stat_count("viking://resources", ctx=ctx),
                *[self._stat_count(f"{root}/memories", ctx=ctx) for root in user_roots],
                self._count_skills(ctx=ctx, user_roots=user_roots),
            )
            memories = sum(mem_and_skill[:-1])
            skills = mem_and_skill[-1]
        else:
            user_root = canonical_user_root(ctx)
            files, memories, skills = await asyncio.gather(
                self._stat_count("viking://resources", ctx=ctx),
                self._stat_count(f"{user_root}/memories", ctx=ctx),
                self._count_skills(ctx=ctx, user_roots=[user_root]),
            )
        return {
            "files": files,
            "skills": skills,
            "memories": memories,
            "total": files + skills + memories,
        }

    async def _count_skills(self, *, ctx: RequestContext, user_roots: list[str]) -> int:
        fs_service = getattr(self._service, "fs", None)
        if fs_service is None:
            return 0
        total = 0
        for root_uri in (*[f"{ur}/skills" for ur in user_roots], "viking://agent/skills"):
            try:
                entries = await fs_service.ls(
                    root_uri,
                    ctx=ctx,
                    output="agent",
                    abs_limit=1024,
                    node_limit=2000,
                )
                if isinstance(entries, list):
                    for entry in entries:
                        if isinstance(entry, dict) and entry.get("isDir", False):
                            name = entry.get("name") or entry.get("uri", "").rstrip("/").split("/")[-1]
                            if not name.startswith("."):
                                total += 1
            except Exception as exc:
                logger.debug("Inventory skill count failed for %s: %s", root_uri, exc)
        return total

    async def _stat_count(self, uri: str, *, ctx: RequestContext) -> int:
        fs_service = getattr(self._service, "fs", None)
        if fs_service is None:
            return 0
        try:
            stat = await fs_service.stat(uri, ctx=ctx)
            return max(int(stat.get("count") or 0), 0)
        except (FileNotFoundError, AGFSNotFoundError, NotFoundError):
            logger.debug("Usage/Audit inventory root does not exist: %s", uri)
            return 0
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Usage/Audit inventory stat count failed for uri=%s: %s",
                uri,
                exc,
                exc_info=logger.isEnabledFor(logging.DEBUG),
            )
            return 0
