# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS, _resolve_mcp_workspace_uri

import os
import re
from typing import List, Optional
from openviking_cli.exceptions import PermissionDeniedError

from openviking.server.mcp_tools.shared import (_DESTRUCTIVE_TOOL_ANNOTATIONS, _READ_ONLY_TOOL_ANNOTATIONS, _get_ctx, _request_url_ctx, get_server_config, get_service, logger, mcp)


def _resolve_public_base_url() -> tuple[str, str]:
    """Pick the URL the agent should POST uploads to. Returns ``(base_url, source)``.

    Resolution order (first match wins):

    1. ``env`` — ``OPENVIKING_PUBLIC_BASE_URL`` environment variable. Operator-set,
       always wins.
    2. ``config`` — ``ServerConfig.public_base_url``. Operator-set baseline in ov.conf.
    3. ``forwarded`` — ``X-Forwarded-Host`` (+ ``X-Forwarded-Proto``) from the request.
       Set by reverse proxies (nginx, ALB, ingress controllers, MCP proxies). Reliable
       when the proxy chain forwards these headers, which is the standard default.
    4. ``host`` — the raw ``Host`` header from a direct connection. Reliable for
       same-host MCP clients (e.g. local Claude Code talking to localhost server).
    5. ``listen`` — ``http://{listen_host}:{listen_port}`` last-resort fallback.
       Only produces an agent-reachable URL when the server is bound to a routable
       address; commonly wrong behind reverse proxies.

    Sources 1 and 2 are "explicit" — operator vouched for the URL. Sources 3-5 are
    inferred and may be wrong when the proxy chain doesn't forward request headers.
    Callers should append a "set OPENVIKING_PUBLIC_BASE_URL if upload fails" hint
    in that case.
    """
    env_url = os.environ.get("OPENVIKING_PUBLIC_BASE_URL")
    if env_url:
        return env_url.rstrip("/"), "env"
    config = get_server_config()
    if config is not None and config.public_base_url:
        return config.public_base_url.rstrip("/"), "config"

    url_info = _request_url_ctx.get()
    if url_info:
        # X-Forwarded-Host / -Proto can be comma-separated lists when the request
        # crosses multiple proxy hops. Take the first (left-most original-client)
        # value, matching the normalization in openviking.server.oauth.router.
        def _first(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            head = value.split(",", 1)[0].strip()
            return head or None

        xfh = _first(url_info.get("x_forwarded_host"))
        xfp = _first(url_info.get("x_forwarded_proto"))
        host_hdr = _first(url_info.get("host"))
        if xfh:
            proto = xfp or "https"
            return f"{proto}://{xfh}", "forwarded"
        if host_hdr:
            return f"http://{host_hdr}", "host"

    if config is not None:
        from openviking.server.config import map_bind_host_to_loopback

        host = map_bind_host_to_loopback(config.host)
        return f"http://{host}:{config.port}", "listen"
    return "http://127.0.0.1:1933", "listen"


async def _maybe_sitemap_hint(path: str) -> str:
    """Best-effort sitemap/RSS suggestion for a single-page add (never crawls).

    Policy: only suggest when the added URL is the site root / homepage (path is
    empty or "/"). Adding a deep article URL implies intent for just that page, and
    gating to the root also keeps the (bounded, non-recursive) probe from re-running
    when many pages of the same site are added one-by-one.

    Gated by config (``webfeed.suggest_feed``) and fully exception-safe so it can
    never block or fail the add it is attached to.
    """
    try:
        from urllib.parse import urlparse

        if urlparse(path).path not in ("", "/"):
            return ""

        from openviking.parse.accessors import discover_feed_hint
        from openviking.utils.network_guard import ensure_public_remote_target
        from openviking_cli.utils.config import get_openviking_config

        webfeed = getattr(get_openviking_config(), "webfeed", None)
        if webfeed is not None and not getattr(webfeed, "suggest_feed", True):
            return ""
        timeout = float(getattr(webfeed, "suggest_timeout", 2.5)) if webfeed else 2.5
        hint = await discover_feed_hint(
            path, timeout=timeout, request_validator=ensure_public_remote_target
        )
        return hint or ""
    except Exception:
        return ""


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def list_watches() -> str:
    """List watch tasks (auto-refresh subscriptions) visible to the current user."""
    service = get_service()
    ctx = _get_ctx()
    wm = getattr(service, "watch_manager", None)
    if wm is None:
        scheduler = getattr(service, "watch_scheduler", None)
        wm = getattr(scheduler, "watch_manager", None) if scheduler is not None else None
    if wm is None:
        return "Error: Watch manager not initialized"
    # get_all_tasks does not raise PermissionDeniedError — it silently filters
    # tasks the caller cannot see (watch_manager.py:596-624), so we just
    # accept the filtered list.
    tasks = await wm.get_all_tasks(
        ctx.account_id,
        ctx.user.user_id,
        str(ctx.role),
        active_only=False,
    )
    if not tasks:
        return "No watch tasks."
    lines = []
    for t in tasks:
        status = "active" if t.is_active else "paused"
        nxt = t.next_execution_time.isoformat() if t.next_execution_time else "n/a"
        lines.append(
            f"- {t.to_uri or '(no uri)'}  interval={t.watch_interval:g}m  {status}  next={nxt}"
        )
    return "\n".join(lines)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def cancel_watch(to_uri: str) -> str:
    """Cancel a watch task by its target URI (e.g. "viking://resources/volcengine/OpenViking")."""
    from openviking.resource import watch_manager as _wm_mod

    service = get_service()
    ctx = _get_ctx()
    to_uri = _resolve_mcp_workspace_uri(to_uri, ctx)
    wm = getattr(service, "watch_manager", None)
    if wm is None:
        scheduler = getattr(service, "watch_scheduler", None)
        wm = getattr(scheduler, "watch_manager", None) if scheduler is not None else None
    if wm is None:
        return "Error: Watch manager not initialized"
    task = await wm.get_task_by_uri(
        to_uri,
        ctx.account_id,
        ctx.user.user_id,
        str(ctx.role),
    )
    if task is None:
        return f"No watch task found for {to_uri}"
    try:
        # Return value (bool) is intentionally ignored: delete_task returns
        # False only when the task was removed between our lookup and the
        # delete call (a concurrent cancel from another caller). In that case
        # the post-condition the caller wanted ("no watch on this URI") still
        # holds, so we report the same success message either way. Permission
        # errors still surface via the explicit except below.
        _ = await wm.delete_task(
            task.task_id,
            ctx.account_id,
            ctx.user.user_id,
            str(ctx.role),
        )
    except _wm_mod.PermissionDeniedError:
        return f"Permission denied for {to_uri}"
    return f"Watch cancelled: {to_uri}"
