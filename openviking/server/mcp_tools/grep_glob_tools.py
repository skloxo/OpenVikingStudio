# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from typing import List, Optional

from openviking.server.mcp_tools.search_tools import _format_tags
from openviking.server.mcp_tools.shared import (
    _READ_ONLY_TOOL_ANNOTATIONS,
    _get_ctx,
    _resolve_mcp_workspace_uri,
    get_service,
    mcp,
)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def grep(
    uri: str,
    pattern: str | list[str],
    case_insensitive: bool = False,
    node_limit: int = 10,
    before_context: int = 0,
    after_context: int = 0,
    context_lines: int = 0,
    tags: Optional[List[str]] = None,
    include_tags: bool = False,
) -> str:
    """Search content in viking:// files using regex patterns (like grep). Supports multiple patterns searched concurrently. tags requires every supplied k=v tag; include_tags adds tags to each matched URI. Use this for exact text matching; use the search tool for semantic retrieval."""
    import asyncio

    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)
    patterns = [pattern] if isinstance(pattern, str) else pattern
    semaphore = asyncio.Semaphore(10)

    eff_before = max(0, before_context if before_context > 0 else context_lines)
    eff_after = max(0, after_context if after_context > 0 else context_lines)

    async def _grep_one(p: str) -> tuple[str, list[dict]]:
        async with semaphore:
            try:
                result = await service.fs.grep(
                    resolved_uri,
                    p,
                    ctx=ctx,
                    case_insensitive=case_insensitive,
                    node_limit=node_limit,
                    before_context=eff_before,
                    after_context=eff_after,
                    tags=tags,
                    include_tags=include_tags,
                )
                return (p, result.get("matches", []))
            except Exception:
                return (p, [])

    results = await asyncio.gather(*[_grep_one(p) for p in patterns])

    merged: dict[str, list[dict]] = {}
    tags_by_uri: dict[str, List[str]] = {}
    total = 0
    for p, matches in results:
        total += len(matches)
        for m in matches:
            m_uri = m.get("uri", "?")
            if include_tags:
                tags_by_uri[m_uri] = m.get("tags", [])
            merged.setdefault(m_uri, []).append({**m, "_pattern": p})

    if not merged:
        return f"No matches found for pattern(s): {', '.join(patterns)}"

    lines = [f"Found {total} match(es) across {len(patterns)} pattern(s):"]
    has_context = eff_before > 0 or eff_after > 0
    for m_uri, hits in merged.items():
        hits.sort(key=lambda x: int(x.get("line", 0)) if str(x.get("line", "")).isdigit() else 0)
        tag_suffix = _format_tags(tags_by_uri.get(m_uri)) if include_tags else ""
        lines.append(f"\n{m_uri}{tag_suffix}")
        for match in hits:
            line_no = match.get("line", "?")
            content = match.get("content", "")
            p = match.get("_pattern", "")
            if has_context:
                for ctx_line in match.get("before_context", []):
                    lines.append(f"  L{ctx_line.get('line', '?')}- {ctx_line.get('content', '')}")
                lines.append(f"  L{line_no}: [{p}] {content}")
                for ctx_line in match.get("after_context", []):
                    lines.append(f"  L{ctx_line.get('line', '?')}- {ctx_line.get('content', '')}")
            else:
                lines.append(f"  L{line_no} [{p}]: {content}")
    return "\n".join(lines)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def glob(
    pattern: str,
    uri: str = "viking://",
    node_limit: int = 100,
    tags: Optional[List[str]] = None,
    include_tags: bool = False,
) -> str:
    """Find viking:// files matching a glob pattern (e.g. **/*.md, *.py). tags requires every supplied k=v tag; include_tags adds tags to each matched URI. Use this for filename matching; use the search tool for content-based retrieval."""
    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)

    try:
        result = await service.fs.glob(
            pattern,
            ctx=ctx,
            uri=resolved_uri,
            node_limit=node_limit,
            tags=tags,
            include_tags=include_tags,
        )
    except Exception as e:
        return f"Error: {e}"

    matches = result.get("matches", [])
    if not matches:
        return f"No files found matching: {pattern}"

    lines = [f"Found {len(matches)} file(s):"]
    for m in matches:
        m_uri = m.get("uri", str(m)) if isinstance(m, dict) else str(m)
        tag_suffix = _format_tags(m.get("tags")) if (include_tags and isinstance(m, dict)) else ""
        lines.append(f"  {m_uri}{tag_suffix}")
    return "\n".join(lines)
