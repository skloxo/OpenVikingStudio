# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS

import json
from typing import List

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_tool_result_read(
    ref: str = "",
    session_id: str = "",
    tool_result_id: str = "",
    offset: int = 0,
    limit: int = 20_000,
) -> str:
    """Read an externalized tool result by character range (Unicode code points)."""
    import json
    service = get_service()
    ctx = _get_ctx()
    if ref and not tool_result_id:
        parts = ref.rstrip("/").split("/")
        if len(parts) >= 2 and parts[-2] == "tool-results":
            tool_result_id = parts[-1]
            if not session_id and len(parts) >= 4 and parts[-4] == "sessions":
                session_id = parts[-3]
    if not session_id:
        session_id = "default"
    try:
        session = await service.sessions.get(session_id, ctx, auto_create=False)
        res = await session.read_tool_result(tool_result_id, offset=offset, limit=limit)
        return json.dumps({"status": "ok", "result": res}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_tool_result_search(
    query: str,
    ref: str = "",
    session_id: str = "",
    tool_result_id: str = "",
    limit: int = 20,
    context_chars: int = 300,
) -> str:
    """Search within an externalized tool result for query terms and snippets."""
    import json
    service = get_service()
    ctx = _get_ctx()
    if ref and not tool_result_id:
        parts = ref.rstrip("/").split("/")
        if len(parts) >= 2 and parts[-2] == "tool-results":
            tool_result_id = parts[-1]
            if not session_id and len(parts) >= 4 and parts[-4] == "sessions":
                session_id = parts[-3]
    if not session_id:
        session_id = "default"
    try:
        session = await service.sessions.get(session_id, ctx, auto_create=False)
        res = await session.search_tool_result(tool_result_id, query=query, limit=limit, context_chars=context_chars)
        return json.dumps({"status": "ok", "result": res}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_tool_result_list(
    session_id: str = "default",
    tool_name: str = "",
    limit: int = 50,
) -> str:
    """List all externalized tool results for a session."""
    import json
    service = get_service()
    ctx = _get_ctx()
    try:
        session = await service.sessions.get(session_id or "default", ctx, auto_create=False)
        res = await session.list_tool_results(tool_name=tool_name or None, limit=limit)
        return json.dumps({"status": "ok", "result": res}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_content_reduce(
    content: str,
    target_type: str = "AUTO",
    rate: float = 0.5,
    threshold: float = 0.35,
    source_uri: str = "",
) -> str:
    """通用多模态内容脱水压缩引擎 (Card-190 SSOT)。
    
    统一收敛代码 AST (TokenShift)、技能六元组 (SkillZip) 与文本 Markdown (WikiDehydration)。
    具备类型自嗅探 (AUTO/CODE/SKILL/TEXT)、Fail-Open 物理兜底保证与多维审计留痕。
    
    Args:
        content: 待压缩的原始文本/代码/技能内容。
        target_type: 内容类型，支持 'AUTO', 'CODE', 'SKILL', 'TEXT'。默认 'AUTO'。
        rate: 压缩率目标 (0.1 ~ 0.9)，默认 0.5。
        threshold: 语义重要度保留阈值 (0.0 ~ 1.0)，默认 0.35。
        source_uri: 资源标识或文件路径 (可选)，用于溯源。
    
    Returns:
        JSON 格式压缩结果，包含 reduced_content, original_tokens, reduced_tokens, compression_ratio, engine_used。
    """
    import json
    from openviking.service.universal_reducer import (
        ReductionMode,
        UniversalContentReducer,
        UniversalReduceRequest,
    )
    try:
        clean_type = (target_type or "auto").lower()
        mode_val = (
            ReductionMode(clean_type)
            if clean_type in ("auto", "code", "skill", "text")
            else ReductionMode.AUTO
        )
        req = UniversalReduceRequest(
            content=content,
            mode=mode_val,
            target_ratio=rate,
        )
        res = UniversalContentReducer.get_instance().reduce(req)
        return json.dumps(res.model_dump(), ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({
            "reduced_content": content,
            "original_tokens": len(content.split()),
            "reduced_tokens": len(content.split()),
            "compression_ratio": 1.0,
            "engine_used": "fail_open_fallback",
            "error": str(e),
        }, ensure_ascii=False, indent=2)
