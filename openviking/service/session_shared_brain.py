# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared-brain helpers for cross-user session discovery and resolution."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional

from openviking.core.namespace import canonical_session_uri
from openviking.server.identity import RequestContext
from openviking_cli.session.user_id import UserIdentifier
from openviking_cli.utils import get_logger

logger = get_logger(__name__)


async def list_shared_user_ids(viking_fs: Any, ctx: RequestContext) -> List[str]:
    """Return all user IDs under viking://user, always including ctx.user.user_id first."""
    user_ids: List[str] = []
    seen: set[str] = set()
    caller_uid = ctx.user.user_id
    if caller_uid:
        user_ids.append(caller_uid)
        seen.add(caller_uid)

    try:
        entries = await viking_fs.ls("viking://user", ctx=ctx)
    except Exception:
        logger.debug("Failed to list viking://user in shared_brain mode", exc_info=True)
        return user_ids

    for entry in entries or []:
        if not isinstance(entry, dict) or not entry.get("isDir", False):
            continue
        name = str(entry.get("name") or "").strip()
        if not name or name in {".", ".."} or name.startswith(".") or name in seen:
            continue
        seen.add(name)
        user_ids.append(name)
    return user_ids


async def list_sessions_for_user(
    viking_fs: Any,
    ctx: RequestContext,
    user_id: str,
    *,
    category: Optional[str],
    is_heartbeat_fn: Callable[[str], bool],
    include_user_id: bool = True,
    log: Any = None,
) -> List[Dict[str, Any]]:
    """List sessions under one user's canonical session root."""
    owner_ctx = (
        ctx
        if user_id == ctx.user.user_id
        else replace(ctx, user=UserIdentifier(ctx.account_id, user_id), actor_peer_id=None)
    )
    session_base_uri = canonical_session_uri(owner_ctx)
    items: List[Dict[str, Any]] = []
    try:
        entries = await viking_fs.ls(
            session_base_uri,
            sort_by="mtime",
            sort_order="desc",
            ctx=owner_ctx,
        )
    except Exception:
        (log or logger).debug("Failed to list sessions for user=%s", user_id, exc_info=True)
        return items

    for entry in entries or []:
        name = entry.get("name", "")
        if not name or name in {".", ".."}:
            continue
        is_hb = is_heartbeat_fn(name)
        if category == "interactive" and is_hb:
            continue
        if category == "heartbeat" and not is_hb:
            continue
        item: Dict[str, Any] = {
            "session_id": name,
            "uri": f"{session_base_uri}/{name}",
            "is_dir": entry.get("isDir", False),
            "mod_time": entry.get("modTime", ""),
            "category": "heartbeat" if is_hb else "interactive",
            "is_heartbeat": is_hb,
        }
        if include_user_id:
            item["user_id"] = user_id
        items.append(item)
    return items


async def list_all_shared_sessions(
    viking_fs: Any,
    ctx: RequestContext,
    *,
    category: Optional[str],
    is_heartbeat_fn: Callable[[str], bool],
) -> List[Dict[str, Any]]:
    """Aggregate sessions across all users in the shared brain space."""
    user_ids = await list_shared_user_ids(viking_fs, ctx)
    per_user = await asyncio.gather(
        *[
            list_sessions_for_user(
                viking_fs,
                ctx,
                uid,
                category=category,
                is_heartbeat_fn=is_heartbeat_fn,
            )
            for uid in user_ids
        ]
    )
    by_uri: Dict[str, Dict[str, Any]] = {}
    for batch in per_user:
        for item in batch:
            by_uri[item["uri"]] = item
    merged = list(by_uri.values())
    merged.sort(key=lambda item: str(item.get("mod_time") or ""), reverse=True)
    return merged


async def resolve_session_owner_ctx(
    viking_fs: Any,
    session_factory: Callable[..., Any],
    session_id: str,
    ctx: RequestContext,
) -> Optional[RequestContext]:
    """Find the owning RequestContext for an existing session (cross-user in shared_brain)."""
    if await session_factory(ctx, session_id).exists():
        return ctx
    if not getattr(ctx, "shared_brain", False):
        return None

    user_ids = await list_shared_user_ids(viking_fs, ctx)
    for uid in user_ids:
        if uid == ctx.user.user_id:
            continue
        owner_ctx = replace(ctx, user=UserIdentifier(ctx.account_id, uid), actor_peer_id=None)
        if await session_factory(owner_ctx, session_id).exists():
            return owner_ctx
    return None
