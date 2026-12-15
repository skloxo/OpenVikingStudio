# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import get_server_config

import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote
from openviking.core.path_variables import resolve_path_variables
from openviking.core.uri_validation import validate_content_target_uri
from openviking.parse.mode import ParseMode, normalize_parse_mode
from openviking.resource.processing_mode import DEFAULT_PROCESSING_MODE, ProcessingMode
from openviking.server.local_input_guard import TEMP_FILE_ID_RE, is_remote_resource_source
from openviking.server.upload_token_store import upload_token_store
from openviking_cli.exceptions import InvalidArgumentError, PermissionDeniedError

from openviking.server.mcp_tools.shared import (_OPEN_WORLD_DESTRUCTIVE_TOOL_ANNOTATIONS, TempUploadStore, _get_ctx, _resolve_mcp_workspace_uri, get_service, ingest_temp_upload, logger, mcp)
from openviking.server.mcp_tools.watch_tools import (_maybe_sitemap_hint, _resolve_public_base_url)
from openviking.server.mcp_tools.write_tools import _indexing_hint


_DEFAULT_UPLOAD_TTL_SECONDS = 600


@mcp.tool(annotations=_OPEN_WORLD_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def add_resource(
    path: str = "",
    temp_file_id: str = "",
    add_type: str = "",
    description: str = "",
    watch_interval: float = 0,
    processing_mode: ProcessingMode = DEFAULT_PROCESSING_MODE,
    to: str = "",
    parent: str = "",
    tags: Optional[list[str]] = None,
    tag_mode: str = "replace",
    args: Optional[dict[str, Any]] = None,
) -> str:
    """Add a resource to OpenViking. Asynchronous — processing happens in the background.

    Remote URL: pass ``path`` as an http(s)://, git@, ssh://, or git:// URL. A sitemap /
    RSS / Atom URL ingests the WHOLE site as one resource tree; pass ``args={"site": true}``
    to force whole-site ingestion from a bare domain.

    Local file: pass ``path`` as a filesystem path (e.g. ``/tmp/foo.pdf``). The response is an
    upload instruction — HTTP POST the file to the returned URL and the server ingests it
    automatically; you do NOT need to call this tool again.

    Args:
        path: Remote URL or local filesystem path. Required unless ``temp_file_id`` is set.
        temp_file_id: Server-minted upload id from a prior signed local-file upload.
        add_type: Explicit Connector source type (e.g. "tos", "git"). When set, the
            request routes through the Connector integration (must be enabled
            server-side) and ``path`` is sent verbatim — never treated as a local
            file. Requires an exact ``to`` target and cannot be combined with
            ``temp_file_id`` or ``parent``. Leave empty for the default path-probing
            behavior.
        description: Optional human-readable reason for adding the resource.
        watch_interval: Auto-refresh cadence in minutes. 0 = no watch. Prefer >=1440 (24h)
            unless the source changes faster — every refresh re-embeds the whole resource.
            Only applies to remote-URL invocations.
        processing_mode: "semantic_and_vectors" for normal semantic processing, or
            "vectors_only" to skip semantic understanding and only build vector indexes.
        to: Target URI under viking://resources/ (e.g. "viking://resources/volcengine/OpenViking").
            Required when ``add_type`` is set; otherwise leave empty to derive a URI
            from the source.
        parent: Parent URI under viking://resources/ for remote imports. Mutually exclusive
            with ``to`` and not supported when ``add_type`` is set.
        tags: Optional explicit k=v retrieval tags to apply after ingestion.
        tag_mode: Tag update mode, "replace" or "append". Defaults to "replace".
        args: Parser-specific options, e.g. {"auth_config": {"token": "..."}}
            for native HTTPS Git imports and watches, {"feishu_access_token": "..."}
            for Feishu imports, {"site": true} for whole-site ingestion, or
            {"parse_mode": "no_split"} to keep each parsed document body in one file.
    """
    from openviking.server.local_input_guard import require_remote_resource_source

    service = get_service()
    ctx = _get_ctx()

    try:
        to = resolve_path_variables(to).strip() if to else ""
        if to:
            to = validate_content_target_uri(to, ctx, kind="resource", field_name="to")
        parent = resolve_path_variables(parent).strip() if parent else ""
        if parent:
            parent = validate_content_target_uri(
                parent,
                ctx,
                kind="resource",
                field_name="parent",
            )
    except (InvalidArgumentError, PermissionDeniedError) as exc:
        return f"Error: {exc}"

    try:
        mode = normalize_parse_mode((args or {}).get("parse_mode", ParseMode.DEFAULT))
    except InvalidArgumentError as exc:
        return f"Error: {exc}"

    if watch_interval < 0:
        return (
            "Error: watch_interval must be >= 0. Use 0 for one-shot add (no watch); "
            "use a positive number of minutes (>=1440 recommended) to subscribe to auto-refresh."
        )

    add_type = add_type.strip()
    if add_type and temp_file_id:
        return "Error: add_type cannot be combined with temp_file_id."
    if add_type and not path:
        return "Error: add_type requires 'path'."
    if add_type and parent:
        return "Error: add_type cannot be combined with parent."
    if add_type and not to:
        return "Error: add_type requires an exact 'to' target."

    # Branch 1: ingest by temp_file_id. Kept for backward compat / REST-style use — the
    # signed upload now auto-ingests server-side, so agents no longer need this second leg.
    if temp_file_id:
        from openviking.server.config import ServerConfig

        server_config = get_server_config() or ServerConfig()
        store = TempUploadStore.build(server_config)
        try:
            result = await ingest_temp_upload(
                store,
                temp_file_id,
                ctx,
                to=to,
                parent=parent,
                reason=description,
                args=args,
                processing_mode=processing_mode,
                tags=tags,
                tag_mode=tag_mode,
            )
        except (PermissionDeniedError, InvalidArgumentError) as exc:
            return f"Error: {exc}"
        except Exception as exc:
            return f"Error adding resource: {exc}"
        # add_resource returns a business-error dict (no raise) for parse/finalize failures;
        # surface it instead of reporting a false success.
        if isinstance(result, dict) and result.get("status") == "error":
            errors = result.get("errors")
            detail = (
                result.get("message")
                or (errors[0] if isinstance(errors, list) and errors else None)
                or "resource processing failed"
            )
            return f"Error adding resource: {detail}"
        root_uri = result.get("root_uri", "") if isinstance(result, dict) else ""
        return (
            f"Resource added: {root_uri}"
            if root_uri
            else "Resource added (processing in background)."
        )

    if not path:
        return "Error: provide either 'path' (remote URL or local file) or 'temp_file_id'."

    # Branch 2: agent passed a temp_file_id-shaped string as `path` — guide them
    if TEMP_FILE_ID_RE.match(path):
        return (
            f"Error: '{path}' looks like a temp_file_id, not a path. "
            f'Pass it as the temp_file_id kwarg: add_resource(temp_file_id="{path}")'
        )

    # Branch 3: remote URL, or an explicitly declared Connector source type
    # (declared requests are delegated or rejected server-side, never resolved
    # as local paths)
    if add_type or is_remote_resource_source(path):
        try:
            path = require_remote_resource_source(
                path, declared_connector_add_type=add_type or None
            )
            result = await service.resources.add_resource(
                path=path,
                ctx=ctx,
                add_type=add_type or None,
                to=to or None,
                parent=parent or None,
                reason=description,
                wait=False,
                watch_interval=watch_interval,
                processing_mode=processing_mode,
                enforce_public_remote_targets=True,
                args=args,
                tags=tags,
                tag_mode=tag_mode,
            )
        except Exception as exc:
            return f"Error adding resource: {exc}"
        root_uri = result.get("root_uri", "")
        task_id = result.get("task_id", "")
        if watch_interval > 0:
            watch_suffix = f" (watch enabled, refresh every {watch_interval:g} minute(s))"
        else:
            watch_suffix = ""
        if root_uri:
            message = f"Resource added: {root_uri}{watch_suffix}"
        elif task_id:
            message = (
                f"Resource accepted (task_id: {task_id}; processing in background){watch_suffix}."
            )
        else:
            message = f"Resource added (processing in background){watch_suffix}."
        # Detect-and-suggest: if this single page belongs to a site that exposes a
        # sitemap/RSS feed, hint at whole-site ingestion. Never auto-crawls; the
        # add above is already done, so a slow/failed probe has no functional impact.
        # Declared Connector imports ingest the whole source already — no hint.
        hint = None if add_type else await _maybe_sitemap_hint(path)
        if hint:
            message += "\n" + hint
        return message

    # Branch 4: local path — mint token, return upload instruction
    server_config = get_server_config()
    ttl_seconds = (
        server_config.upload_signed_ttl_seconds
        if server_config is not None
        else _DEFAULT_UPLOAD_TTL_SECONDS
    )

    token, expires_at = upload_token_store.issue(
        ctx.user.account_id,
        ctx.user.user_id,
        ttl_seconds=ttl_seconds,
        to=to,
        reason=description,
        actor_peer_id=ctx.actor_peer_id or "",
        processing_mode=processing_mode,
        tags=tags,
        tag_mode=tag_mode,
        parse_mode=mode.value,
    )
    base_url, url_source = _resolve_public_base_url()
    upload_url = f"{base_url}/api/v1/resources/temp_upload?token={quote(token, safe='')}"
    expires_iso = datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(timespec="seconds")
    minutes = max(1, ttl_seconds // 60)

    prose = (
        "Local file detected — upload it to ingest this resource.\n"
        "\n"
        'HTTP POST the file bytes (multipart/form-data, field name "file") to:\n'
        "\n"
        f"  {upload_url}\n"
        "\n"
        "The URL's token authorizes the upload (no API key needed); the server ingests "
        "the file automatically once received — you do NOT need to call add_resource again.\n"
        "\n"
        f"This upload URL expires in ~{minutes} minutes ({expires_iso})."
    )

    if url_source not in ("env", "config"):
        prose += (
            "\n\n"
            "Note for the user: this upload URL was auto-detected from the incoming "
            "request because OPENVIKING_PUBLIC_BASE_URL is not set on the server. "
            "If the upload fails (connection refused, wrong host, TLS error), ask the "
            "server operator to set OPENVIKING_PUBLIC_BASE_URL to the agent-facing "
            "URL of the OpenViking server (e.g. via docker-compose `environment:` "
            "or systemd unit) and retry."
        )

    return prose
