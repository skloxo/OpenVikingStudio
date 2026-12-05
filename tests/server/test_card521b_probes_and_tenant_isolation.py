# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Regression tests for Card #521b (Tududi #550):
Real capability probes, agents/client_caps IDOR protection,
Valet write ACL enforcement, and shared_brain-aware tenant isolation.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openviking.server.identity import RequestContext, ResolvedIdentity, Role
from openviking.server.routers import agents as agents_mod
from openviking.server.routers import client_caps as caps_mod
from openviking.server.routers import content as content_mod
from openviking.server.routers import valet as valet_mod
from openviking.service.valet_ingestion import ValetTicket
from openviking_cli.exceptions import PermissionDeniedError, UnauthenticatedError
from openviking_cli.session.user_id import UserIdentifier


def _make_app(router, ctx: RequestContext):
    app = FastAPI()
    app.include_router(router)
    for dep in getattr(router, "dependencies", []):
        app.dependency_overrides[dep.dependency] = lambda: ctx
    from openviking.server.auth import get_request_context

    app.dependency_overrides[get_request_context] = lambda: ctx
    return app


def test_global_agent_verify_blocks_cross_user_idor():
    """POST /api/v1/agents/{id}/verify must deny non-admin probing another user's agent."""
    caller_ctx = RequestContext(user=UserIdentifier("acc1", "bob"), role=Role.USER)
    app = _make_app(agents_mod.global_agents_router, caller_ctx)

    fake_agent = SimpleNamespace(
        agent_id="ag_alice_1",
        agent_name="AliceAgent",
        user_id="alice",
        allowed_tools=["health"],
        plugin_grants={},
    )
    fake_store = MagicMock()
    fake_store.get_agent.return_value = fake_agent

    with patch.object(agents_mod.AgentPrincipalStore, "get_instance", return_value=fake_store):
        client = TestClient(app)
        resp = client.post(
            "/api/v1/agents/ag_alice_1/verify",
            headers={"X-OpenViking-User": "bob", "X-OpenViking-Role": "user"},
            json={},
        )
        assert resp.status_code == 403


def test_agent_verify_rejects_invalid_user_key_via_auth_plugin():
    """When auth_plugin is active, user_key must be validated by resolve_identity (not length>=8)."""
    caller_ctx = RequestContext(user=UserIdentifier("acc1", "alice"), role=Role.USER)
    app = _make_app(agents_mod.router, caller_ctx)
    app.state.auth_plugin = MagicMock()

    fake_agent = SimpleNamespace(
        agent_id="ag_alice_1",
        agent_name="AliceAgent",
        user_id="alice",
        allowed_tools=["health"],
        plugin_grants={},
    )
    fake_store = MagicMock()
    fake_store.get_agent.return_value = fake_agent

    async def fake_resolve(_request, **kwargs):
        if kwargs.get("x_api_key") == "vk-bogus-key":
            raise UnauthenticatedError("bad key")
        return ResolvedIdentity(role=Role.USER, account_id="acc1", user_id="alice")

    with (
        patch.object(agents_mod.AgentPrincipalStore, "get_instance", return_value=fake_store),
        patch.object(agents_mod, "resolve_identity", side_effect=fake_resolve),
    ):
        client = TestClient(app)
        resp = client.post(
            "/api/v1/users/alice/agents/ag_alice_1/verify",
            headers={"X-API-Key": "vk-valid-caller"},
            json={"user_key": "vk-bogus-key"},
        )
        assert resp.status_code == 401


