# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _resolve_mcp_workspace_uri
from openviking.server.mcp_tools.search_tools import _format_search_result

import json
from pathlib import Path
from openviking.server.identity import RequestContext

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


def _safe_resolve_target_uri(target_uri: str, ctx: RequestContext) -> str:
    """容错解析 target_uri：兼容本地物理文件与标准 viking://resources/... 格式。"""
    raw = (target_uri or "").strip()
    if not raw:
        return ""
    from pathlib import Path
    p = Path(raw)
    if p.exists() and p.is_file():
        return str(p)
    if not raw.startswith("viking://"):
        raw = f"viking://resources/{raw.lstrip('/')}"
    try:
        return _resolve_mcp_workspace_uri(raw, ctx)
    except Exception:
        return raw


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_code_outline(target_uri: str) -> str:
    """提取代码或知识文件的符号结构大纲（函数、类、主要章节等）。"""
    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _safe_resolve_target_uri(target_uri, ctx)
    try:
        overview_data = await service.fs.overview(resolved_uri, ctx=ctx)
        if isinstance(overview_data, str) and overview_data.strip():
            return overview_data
        elif isinstance(overview_data, dict):
            import json
            return json.dumps(overview_data, ensure_ascii=False, indent=2)
    except Exception:
        pass
    try:
        text = await service.fs.read_visible(resolved_uri, ctx=ctx)
        lines = text.splitlines()[:100]
        return "\n".join(lines)
    except Exception as e:
        return f"Error reading outline for {target_uri}: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_code_search(query: str, target_uri: str = "viking://") -> str:
    """基于 AST 与语义检索代码符号（函数、类、变量等）。"""
    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(target_uri, ctx) if target_uri and target_uri != "viking://" else ""
    try:
        results = await service.search.find(query=query, target_uri=resolved_uri or "", ctx=ctx)
        if hasattr(results, "resources") or hasattr(results, "memories"):
            return await _format_search_result(results, service=service, ctx=ctx, limit=10)
        import json
        return json.dumps(results, ensure_ascii=False, indent=2) if results else f"No code symbols found for '{query}'"
    except Exception as e:
        return f"Error searching code: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_code_expand(target_uri: str, symbol: str = "") -> str:
    """返回文件源码或指定符号的完整实现切片。"""
    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(target_uri, ctx)
    try:
        content = await service.fs.read_visible(resolved_uri, ctx=ctx)
        if not symbol or not symbol.strip():
            return content
        sym = symbol.strip()
        lines = content.splitlines()
        matched_idx = -1
        for idx, line in enumerate(lines):
            if sym in line:
                matched_idx = idx
                break
        if matched_idx >= 0:
            start_line = max(0, matched_idx - 10)
            end_line = min(len(lines), matched_idx + 60)
            slice_lines = lines[start_line:end_line]
            return f"=== Symbol '{sym}' slice ({start_line+1}-{end_line}) ===\n" + "\n".join(slice_lines)
        return content
    except Exception as e:
        return f"Error expanding symbol in {target_uri}: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_diff(source_uri: str, target_uri: str) -> str:
    """纯 Python 快速比对两个资源或文件的内容差异 (Unified Diff)，零外部依赖。"""
    import difflib
    from pathlib import Path
    service = get_service()
    ctx = _get_ctx()

    async def _get_text(uri_or_path: str) -> str:
        from openviking.storage.sqlite_base import get_openviking_data_dir

        if uri_or_path.startswith("viking://"):
            resolved = _safe_resolve_target_uri(uri_or_path, ctx)
            try:
                return await service.fs.read_visible(resolved, ctx=ctx)
            except Exception:
                return ""

        allowed_root = Path(get_openviking_data_dir()).resolve()
        candidate = Path(uri_or_path).resolve()
        if not candidate.is_relative_to(allowed_root):
            raise PermissionError(
                f"Access denied: path '{uri_or_path}' is outside allowed data root."
            )
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
        return ""

    text1 = await _get_text(source_uri)
    text2 = await _get_text(target_uri)
    diff_lines = list(
        difflib.unified_diff(
            text1.splitlines(keepends=True),
            text2.splitlines(keepends=True),
            fromfile=source_uri,
            tofile=target_uri,
        )
    )
    if not diff_lines:
        return f"=== diff: No differences found between {source_uri} and {target_uri} ==="
    return "".join(diff_lines)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_smart_read(
    query: str,
    level: int = 1,
    limit: int = 3,
    score_threshold: float = 0.0,
) -> str:
    """智能读取：语义检索与多级内容聚合。支持 L0(摘要)、L1(概览结构)、L2(全文切片)。"""
    service = get_service()
    ctx = _get_ctx()
    try:
        search_res = await service.search.find(query=query, limit=limit, ctx=ctx)
        items = []
        for ctx_type, group in [("memory", getattr(search_res, "memories", [])),
                                ("resource", getattr(search_res, "resources", [])),
                                ("skill", getattr(search_res, "skills", []))]:
            for item in group:
                score = getattr(item, "score", 0.0)
                if score >= score_threshold:
                    items.append((ctx_type, item, score))
        items.sort(key=lambda x: x[2], reverse=True)
        items = items[:limit]
        if not items:
            return f"=== smart_read: No matching context found for '{query}' ==="

        output_parts = [f"=== smart_read (Level {level}) for '{query}': {len(items)} hits ==="]
        for ctype, m, score in items:
            uri = getattr(m, "uri", "unknown")
            abstract = getattr(m, "abstract", "") or "(no abstract)"
            if level == 0:
                output_parts.append(f"[{ctype}] {uri} (score: {score:.2f})\nAbstract: {abstract}\n")
            elif level == 1:
                overview = ""
                try:
                    overview = await service.fs.overview(uri, ctx=ctx)
                except Exception:
                    overview = abstract
                output_parts.append(f"[{ctype}] {uri} (score: {score:.2f})\nOverview: {overview}\n")
            else:
                content = ""
                try:
                    content = await service.fs.read_visible(uri, ctx=ctx)
                    if len(content) > 3000:
                        content = content[:3000] + "\n... (truncated)"
                except Exception:
                    content = abstract
                output_parts.append(f"[{ctype}] {uri} (score: {score:.2f})\nContent:\n{content}\n")
        return "\n".join(output_parts)
    except Exception as e:
        return f"Error executing smart_read: {e}"
