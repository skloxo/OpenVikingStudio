# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""MCP (Model Context Protocol) endpoint facade for OpenViking server.

All tool implementations live in ``openviking/server/mcp_tools/``; this module
preserves the public ASGI app factory, lifespan, and full symbol compatibility.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from starlette.types import ASGIApp

from openviking.server.dependencies import get_server_config, get_service  # noqa: F401
from openviking.server.identity import RequestContext  # noqa: F401
from openviking.server.mcp_ext_tools import register_ext_tools
from openviking.server.mcp_tools.shared import (  # noqa: F401
    _DESTRUCTIVE_TOOL_ANNOTATIONS,
    _OPEN_WORLD_DESTRUCTIVE_TOOL_ANNOTATIONS,
    _READ_ONLY_TOOL_ANNOTATIONS,
    _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS,
    _default_get_ctx as _get_ctx,
    _mcp_ctx,
    _request_url_ctx,
    _resolve_mcp_workspace_uri,
    logger,
    mcp,
)
from openviking.server.resource_ingest import ingest_temp_upload  # noqa: F401
from openviking.server.temp_upload_store import TempUploadStore  # noqa: F401
from openviking_cli.session.user_id import UserIdentifier  # noqa: F401

from openviking.server.mcp_tools.middleware_helpers import _scope_to_origin, _oauth_enabled, _filter_obj_tools, _filter_tools_list_payload  # noqa: F401
from openviking.server.mcp_tools.identity_middleware import _IdentityASGIMiddleware  # noqa: F401
from openviking.server.mcp_tools.search_tools import _format_tags, find, search, _format_search_result  # noqa: F401
from openviking.server.mcp_tools.read_tools import read  # noqa: F401
from openviking.server.mcp_tools.grep_glob_tools import grep, glob  # noqa: F401
from openviking.server.mcp_tools.browse_tools import ls, tree, forget, health, zg_search  # noqa: F401
from openviking.server.mcp_tools.write_tools import StoreMessage, remember, write, edit, _indexing_hint  # noqa: F401
from openviking.server.mcp_tools.watch_tools import _resolve_public_base_url, _maybe_sitemap_hint, list_watches, cancel_watch  # noqa: F401
from openviking.server.mcp_tools.resource_ingest_tools import add_resource  # noqa: F401
from openviking.server.mcp_tools.task_card_tools import openviking_file_task_card, openviking_list_pending_cards, openviking_resolve_task_card, openviking_task_cards_summary, openviking_valet_handover, openviking_valet_ticket_status  # noqa: F401
from openviking.server.mcp_tools.diagnostics_tools import openviking_dlq_status, openviking_vector_sync_metrics, openviking_code_impact, openviking_generate_contract_test, openviking_skill_zip, openviking_tokenshift_compress, openviking_memory_purity_report, openviking_retry_dead_letter  # noqa: F401
from openviking.server.mcp_tools.context_notes_tools import openviking_context_route, openviking_agent_sensors, openviking_active_notes_get, openviking_active_notes_update, openviking_history_search, openviking_harness_probe  # noqa: F401
from openviking.server.mcp_tools.skill_governance_tools import openviking_skill_validate, openviking_skill_intent_match, openviking_skill_publish, openviking_skill_judge, openviking_skill_remediate, openviking_skill_weight_tune, openviking_skill_evolution_pipeline  # noqa: F401
from openviking.server.mcp_tools.privacy_tools import openviking_privacy_mask, openviking_privacy_quarantine, openviking_privacy_audit  # noqa: F401
from openviking.server.mcp_tools.code_tools import _safe_resolve_target_uri, openviking_code_outline, openviking_code_search, openviking_code_expand, openviking_diff, openviking_smart_read  # noqa: F401
from openviking.server.mcp_tools.skill_query_tools import openviking_skills, openviking_whoami  # noqa: F401
from openviking.server.mcp_tools.graph_tools import openviking_link, openviking_get_relations, openviking_unlink, openviking_plan_blast_radius, openviking_tag  # noqa: F401
from openviking.server.mcp_tools.tool_result_tools import openviking_tool_result_read, openviking_tool_result_search, openviking_tool_result_list, openviking_content_reduce  # noqa: F401
from openviking.server.mcp_tools.evolution_tools import openviking_record_evolution_lesson  # noqa: F401
from openviking.server.mcp_tools.registry_helpers import _install_aliased_tool_manager, _portable_schema, _register_domain_packages, _apply_portable_schemas  # noqa: F401

register_ext_tools(
    mcp,
    get_ctx=_get_ctx,
    read_annotations=_READ_ONLY_TOOL_ANNOTATIONS,
    open_world_destructive_annotations=_OPEN_WORLD_DESTRUCTIVE_TOOL_ANNOTATIONS,
)
_register_domain_packages()
_apply_portable_schemas()
_install_aliased_tool_manager(mcp)


@asynccontextmanager
async def mcp_lifespan():
    """Run the MCP session manager. Call this inside the FastAPI lifespan."""
    async with mcp.session_manager.run():
        logger.info(
            "MCP endpoint ready (15 tools: find, search, read, write, edit, list, "
            "tree, remember, add_resource, list_watches, cancel_watch, grep, glob, forget, health)"
        )
        yield


def create_mcp_app() -> ASGIApp:
    """Create the MCP ASGI app with identity middleware and probe guard."""
    from openviking.server.mcp_probe_guard import McpUnsupportedMethodMiddleware

    handler = mcp.streamable_http_app().routes[0].app
    return McpUnsupportedMethodMiddleware(_IdentityASGIMiddleware(handler))
