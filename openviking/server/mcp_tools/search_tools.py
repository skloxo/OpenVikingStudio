# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _DESTRUCTIVE_TOOL_ANNOTATIONS

import json
from typing import Dict, List, Literal, Optional, Union
from openviking.retrieve.context_assembler import DEFAULT_MAX_TOKENS, AssembleParams, assemble_context
from openviking.server.routers.search import resolve_search_filter
from openviking.utils.tags import normalize_search_tags
from openviking_cli.exceptions import InvalidArgumentError

from openviking.server.mcp_tools.shared import (_READ_ONLY_TOOL_ANNOTATIONS, _get_ctx, _resolve_mcp_workspace_uri, get_service, mcp)


def _format_tags(tags: Optional[List[str]]) -> str:
    normalized = normalize_search_tags(tags, discard_invalid=True)
    return f" tags={json.dumps(normalized, ensure_ascii=False)}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def find(
    query: Optional[Union[str, List[str]]] = None,
    queries: Optional[Union[str, List[str]]] = None,
    target_uri: str = "",
    limit: int = 10,
    min_score: float = 0.35,
    level: Optional[List[int]] = None,
    context_type: Optional[Union[str, List[str]]] = None,
    tags: Optional[List[str]] = None,
    read_content: bool = True,
) -> str:
    """Fast semantic retrieval without session context. Returns ranked memories, resources, and skills with URI, abstract, and score. tags requires every supplied k=v tag."""
    service = get_service()
    ctx = _get_ctx()
    target_q = ""
    for candidate in (query, queries):
        if isinstance(candidate, str) and candidate.strip():
            target_q = candidate.strip()
            break
        elif isinstance(candidate, (list, tuple)) and candidate:
            for item in candidate:
                if isinstance(item, str) and item.strip():
                    target_q = item.strip()
                    break
            if target_q:
                break
    if not target_q:
        return "=== find: No query provided ==="

    if target_uri:
        target_uri = _resolve_mcp_workspace_uri(target_uri, ctx)
    # 扩大底层候选池 (over-fetch)，彻底防止被多篇近期聊天归档挤爆导致有效文档变为 0
    raw_limit = min(max(limit * 2, 16), 30)
    context_filter = resolve_search_filter(
        request_filter=None,
        context_type=context_type,
        since=None,
        until=None,
        time_field=None,
        tags=tags,
    )
    result = await service.search.find(
        query=target_q,
        ctx=ctx,
        target_uri=target_uri,
        limit=raw_limit,
        score_threshold=min_score,
        filter=context_filter,
        level=level,
    )

    # 🛡️ 智能去噪：非明确查询会话归档时，过滤掉 archived_sessions 与流水账
    is_archive_q = any(k in target_q.lower() for k in ["会话", "归档", "上次", "之前", "session", "archive"])
    if not is_archive_q and result:
        if hasattr(result, "resources") and result.resources:
            filtered_res = [r for r in result.resources if "archived_sessions" not in getattr(r, "uri", "") and "staging/" not in getattr(r, "uri", "")]
            # 防空兜底：若过滤后非空，取前 limit 个；若过滤后全空，保留原结果前 limit 个
            result.resources = filtered_res[:limit] if filtered_res else result.resources[:limit]
        if hasattr(result, "memories") and result.memories:
            filtered_mem = [m for m in result.memories if "archived_sessions" not in getattr(m, "uri", "") and "staging/" not in getattr(m, "uri", "")]
            result.memories = filtered_mem[:limit] if filtered_mem else result.memories[:limit]

    return await _format_search_result(result, service=service, ctx=ctx, read_content=read_content, limit=limit)