def test_agent_verify_executes_real_search_probe():
    """verify endpoint must invoke service.search.find for 'find' tool instead of returning mock prose."""
    caller_ctx = RequestContext(user=UserIdentifier("acc1", "alice"), role=Role.USER)
    app = _make_app(agents_mod.router, caller_ctx)

    fake_agent = SimpleNamespace(
        agent_id="ag_alice_1",
        agent_name="AliceAgent",
        user_id="alice",
        allowed_tools=["find"],
        plugin_grants={},
    )
    fake_store = MagicMock()
    fake_store.get_agent.return_value = fake_agent

    fake_service = MagicMock()
    fake_service.search.find = AsyncMock(return_value=[{"uri": "viking://resources/a"}])

    with (
        patch.object(agents_mod.AgentPrincipalStore, "get_instance", return_value=fake_store),
        patch("openviking.server.dependencies.get_service_or_none", return_value=fake_service),
    ):
        client = TestClient(app)
        resp = client.post(
            "/api/v1/users/alice/agents/ag_alice_1/verify",
            headers={"X-OpenViking-User": "alice", "X-OpenViking-Role": "user"},
            json={"tool_name": "find"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["tool_call_result"]["result"]["probe"] == "search.find"
        assert body["tool_call_result"]["result"]["hit_count"] == 1
        fake_service.search.find.assert_awaited_once()


def test_client_caps_user_assembly_blocks_cross_user_idor_and_token_substring_escalation():
    """Ordinary user cannot read/write another user's assembly; 'admin' in token must not grant admin."""
    caller_ctx = RequestContext(user=UserIdentifier("acc1", "bob"), role=Role.USER)
    app = _make_app(caps_mod.router, caller_ctx)
    client = TestClient(app)

    headers = {
        "X-API-Key": "user-token-with-admin-substring",
        "X-OpenViking-Account": "acc1",
        "X-OpenViking-User": "bob",
    }
    resp_get = client.get(
        "/api/v1/plugins/user-assembly?account_id=acc1&user_id=alice",
        headers=headers,
    )
    assert resp_get.status_code == 403

    resp_post = client.post(
        "/api/v1/plugins/user-assembly",
        headers=headers,
        json={"account_id": "acc1", "user_id": "alice", "selected_tools": [], "hooks_state": {}},
    )
    assert resp_post.status_code == 403


def test_content_write_valet_enforces_write_acl():
    """POST /api/v1/content/write?valet=true must run viking_fs._ensure_access(WRITE) before handover."""
    caller_ctx = RequestContext(user=UserIdentifier("acc1", "bob"), role=Role.USER)
    app = _make_app(content_mod.router, caller_ctx)

    fake_service = MagicMock()
    fake_service.viking_fs = MagicMock()
    fake_service.viking_fs._ensure_access = AsyncMock(
        side_effect=PermissionDeniedError("write denied")
    )

    with (
        patch.object(content_mod, "get_service", return_value=fake_service),
        patch("openviking.service.valet_ingestion.ValetIngestionEngine.get_instance") as mock_eng,
    ):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/api/v1/content/write?valet=true",
            json={"uri": "viking://resources/protected.md", "content": "x"},
        )
        assert resp.status_code in (403, 500)
        fake_service.viking_fs._ensure_access.assert_awaited_once()
        mock_eng.return_value.handover.assert_not_called()


def test_valet_ticket_isolation_honors_shared_brain_and_blocks_cross_account():
    """Within same account: shared_brain=True allows seamless sharing; shared_brain=False isolates users.
    Across different accounts: always isolated for non-admin users.
    """
    ticket_alice = ValetTicket(
        ticket_id="ticket_valet_a1",
        uri="viking://resources/doc.md",
        account_id="acc1",
        user_id="alice",
    )
    ctx_bob_shared = RequestContext(
        user=UserIdentifier("acc1", "bob"), role=Role.USER, shared_brain=True
    )
    ctx_bob_isolated = RequestContext(
        user=UserIdentifier("acc1", "bob"), role=Role.USER, shared_brain=False
    )
    ctx_other_acc_shared = RequestContext(
        user=UserIdentifier("acc2", "bob"), role=Role.USER, shared_brain=True
    )
    ctx_admin = RequestContext(
        user=UserIdentifier("acc2", "root"), role=Role.ROOT, shared_brain=False
    )

    assert valet_mod._can_access_valet_ticket(ctx_bob_shared, ticket_alice) is True
    assert valet_mod._can_access_valet_ticket(ctx_bob_isolated, ticket_alice) is False
    assert valet_mod._can_access_valet_ticket(ctx_other_acc_shared, ticket_alice) is False
    assert valet_mod._can_access_valet_ticket(ctx_admin, ticket_alice) is True
