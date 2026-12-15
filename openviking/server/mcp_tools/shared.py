# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared FastMCP instance, contextvars, and test-patchable proxies."""

from __future__ import annotations

import contextvars
import sys
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from openviking.core.path_variables import resolve_path_variables
from openviking.core.uri_validation import validate_request_viking_uri
from openviking.server.dependencies import (
    get_server_config as _orig_get_server_config,
    get_service as _orig_get_service,
)
from openviking.server.identity import RequestContext
from openviking.server.resource_ingest import ingest_temp_upload as _orig_ingest_temp_upload
from openviking.server.temp_upload_store import TempUploadStore as _OrigTempUploadStore
from openviking_cli.exceptions import UnauthenticatedError
from openviking_cli.utils import get_logger

logger = get_logger("openviking.server.mcp_endpoint")

_mcp_ctx: contextvars.ContextVar[Optional[RequestContext]] = contextvars.ContextVar(
    "_mcp_ctx", default=None
)
_request_url_ctx: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "_request_url_ctx", default=None
)


def _endpoint_mod() -> Any:
    return sys.modules.get("openviking.server.mcp_endpoint")


def _default_get_ctx() -> RequestContext:
    ctx = _mcp_ctx.get()
    if ctx is None:
        raise UnauthenticatedError("MCP request identity not set")
    return ctx


def _get_ctx() -> RequestContext:
    mod = _endpoint_mod()
    fn = getattr(mod, "_get_ctx", None) if mod is not None else None
    if fn is not None and fn is not _get_ctx:
        return fn()
    return _default_get_ctx()


def get_service() -> Any:
    mod = _endpoint_mod()
    fn = getattr(mod, "get_service", None) if mod is not None else None
    if fn is not None and fn is not get_service:
        return fn()
    return _orig_get_service()


def get_server_config() -> Any:
    mod = _endpoint_mod()
    fn = getattr(mod, "get_server_config", None) if mod is not None else None
    if fn is not None and fn is not get_server_config:
        return fn()
    return _orig_get_server_config()


async def ingest_temp_upload(*args: Any, **kwargs: Any) -> Any:
    mod = _endpoint_mod()
    fn = getattr(mod, "ingest_temp_upload", None) if mod is not None else None
    if fn is not None and fn is not ingest_temp_upload:
        return await fn(*args, **kwargs)
    return await _orig_ingest_temp_upload(*args, **kwargs)


class _TempUploadStoreProxy:
    def __getattr__(self, name: str) -> Any:
        mod = _endpoint_mod()
        target = getattr(mod, "TempUploadStore", None) if mod is not None else None
        if target is not None and target is not TempUploadStore:
            return getattr(target, name)
        return getattr(_OrigTempUploadStore, name)


TempUploadStore = _TempUploadStoreProxy()


def _resolve_mcp_workspace_uri(uri: str, ctx: RequestContext) -> str:
    """Resolve MCP workspace URIs, expanding the viking://~ home alias, at its boundary."""
    return validate_request_viking_uri(resolve_path_variables(uri), ctx)


mcp = FastMCP(
    "openviking",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    stateless_http=True,
)

_READ_ONLY_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
_DESTRUCTIVE_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)
_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=False,
)
_OPEN_WORLD_DESTRUCTIVE_TOOL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)