@mcp.tool(annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def search(
    query: Optional[Union[str, List[str]]] = None,
    queries: Optional[Union[str, List[str]]] = None,
    target_uri: str = "",
    session_id: Optional[str] = None,
    limit: int = 10,
    min_score: Optional[float] = None,
    level: Optional[List[int]] = None,
    context_type: Optional[Union[str, List[str]]] = None,
    tags: Optional[List[str]] = None,
    mode: Literal["list", "context"] = "list",
    query_expansion: Literal["off", "auto"] = "auto",
    max_tokens: int = DEFAULT_MAX_TOKENS,
    quotas: Optional[Dict[str, int]] = None,
    purpose: Optional[Literal["chat", "coding"]] = None,
    detail: Literal["auto", "abstract", "overview", "full"] = "auto",
    detail_by_category: Optional[Dict[str, str]] = None,
    dedup_turns: int = 0,
    exclude_uris: Optional[List[str]] = None,
    peer_scope: Literal["actor", "all"] = "all",
    other_peer_penalty: Optional[float] = None,
    other_peer_penalties: Optional[Dict[str, float]] = None,
    rewrite: Literal["off", "auto"] = "off",
    rewrite_max_bullets: int = 6,
    read_content: bool = False,
) -> str:
    """Deep semantic retrieval with optional session context and intent analysis.

    ``mode="list"`` returns ranked memories, resources, and skills with URI,
    abstract, and score. ``mode="context"`` returns an injection-ready,
    token-budgeted context block and supports category quotas, purpose presets,
    detail tiers, cross-turn deduplication, peer scoping, and optional rewriting.
    ``target_uri`` is only supported in list mode.
    """
    service = get_service()
    ctx = _get_ctx()
    target_q = ""
    for candidate in (query, queries):
        if isinstance(candidate, str) and candidate.strip():
            target_q = candidate.strip()
            break
        elif isinstance(candidate, (list, tuple)) and candidate:
            for item in candidate:
                if isinstance(item, str) and item.strip():
                    target_q = item.strip()
                    break
            if target_q:
                break
    if not target_q:
        return "=== search: No query provided ==="

    context_filter = resolve_search_filter(
        request_filter=None,
        context_type=context_type,
        since=None,
        until=None,
        time_field=None,
        tags=tags,
    )
    if mode == "context":
        if read_content:
            raise InvalidArgumentError("read_content is only supported in mode='list'")
        if target_uri:
            raise InvalidArgumentError("target_uri is not supported in mode='context'")
        if detail != "auto" and detail_by_category:
            raise InvalidArgumentError(
                "detail cannot be combined with detail_by_category in mode='context'"
            )
        if other_peer_penalty is not None and other_peer_penalties:
            raise InvalidArgumentError(
                "other_peer_penalty cannot be combined with other_peer_penalties in mode='context'"
            )
        # Resolve exclusions with the same strictness as the REST search router,
        # so alias URIs match the canonical URIs they are compared against.
        resolved_exclude_uris = [
            _resolve_mcp_workspace_uri(exclude_uri, ctx) for exclude_uri in (exclude_uris or ())
        ]
        result = await assemble_context(
            service=service,
            ctx=ctx,
            params=AssembleParams(
                query=target_q,
                limit=limit,
                score_threshold=min_score,
                filter=context_filter,
                session_id=session_id,
                query_expansion=query_expansion,
                max_tokens=max_tokens,
                quotas=quotas,
                purpose=purpose,
                detail=detail_by_category or (None if detail == "auto" else detail),
                dedup_turns=dedup_turns,
                exclude_uris=resolved_exclude_uris,
                peer_scope=peer_scope,
                other_peer_penalty=other_peer_penalties or other_peer_penalty,
                rewrite=rewrite == "auto",
                rewrite_max_bullets=rewrite_max_bullets,
            ),
        )
        if result.digest.strip():
            return result.digest
        if result.rendered.strip():
            return result.rendered
        return "No matching context found."

    if target_uri:
        target_uri = _resolve_mcp_workspace_uri(target_uri, ctx)
    session = None
    # Intent off: skip session.load — SearchService will not scan session either.
    if session_id and service.search.is_intent_enabled():
        session = service.sessions.session(ctx, session_id)
        await session.load()
    raw_limit = min(max(limit * 2, 16), 30)
    result = await service.search.search(
        query=target_q,
        ctx=ctx,
        target_uri=target_uri,
        session=session,
        limit=raw_limit,
        score_threshold=0.35 if min_score is None else min_score,
        filter=context_filter,
        level=level,
    )
    return await _format_search_result(result, service=service, ctx=ctx, read_content=read_content, limit=limit)


async def _format_search_result(result, *, service, ctx, read_content: bool = False, limit: int = 10) -> str:
    items = []
    fallback_items = []
    for ctx_type, contexts in [
        ("memory", result.memories),
        ("resource", result.resources),
        ("skill", result.skills),
    ]:
        for m in contexts:
            fallback_items.append((ctx_type, m))
            # 🛡️ 物理过滤：排除 archived_sessions 历史会话归档，杜绝二手聊天记录与假路径污染
            if "archived_sessions" in getattr(m, "uri", "") or "staging/" in getattr(m, "uri", ""):
                continue
            items.append((ctx_type, m))

    # 防空兜底：若过滤后全空，回退使用原始条目，绝不向模型返回虚假空列表
    if not items and fallback_items:
        items = fallback_items

    items.sort(key=lambda x: getattr(x[1], "score", 0.0), reverse=True)
    items = items[:limit]

    if not items:
        return "No matching context found."

    contents: dict[str, str] = {}
    if read_content:
        import asyncio

        semaphore = asyncio.Semaphore(5)
        # 保护：只读取 Top 2 文档的全文，过滤带省略号 '...' 的虚拟路径，防止 I/O 风暴与 Token 爆炸
        targets = [m for _, m in items if "..." not in getattr(m, "uri", "")][:2]

        async def _read(uri: str) -> None:
            async with semaphore:
                try:
                    text = await service.fs.read_visible(uri, ctx=ctx)
                    # 保护：单篇正文截断，最多 2500 字符（约 150 行），避免 Token 膨胀
                    if text and len(text) > 2500:
                        text = text[:2500] + "\n\n... (正文已按安全预算截断，如需完整细节可调 read)"
                    contents[uri] = text
                except Exception:
                    pass

        await asyncio.gather(*(_read(m.uri) for m in targets))

    lines = []
    for ctx_type, m in items:
        abstract = (
            getattr(m, "abstract", "") or getattr(m, "overview", "") or "(no abstract)"
        ).strip()
        score = getattr(m, "score", 0.0)
        line = f"- [{ctx_type} {score * 100:.0f}%] {m.uri}\n    {abstract}"
        if m.uri in contents and contents[m.uri]:
            body_lines = "\n    ".join(contents[m.uri].strip().splitlines())
            line += f"\n\n    【文档核心正文内联】:\n    {body_lines}"
        lines.append(line)

    footer = ""
    if read_content and contents:
        footer = "\n\n💡 协同提示：Top 核心文档的正文已直接内联展示在上方，请直接吸收并基于上述事实向用户作答，无需再发起二次 read 工具调用。"
    else:
        footer = "\n\nUse the read tool to expand a URI."

    return (
        f"Found {len(items)} item(s):\n\n"
        + "\n".join(lines)
        + footer
    )
