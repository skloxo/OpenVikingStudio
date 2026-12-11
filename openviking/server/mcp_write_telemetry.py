# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unified FastMCP `tools/call` interceptor and async observability event emitter.

Emits:
1. `mcp.tool_call` on every FastMCP tool invocation (success, tool error, or exception)
   with duration, masked/truncated argument preview, and identity metadata.
2. `context.write` on successful context-write tools (legacy heatmap compatibility).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Optional

from openviking.observability.events import try_publish_event
from openviking.privacy.privacy_masker import get_privacy_masker
from openviking.server.identity import RequestContext

_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|pwd|secret|token|credential|api_key|private_key|authorization)",
    flags=re.IGNORECASE,
)
_MAX_ARG_STR_LEN = 512
_MAX_ARG_ITEMS = 24
_MAX_ARG_DEPTH = 3
_MAX_PREVIEW_BYTES = 2048
_MAX_ERROR_MSG_LEN = 300

_MCP_WRITE_TOOL_OPERATIONS: dict[str, str] = {
    "write": "add_resource",
    "edit": "add_resource",
    "add_resource": "add_resource",
    "valet_handover": "add_resource",
    "link": "add_resource",
    "unlink": "add_resource",
    "tag": "add_resource",
    "remember": "session.commit",
    "store": "session.commit",
    "record_evolution_lesson": "session.commit",
    "file_task_card": "session.commit",
    "resolve_task_card": "session.commit",
    "active_notes_update": "session.commit",
    "auto_onboard_skills": "add_skill",
    "fix_skill": "add_skill",
    "skill_publish": "add_skill",
    "skill_remediate": "add_skill",
}


