# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Usage/Audit projection helper for FastMCP `mcp.tool_call` events."""

from __future__ import annotations

import json
from typing import Any

from openviking.observability.events import ObservabilityEvent
from openviking.privacy.privacy_masker import get_privacy_masker

_MAX_MCP_DETAILS_BYTES = 2048
_MAX_MCP_ERROR_LEN = 300


def _serialize_mcp_details(
    *,
    tool_name: str,
    canonical_tool: str,
    raw_arguments: Any,
) -> str:
    masker = get_privacy_masker()
    masked_args = masker.mask_dict(raw_arguments) if isinstance(raw_arguments, dict) else {}
    details: dict[str, Any] = {
        "tool_name": tool_name,
        "canonical_tool": canonical_tool,
        "arguments": masked_args,
    }
    encoded = json.dumps(details, ensure_ascii=False, default=str)
    if len(encoded.encode("utf-8")) <= _MAX_MCP_DETAILS_BYTES:
        return encoded
    compact = {
        "tool_name": tool_name,
        "canonical_tool": canonical_tool,
        "arguments": {
            "_truncated": True,
            "keys": list(masked_args.keys())[:24] if isinstance(masked_args, dict) else [],
            "preview_bytes": len(encoded.encode("utf-8")),
        },
    }
    return json.dumps(compact, ensure_ascii=False, default=str)


def project_mcp_tool_call(
    event: ObservabilityEvent,
    *,
    created_at: str,
    audit_rows: list[tuple],
    touched_audit_accounts: set[str],
    normalize_identity: Any,
    safe_float: Any,
) -> None:
    """Project one `mcp.tool_call` event into `request_audit` with defensive masking."""
    payload = event.payload
    tool_name = str(payload.get("tool_name") or "").strip()
    canonical_tool = str(payload.get("canonical_tool") or "").strip()
    if not canonical_tool:
        canonical_tool = (
            tool_name[len("openviking_") :] if tool_name.startswith("openviking_") else tool_name
        ) or "unknown"
    if not tool_name:
        tool_name = canonical_tool

    audit_account = normalize_identity(
        payload.get("account_id") or event.account_id,
        unknown=True,
    )
    audit_user = normalize_identity(payload.get("user_id") or event.user_id) or None
    status_str = str(payload.get("status") or "ok").strip().lower()
    is_ok = status_str in ("ok", "success")
    status_code = 200 if is_ok else 500
    duration_ms = max(safe_float(payload.get("duration_ms")), 0.0)

    error_code: str | None = None
    error_message: str | None = None
    if not is_ok:
        error_code = str(payload.get("error_type") or "MCP_TOOL_ERROR")
        raw_msg = str(payload.get("error_message") or "").strip()
        if raw_msg:
            if len(raw_msg) > _MAX_MCP_ERROR_LEN:
                raw_msg = raw_msg[:_MAX_MCP_ERROR_LEN] + "..."
            error_message = get_privacy_masker().mask_text(raw_msg)

    raw_args = payload.get("arguments_preview")
    if raw_args is None:
        raw_args = payload.get("arguments")
    error_details = _serialize_mcp_details(
        tool_name=tool_name,
        canonical_tool=canonical_tool,
        raw_arguments=raw_args,
    )

    audit_rows.append(
        (
            payload.get("request_id") or event.request_id,
            audit_account,
            audit_user,
            "MCP",
            f"/mcp/{canonical_tool}",
            "mcp",
            status_code,
            duration_ms,
            error_code,
            error_message,
            error_details,
            created_at,
        )
    )
    touched_audit_accounts.add(audit_account)
