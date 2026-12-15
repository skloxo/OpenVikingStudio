# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Literal, Optional, Union
from pydantic import BaseModel, Field
from openviking_cli.exceptions import DeadlineExceededError, InvalidArgumentError, NotFoundError

from openviking.server.mcp_tools.shared import (_DESTRUCTIVE_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS, _get_ctx, _resolve_mcp_workspace_uri, get_service, logger, mcp)


import os

_DEFAULT_MCP_WRITE_WAIT_TIMEOUT: float = float(
    os.environ.get("OPENVIKING_MCP_WRITE_WAIT_TIMEOUT", "45.0")
)


class StoreMessage(BaseModel):
    role: Literal["user", "assistant"] = Field(description="Message role")
    content: str = Field(description="Message text content")


@mcp.tool(annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def remember(
    messages: Optional[Union[list[StoreMessage], list[dict]]] = None,
    content: Optional[str] = None,
    message: Optional[str] = None,
) -> str:
    """Store information into OpenViking long-term memory. Use when the user says 'remember this', shares preferences, important facts, or decisions worth persisting."""
    import uuid

    from openviking.message.part import TextPart

    service = get_service()
    ctx = _get_ctx()

    target_msgs: list[StoreMessage] = []
    if messages:
        for m in messages:
            if isinstance(m, StoreMessage):
                target_msgs.append(m)
            elif isinstance(m, dict):
                role = m.get("role", "user")
                c = m.get("content") or m.get("text") or ""
                target_msgs.append(StoreMessage(role=role, content=c))
    elif content or message:
        target_msgs.append(StoreMessage(role="user", content=content or message or ""))

    if not target_msgs:
        return "=== remember: No messages provided to store ==="

    session_id = f"mcp-store-{uuid.uuid4().hex[:12]}"
    session = await service.sessions.get(session_id, ctx, auto_create=True)
    for msg in target_msgs:
        if msg.content:
            add_async = getattr(session, "add_message_async", None)
            if callable(add_async):
                await add_async(msg.role, [TextPart(text=msg.content)])
            else:
                session.add_message(msg.role, [TextPart(text=msg.content)])
    await service.sessions.commit_async(session_id, ctx)
    return f"Stored {len(target_msgs)} message(s) and committed for memory extraction."


@mcp.tool(annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def write(
    uri: str,
    content: str,
    mode: Literal["replace", "append", "create"] = "replace",
    wait: bool = False,
    timeout: Optional[float] = None,
) -> str:
    """Write text to a viking:// file. Use this to save files (notes, profiles, knowledge, state) in OpenViking the same way you would use a working directory. To change part of an existing file, prefer the edit tool over a full rewrite.

    - mode="replace" (default): overwrite the file; creates it and any missing parent directories if needed.
    - mode="create": fail if the file already exists.
    - Any new file (whether created by "replace" or "create") must end in one of: .md .txt .json .yaml .yml .toml .py .js .ts
    - mode="append": append to the end of an existing file; fails if the file does not exist.

    Writable scopes: viking://resources/, viking://user/{user_id}/, viking://agent/. The viking://~ home alias expands to the caller's user root. The managed user subtrees skills/, peers/, privacy/ and sessions/ are read-only. After a write, semantic search indexes refresh in the background; pass wait=true to block until search reflects the change."""
    service = get_service()
    ctx = _get_ctx()
    uri = _resolve_mcp_workspace_uri(uri, ctx)

    # Ingestion Gatekeeper defense (Card-Entropy-01-Gatekeeper)
    from openviking.service.entropy_gatekeeper import EntropyGatekeeper

    gatekeeper_decision = await EntropyGatekeeper.get_instance().evaluate_and_intercept(
        uri=uri,
        content=content,
        ctx=ctx,
    )
    if gatekeeper_decision.action == "noop":
        disk_identical = False
        try:
            existing_doc = await service.fs.read(uri, ctx=ctx)
            existing_content = existing_doc.get("content", "") if isinstance(existing_doc, dict) else str(existing_doc)
            in_hash = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()
            disk_hash = hashlib.sha256(existing_content.strip().encode("utf-8")).hexdigest()
            if in_hash == disk_hash:
                disk_identical = True
        except Exception:
            disk_identical = False

        if disk_identical:
            logger.info(
                "[EntropyGatekeeper][MCP] Intercepted exact bitwise redundant write for %s",
                uri,
            )
            return (
                f"[Entropy Defense] NOOP (指纹秒级印证): 目标节点 {uri} 内容完全一致 (0 字节变动)。"
                f"已拦截物理重复落盘，节约 {gatekeeper_decision.saved_bytes} B。"
            )
        else:
            logger.warning(
                "[EntropyGatekeeper][MCP] Overriding NOOP with physical write for %s: Target file missing or content changed.",
                uri,
            )
            if isinstance(ctx, dict):
                ctx["skip_gatekeeper"] = True
            elif hasattr(ctx, "skip_gatekeeper"):
                setattr(ctx, "skip_gatekeeper", True)

    effective_timeout = (
        timeout if timeout is not None else (_DEFAULT_MCP_WRITE_WAIT_TIMEOUT if wait else None)
    )
    try:
        try:
            result = await service.fs.write(
                uri=uri,
                content=content,
                ctx=ctx,
                mode=mode,
                wait=wait,
                timeout=effective_timeout,
            )
        except NotFoundError:
            if mode != "replace":
                raise
            # Replace doubles as create-or-overwrite so agents can save a new file
            # without first checking whether it exists; strict creation stays
            # available via mode="create".
            result = await service.fs.write(
                uri=uri,
                content=content,
                ctx=ctx,
                mode="create",
                wait=wait,
                timeout=effective_timeout,
            )
    except (DeadlineExceededError, TimeoutError):
        if not wait:
            raise
        written_bytes = len(content.encode("utf-8"))
        logger.warning(
            "[MCP write] Wait timeout after %.1fs for %s (%d bytes already persisted on disk); returning graceful queued hint",
            effective_timeout or 0.0,
            uri,
            written_bytes,
        )
        return (
            f"Wrote {written_bytes} bytes to {uri} (mode={mode}).\n"
            f"Indexing: queued (wait timeout after {effective_timeout:.0f}s; "
            "file persisted on disk, background semantic/vector indexing continues)."
        )
    written = result.get("written_bytes", 0)
    action = result.get("action")
    if action == "noop":
        return (
            f"[Entropy Defense] NOOP (印证去重): 目标节点 {result.get('uri', uri)} 已存在且内容完全一致 (0 字节变动)。"
            f"已拦截物理重复落盘。"
        )
    message = (
        f"Wrote {written} bytes to {result.get('uri', uri)} (mode={result.get('mode', mode)})."
    )
    return message + _indexing_hint(result)


@mcp.tool(annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def edit(
    uri: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
    wait: bool = False,
    timeout: Optional[float] = None,
) -> str:
    """Replace an exact string with new text in an existing viking:// file. Use this for targeted changes instead of rewriting the whole file with the write tool. old_string must match the file's current content exactly, including indentation and newlines; use the read tool first to see it. The edit fails and the file is left unchanged if old_string is not found, or if it matches more than once and replace_all is false (pass more surrounding context to make it unique, or set replace_all=true to replace every occurrence). Pass new_string="" to delete old_string.

    Editing a memory file preserves its metadata; after an edit, search indexes refresh in the background (pass wait=true to block until search reflects the change)."""
    service = get_service()
    ctx = _get_ctx()
    uri = _resolve_mcp_workspace_uri(uri, ctx)

    if not old_string:
        raise InvalidArgumentError("old_string must not be empty")
    try:
        current = await service.fs.read_visible(uri, ctx=ctx)
    except (NotFoundError, FileNotFoundError) as exc:
        raise NotFoundError(uri, "file") from exc
    occurrences = current.count(old_string)
    if occurrences == 0:
        raise InvalidArgumentError(
            f"old_string not found in {uri}. "
            "Re-read the file with the read tool to get its current content."
        )
    if occurrences > 1 and not replace_all:
        raise InvalidArgumentError(
            f"old_string matches {occurrences} locations in {uri}. "
            "Include more surrounding context to make it unique, or set replace_all=true."
        )
    updated = current.replace(old_string, new_string)
    if updated == current:
        return f"No changes: {uri} already matches the requested edit."
    effective_timeout = (
        timeout if timeout is not None else (_DEFAULT_MCP_WRITE_WAIT_TIMEOUT if wait else None)
    )
    try:
        result = await service.fs.write(
            uri=uri,
            content=updated,
            ctx=ctx,
            mode="replace",
            wait=wait,
            timeout=effective_timeout,
        )
    except (DeadlineExceededError, TimeoutError):
        if not wait:
            raise
        written_bytes = len(updated.encode("utf-8"))
        logger.warning(
            "[MCP edit] Wait timeout after %.1fs for %s (%d bytes already persisted on disk); returning graceful queued hint",
            effective_timeout or 0.0,
            uri,
            written_bytes,
        )
        return (
            f"Edited {uri} ({written_bytes} bytes written).\n"
            f"Indexing: queued (wait timeout after {effective_timeout:.0f}s; "
            "file persisted on disk, background semantic/vector indexing continues)."
        )
    written = result.get("written_bytes", 0)
    message = f"Edited {result.get('uri', uri)} ({written} bytes written)."
    return message + _indexing_hint(result)


def _indexing_hint(result: Dict[str, Any]) -> str:
    semantic = result.get("semantic_status")
    vector = result.get("vector_status")
    parts = [f"semantic={semantic}", f"vector={vector}"]
    if result.get("overview_status") is not None:
        parts.append(f"overview={result['overview_status']}")
    hint = f"\nIndexing: {', '.join(parts)}."
    if "queued" in (semantic, vector):
        hint += " Search indexes update in the background; pass wait=true if a follow-up search must see this change immediately."
    return hint