def context_write_operation_for_mcp_tool(
    tool_name: str,
    arguments: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Return the canonical context-write heatmap bucket for an MCP tool call."""
    raw = str(tool_name or "").strip()
    if not raw:
        return None
    canonical = raw[len("openviking_") :] if raw.startswith("openviking_") else raw
    if canonical == "skills":
        action = str((arguments or {}).get("action") or "").strip().lower()
        return "add_skill" if action == "add" else None
    return _MCP_WRITE_TOOL_OPERATIONS.get(canonical) or _MCP_WRITE_TOOL_OPERATIONS.get(raw)


def _text_indicates_error(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith("Error:") or stripped.startswith("=== remember: No messages"):
        return True
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (TypeError, ValueError):
            return False
        if isinstance(parsed, dict) and str(parsed.get("status") or "").strip().lower() == "error":
            return True
    return False


def is_mcp_tool_result_success(result: Any) -> bool:
    """Return False when a FastMCP tool call result encodes an operational failure."""
    if getattr(result, "isError", False):
        return False
    if isinstance(result, str):
        return not _text_indicates_error(result)
    content = getattr(result, "content", None)
    if isinstance(content, (list, tuple)):
        for item in content:
            text = getattr(item, "text", None)
            if isinstance(text, str) and _text_indicates_error(text):
                return False
    if isinstance(result, (list, tuple)):
        for item in result:
            if isinstance(item, str) and _text_indicates_error(item):
                return False
            text = getattr(item, "text", None)
            if isinstance(text, str) and _text_indicates_error(text):
                return False
    return True


def _canonical_tool_name(tool_name: str) -> str:
    raw = str(tool_name or "").strip()
    if raw.startswith("openviking_"):
        return raw[len("openviking_") :]
    return raw


def _sanitize_value(value: Any, *, masker: Any, depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > _MAX_ARG_STR_LEN:
            trimmed = value[:_MAX_ARG_STR_LEN]
            masked = masker.mask_text(trimmed)
            return f"{masked}...[truncated {len(value) - _MAX_ARG_STR_LEN} chars]"
        return masker.mask_text(value)
    if depth >= _MAX_ARG_DEPTH:
        return f"<{type(value).__name__}>"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= _MAX_ARG_ITEMS:
                out["_omitted_keys"] = len(value) - _MAX_ARG_ITEMS
                break
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                out[key_str] = "***[REDACTED]***"
            else:
                out[key_str] = _sanitize_value(v, masker=masker, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [_sanitize_value(item, masker=masker, depth=depth + 1) for item in value[:_MAX_ARG_ITEMS]]
        if len(value) > _MAX_ARG_ITEMS:
            items.append(f"...[+{len(value) - _MAX_ARG_ITEMS} items]")
        return items
    raw_repr = str(value)
    if len(raw_repr) > _MAX_ARG_STR_LEN:
        raw_repr = raw_repr[:_MAX_ARG_STR_LEN] + "..."
    return masker.mask_text(raw_repr)


def sanitize_mcp_arguments_preview(arguments: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Return a masked, size-bounded preview of MCP tool arguments (<= 2KB JSON)."""
    if not isinstance(arguments, dict) or not arguments:
        return {}
    masker = get_privacy_masker()
    preview = _sanitize_value(arguments, masker=masker, depth=0)
    if not isinstance(preview, dict):
        return {}
    encoded = json.dumps(preview, ensure_ascii=False, default=str).encode("utf-8")
    if len(encoded) <= _MAX_PREVIEW_BYTES:
        return preview
    return {
        "_truncated": True,
        "keys": list(preview.keys())[:_MAX_ARG_ITEMS],
        "preview_bytes": len(encoded),
    }


def _extract_identity_fields(ctx: Optional[RequestContext]) -> dict[str, str]:
    fields: dict[str, str] = {}
    if ctx is None:
        return fields
    user_obj = getattr(ctx, "user", None)
    account_id = getattr(ctx, "account_id", None) or getattr(user_obj, "account_id", None)
    user_id = getattr(user_obj, "user_id", None)
    if account_id:
        fields["account_id"] = str(account_id)
    if user_id:
        fields["user_id"] = str(user_id)
    return fields


def _sanitize_error_message(exc: BaseException) -> str:
    msg = str(exc).strip() or type(exc).__name__
    if len(msg) > _MAX_ERROR_MSG_LEN:
        msg = msg[:_MAX_ERROR_MSG_LEN] + "..."
    return get_privacy_masker().mask_text(msg)


def install_mcp_tool_interceptor(
    tool_manager: Any,
    *,
    get_ctx: Callable[[], Optional[RequestContext]],
) -> None:
    """Wrap `ToolManager.call_tool` to emit `mcp.tool_call` and `context.write` events (Fail-Open)."""
    if getattr(tool_manager, "_write_telemetry_installed", False):
        return

    orig_call_tool = tool_manager.call_tool

    async def _telemetry_call_tool(
        name: str,
        arguments: dict[str, Any],
        context: Any = None,
        convert_result: bool = False,
    ) -> Any:
        t0 = time.perf_counter()
        result: Any = None
        raised_exc: Optional[BaseException] = None
        try:
            result = await orig_call_tool(
                name,
                arguments,
                context=context,
                convert_result=convert_result,
            )
            return result
        except BaseException as exc:
            raised_exc = exc
            raise
        finally:
            try:
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                identity = _extract_identity_fields(get_ctx())
                is_success = raised_exc is None and is_mcp_tool_result_success(result)

                error_type: Optional[str] = None
                error_message: Optional[str] = None
                if raised_exc is not None:
                    error_type = type(raised_exc).__name__
                    error_message = _sanitize_error_message(raised_exc)
                elif not is_success:
                    error_type = "tool_result_error"

                mcp_payload: dict[str, Any] = {
                    "tool_name": str(name or ""),
                    "canonical_tool": _canonical_tool_name(name),
                    "status": "ok" if is_success else "error",
                    "duration_ms": duration_ms,
                    "error_type": error_type,
                    "error_message": error_message,
                    "arguments_preview": sanitize_mcp_arguments_preview(arguments),
                    **identity,
                }
                try_publish_event("mcp.tool_call", mcp_payload)

                if is_success:
                    operation = context_write_operation_for_mcp_tool(name, arguments)
                    if operation:
                        write_payload: dict[str, Any] = {
                            "operation": operation,
                            "tool_name": name,
                            "status": "success",
                            **identity,
                        }
                        try_publish_event("context.write", write_payload)
            except Exception:
                pass

    tool_manager.call_tool = _telemetry_call_tool
    tool_manager._write_telemetry_installed = True


install_mcp_write_telemetry = install_mcp_tool_interceptor
