# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS, _resolve_mcp_workspace_uri

import json
from typing import List, Optional, Union
from openviking.core.path_variables import resolve_path_variables

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_link(
    from_uri: str = "",
    to_uris: Union[str, List[str]] = "",
    reason: str = "",
    link_type: str = "related_to",
    weight: float = 1.0,
    supersede_existing: bool = False,
    source: str = "",
    target: str = "",
) -> str:
    """建立记忆或资源节点间的拓扑关联边。支持 supersede_existing=True 自动非破坏性失效同类型旧边。"""
    import json
    from openviking.storage.relations_store import RelationStore
    service = get_service()
    ctx = _get_ctx()
    eff_from = resolve_path_variables(from_uri or source)
    raw_to = to_uris or target
    if not eff_from or not raw_to:
        return json.dumps({"status": "error", "error": "link requires source/from_uri and target/to_uris"}, ensure_ascii=False)
    eff_to = [resolve_path_variables(u) for u in raw_to] if isinstance(raw_to, list) else resolve_path_variables(raw_to)
    try:
        if hasattr(service, "relations") and service.relations:
            await service.relations.link(
                eff_from,
                eff_to,
                ctx=ctx,
                reason=reason,
                link_type=link_type,
                weight=weight,
                supersede_existing=supersede_existing,
            )
        else:
            store = RelationStore.get_instance()
            if isinstance(eff_to, list):
                store.add_links_batch(eff_from, eff_to, reason=reason, link_type=link_type, weight=weight)
            elif supersede_existing:
                store.supersede_relation(eff_from, eff_to, link_type=link_type, reason=reason, weight=weight)
            else:
                store.add_link(eff_from, eff_to, reason=reason, link_type=link_type, weight=weight)
        return json.dumps({"status": "ok", "message": f"Linked {eff_from} -> {eff_to}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_get_relations(
    uri: str,
    as_of: Optional[float] = None,
    include_invalid: bool = False,
) -> str:
    """查询指定记忆或资源节点的出向关联图谱（默认仅返回现行有效边，支持 as_of 时点回溯与 include_invalid 审计）。"""
    import json
    from openviking.storage.relations_store import RelationStore
    service = get_service()
    ctx = _get_ctx()
    eff_uri = resolve_path_variables(uri)
    try:
        if hasattr(service, "relations") and service.relations:
            res = await service.relations.relations(
                eff_uri, ctx=ctx, as_of=as_of, include_invalid=include_invalid
            )
        else:
            store = RelationStore.get_instance()
            res = store.get_outbound(eff_uri, as_of=as_of, include_invalid=include_invalid)
        return json.dumps({"status": "ok", "result": res}, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_unlink(
    from_uri: str = "",
    to_uri: str = "",
    dry_run: bool = False,
    source: str = "",
    target: str = "",
) -> str:
    """解绑记忆或资源节点间的关联边（默认非破坏性失效，支持 dry_run=True 预演影响面）。"""
    import json
    from openviking.service.blast_radius import analyze_blast_radius
    from openviking.storage.relations_store import RelationStore
    service = get_service()
    ctx = _get_ctx()
    eff_from = resolve_path_variables(from_uri or source)
    eff_to = resolve_path_variables(to_uri or target)
    if not eff_from or not eff_to:
        return json.dumps({"status": "error", "error": "unlink requires from_uri and to_uri"}, ensure_ascii=False)
    try:
        if dry_run:
            report = analyze_blast_radius([eff_from, eff_to], operation="unlink").to_dict()
            return json.dumps({"status": "dry_run", "blast_radius": report}, ensure_ascii=False, indent=2)
        if hasattr(service, "relations") and service.relations:
            await service.relations.unlink(eff_from, eff_to, ctx=ctx)
        else:
            store = RelationStore.get_instance()
            store.invalidate_link(eff_from, eff_to, reason="unlinked")
        return json.dumps({"status": "ok", "message": f"Unlinked {eff_from} -> {eff_to}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_plan_blast_radius(
    uris: List[str],
    operation: str = "archive",
    max_affected: int = 10,
) -> str:
    """只读预演批量图谱/记忆变更（archive/delete/mv/unlink/supersede）的爆炸半径与强约束断链风险。"""
    import json
    from openviking.service.blast_radius import analyze_blast_radius
    service = get_service()
    eff_uris = [resolve_path_variables(u) for u in uris if u]
    try:
        if hasattr(service, "relations") and service.relations:
            report = service.relations.preview_blast_radius(
                eff_uris, operation=operation, max_affected=max_affected
            )
        else:
            report = analyze_blast_radius(
                eff_uris, operation=operation, max_affected=max_affected
            ).to_dict()
        return json.dumps({"status": "ok", "blast_radius": report}, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_tag(
    target_uri: str,
    action: str = "get",
    tags: str = "",
) -> str:
    """标签管理：获取、设置或移除指定资源的语义标签。"""
    import json
    service = get_service()
    ctx = _get_ctx()
    resolved_uri = _resolve_mcp_workspace_uri(target_uri, ctx)
    act = action.lower().strip()
    try:
        if act == "get":
            meta = await service.fs.stat(resolved_uri, ctx=ctx)
            current_tags = meta.get("tags", [])
            return json.dumps({"status": "ok", "uri": resolved_uri, "tags": current_tags}, ensure_ascii=False)
        elif act in ("set", "add"):
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
            await service.fs.set_tags(resolved_uri, tag_list, ctx=ctx)
            return json.dumps({"status": "ok", "uri": resolved_uri, "tags": tag_list}, ensure_ascii=False)
        elif act == "remove":
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
            meta = await service.fs.stat(resolved_uri, ctx=ctx)
            current_tags = [t for t in meta.get("tags", []) if t not in tag_list]
            await service.fs.set_tags(resolved_uri, current_tags, ctx=ctx)
            return json.dumps({"status": "ok", "uri": resolved_uri, "tags": current_tags}, ensure_ascii=False)
        return json.dumps({"status": "error", "error": f"Invalid action: {action}. Expected: get | set | remove"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
