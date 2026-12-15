# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS
from openviking.server.mcp_tools.search_tools import _format_tags

import asyncio
import time
from typing import Any, List, Literal, Optional
from openviking_cli.exceptions import InvalidArgumentError, NotFoundError

from openviking.server.mcp_tools.shared import (_DESTRUCTIVE_TOOL_ANNOTATIONS, _READ_ONLY_TOOL_ANNOTATIONS, _get_ctx, _resolve_mcp_workspace_uri, get_service, logger, mcp)


@mcp.tool(name="list", annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def ls(
    uri: str,
    recursive: bool = False,
    offset: int = 0,
    limit: int | None = None,
    sort_by: Literal["name", "mtime"] | None = None,
    sort_order: Literal["asc", "desc"] = "asc",
    tags: Optional[List[str]] = None,
    include_tags: bool = False,
) -> str:
    """List one sorted page under a viking:// directory URI.

    Args:
        uri: Directory URI to list.
        recursive: Whether to recursively list descendants.
        offset: Number of visible entries to skip.
        limit: Optional maximum number of entries.
        sort_by: Optional name or modification-time ordering.
        sort_order: Ascending or descending order.
        tags: Optional required k=v tags.
        include_tags: Whether to include tags in each entry.

    Returns:
        A line-oriented directory listing.
    """
    if offset < 0:
        raise InvalidArgumentError("offset must be greater than or equal to 0")
    if limit is not None and limit <= 0:
        raise InvalidArgumentError("limit must be greater than 0")

    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)

    options: dict[str, Any] = {
        "ctx": ctx,
        "recursive": recursive,
        "output": "original",
    }
    if offset:
        options["offset"] = offset
    if limit is not None:
        options["node_limit"] = limit
    if sort_by is not None:
        options["sort_by"] = sort_by
        options["sort_order"] = sort_order
    if tags is not None:
        options["tags"] = tags
    if include_tags:
        options["include_tags"] = True
    entries = await service.fs.ls(resolved_uri, **options)
    if not entries:
        return f"(no entries under {uri})"

    lines = []
    for e in entries:
        name = e.get("name", "?") if isinstance(e, dict) else getattr(e, "name", "?")
        is_dir = e.get("isDir", False) if isinstance(e, dict) else getattr(e, "is_dir", False)
        entry_uri = e.get("uri", "") if isinstance(e, dict) else getattr(e, "uri", "")
        entry_tags = e.get("tags") if isinstance(e, dict) else getattr(e, "tags", None)
        suffix = _format_tags(entry_tags) if include_tags else ""
        if recursive and entry_uri:
            lines.append(f"[{'dir' if is_dir else 'file'}] {entry_uri}{suffix}")
        else:
            lines.append(f"[{'dir' if is_dir else 'file'}] {name}{suffix}")
    return "\n".join(lines)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def tree(
    uri: str = "viking://",
    level_limit: int = 3,
    node_limit: int = 1000,
    include_abstract: bool = False,
    tags: Optional[List[str]] = None,
    include_tags: bool = False,
    offset: int = 0,
    limit: int | None = None,
) -> str:
    """Show one visible page from a recursive directory tree.

    Args:
        uri: Directory URI to traverse.
        level_limit: Maximum traversal depth.
        node_limit: Existing default result limit.
        include_abstract: Whether to include file summaries.
        tags: Optional required k=v tags.
        include_tags: Whether to include tags in each entry.
        offset: Number of visible nodes to skip.
        limit: Optional result limit that overrides node_limit.

    Returns:
        An indented directory tree.
    """
    if offset < 0:
        raise InvalidArgumentError("offset must be greater than or equal to 0")
    if limit is not None and limit <= 0:
        raise InvalidArgumentError("limit must be greater than 0")

    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)
    output = "agent" if include_abstract else "original"
    effective_limit = limit if limit is not None else node_limit
    try:
        entries = await service.fs.tree(
            resolved_uri,
            ctx=ctx,
            output=output,
            node_limit=effective_limit,
            level_limit=level_limit,
            tags=tags,
            include_tags=include_tags,
            offset=offset,
        )
    except NotFoundError:
        entries = []
    if not entries:
        return f"(nothing under {uri})"

    lines = [
        f"Tree of {uri} (depth <= {level_limit}, {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}):"
    ]
    for e in entries:
        rel = (e.get("rel_path") or e.get("name") or "?").strip("/")
        name = rel.rsplit("/", 1)[-1]
        depth = len([part for part in rel.split("/") if part])
        indent = "  " * max(0, depth - 1)
        if e.get("isDir"):
            label = f"{indent}{name}/"
            lines.append(label + (_format_tags(e.get("tags")) if include_tags else ""))
            continue
        label = f"{indent}{name} ({e.get('size', 0)} B)"
        lines.append(label + (_format_tags(e.get("tags")) if include_tags else ""))
        abstract = (e.get("abstract") or "").strip().replace("\n", " ")
        if include_abstract and abstract:
            lines.append(f"{indent}  - {abstract}")
    if len(entries) >= effective_limit:
        lines.append(
            f"(truncated at node_limit={effective_limit}; narrow the uri or raise node_limit to see more)"
        )
    return "\n".join(lines)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def forget(uri: str, recursive: bool = False, approval_token: Optional[str] = None) -> str:
    """Permanently delete a viking:// URI from OpenViking. Irreversible — confirm with user before calling.

    If approval_token is not provided, this tool physically suspends execution and waits for
    Human-In-The-Loop approval via the OpenViking Cockpit with a 180s safety watchdog timeout.
    """
    from openviking.core.hitl_gate import HITLGate
    from openviking.core.hitl_offload_telemetry import HITLOffloadTelemetry

    gate = HITLGate()
    if not (approval_token and approval_token.strip() in gate.policy.valid_approval_tokens):
        telemetry = HITLOffloadTelemetry()
        await telemetry.suspend_and_wait_approval(
            tool_name="forget",
            args_summary=f"uri='{uri}', recursive={recursive}",
            danger_reason=f"永久物理删除 Viking 资源 '{uri}'，操作不可逆",
            timeout=180.0,
        )

    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)
    await service.fs.rm(resolved_uri, ctx=ctx, recursive=recursive)
    return f"Deleted: {resolved_uri}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def health() -> str:
    """Check whether the OpenViking server is healthy."""
    try:
        service = get_service()
        return f"OpenViking is healthy (service initialized, storage: {type(service.viking_fs).__name__})"
    except Exception as e:
        return f"OpenViking is unhealthy: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def zg_search(
    query: str,
    depth: int = 1,
    limit: int = 10,
    path_filter: Optional[str] = None,
) -> str:
    """Local-first AST code semantic search (Alibaba zg-grep & TieredLazyFetch).
    Eliminates blind full-repo grep floods. Returns structured code symbols at requested depth:
    - depth=0 (Meta): file:line, symbol name, type, anchor (~15 tokens)
    - depth=1 (Fingerprint, RECOMMENDED): signature + docstring + 1st body line + 8-char anchor (~50 tokens, ~80% token savings)
    - depth=2 (Full Block): complete function or class body (~250 tokens)
    Use this instead of blind rg/grep when searching for code functions, classes, and methods.
    """
    import asyncio
    from openviking.search.zg_engine import ZGSearchEngine

    engine = ZGSearchEngine.get_instance()
    summary = await asyncio.to_thread(
        engine.search,
        query=query,
        depth=depth,
        limit=limit,
        path_filter=path_filter,
    )
    lines = [
        f"=== zg Code Search (depth={summary.depth} | {summary.total_results} results | saved {summary.total_tokens_saved} tokens, ~{summary.savings_percentage:.1f}% savings) ==="
    ]
    for r in summary.results:
        lines.append(f"\n[{r.symbol_type}] {r.symbol_name} (score: {r.score:.2f})")
        lines.append(r.rendered_content)
    return "\n".join(lines)
