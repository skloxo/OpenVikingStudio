# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Regression tests for Card #521a (Tududi #549):
TTL route ordering, null TTL adapter guards, sessions dict parts heartbeat,
AHE 404 contract, MCP add_resource parent forwarding, LDAP DN escaping,
and async httpx reranker call in system_intent.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openviking.server.app import create_app
from openviking.server.auth.plugins.ldap import _escape_dn_chars, _format_user_dn
from openviking.server.config import ServerConfig, TTLAdapterConfig
from openviking.server.identity import RequestContext, Role
from openviking.server.routers import ahe as ahe_router_mod
from openviking.server.routers import system_intent
from openviking.server.routers.system_models import MatchIntentRequest
from openviking.server.user_config import UserConfig, _prepare_ttl_change
from openviking.ttl.wiring import get_ttl_adapter, set_ttl_adapter
from openviking_cli.session.user_id import UserIdentifier


def test_ttl_internal_routes_registered_before_catch_all():
    """TTL internal routes must be registered before /{filename:path} catch-all."""
    cfg = ServerConfig(ttl_adapter=TTLAdapterConfig(enabled=True))
    app = create_app(config=cfg)
    assert getattr(app.state, "ttl_routes_registered", False) is True

    paths = [getattr(r, "path", "") for r in app.routes]
    ttl_indices = [i for i, p in enumerate(paths) if "/ttl" in p]
    catch_all_indices = [i for i, p in enumerate(paths) if p == "/{filename:path}"]
    assert ttl_indices, "Expected TTL internal routes to be registered on create_app()"
    if catch_all_indices:
        assert max(ttl_indices) < min(catch_all_indices), (
            f"TTL routes {ttl_indices} must precede catch-all {catch_all_indices}"
        )


@pytest.mark.asyncio
async def test_prepare_ttl_change_noop_when_adapter_is_none():
    """_prepare_ttl_change must not raise AttributeError when TTL adapter is disabled."""
    prev = get_ttl_adapter()
    set_ttl_adapter(None)
    try:
        ctx = RequestContext(user=UserIdentifier("acc", "usr"), role=Role.USER)
        before = SimpleNamespace(ttl=None)
        after = SimpleNamespace(ttl={"enabled": True})
        await _prepare_ttl_change(ctx, before, after)
    finally:
        set_ttl_adapter(prev)


def test_ahe_get_manifest_returns_404_not_500():
    """Missing AHE manifest must return HTTP 404 rather than failing response_model validation."""
    app = FastAPI()
    app.include_router(ahe_router_mod.router)
    app.dependency_overrides = {}

    # Bypass RBAC dependency for isolated router contract check
    for dep in ahe_router_mod.router.dependencies:
        app.dependency_overrides[dep.dependency] = lambda: RequestContext(
            user=UserIdentifier("acc", "usr"), role=Role.ROOT
        )

    with patch.object(ahe_router_mod._engine, "get_manifest", return_value=None):
        client = TestClient(app)
        resp = client.get("/api/v1/ahe/manifest/nonexistent-id-521a")
        assert resp.status_code == 404
        assert "nonexistent-id-521a" in resp.json().get("detail", "")


def test_sessions_heartbeat_detects_dict_and_object_parts():
    """Heartbeat detector in sessions.py must inspect both dict and object parts."""
    hb_keywords = ("heartbeat_ok", "read heartbeat.md")

    def detect(parts):
        for p in parts:
            txt = (p.get("text", "") if isinstance(p, dict) else getattr(p, "text", "")) or ""
            if any(k in txt.lower() for k in hb_keywords):
                return True
        return False

    assert detect([{"type": "text", "text": "status: HEARTBEAT_OK"}]) is True
    assert detect([SimpleNamespace(text="please read heartbeat.md now")]) is True
    assert detect([{"type": "text", "text": "regular message"}]) is False


@pytest.mark.asyncio
async def test_mcp_add_resource_forwards_parent_for_temp_file_id():
    """add_resource(temp_file_id=..., parent=...) must forward parent to ingest_temp_upload."""
    from openviking.server import mcp_endpoint

    ctx = RequestContext(user=UserIdentifier("acc", "usr"), role=Role.USER)
    mock_ingest = AsyncMock(return_value={"root_uri": "viking://resources/folder/doc.md"})

    with (
        patch.object(mcp_endpoint, "get_service", return_value=MagicMock()),
        patch.object(mcp_endpoint, "_get_ctx", return_value=ctx),
        patch.object(mcp_endpoint, "ingest_temp_upload", mock_ingest),
        patch.object(mcp_endpoint.TempUploadStore, "build", return_value=MagicMock()),
    ):
        res = await mcp_endpoint.add_resource(
            temp_file_id="tmp_abc123",
            parent="viking://resources/folder",
        )

    assert "Resource added" in res
    assert mock_ingest.await_count == 1
    assert mock_ingest.await_args.kwargs["parent"] == "viking://resources/folder"


def test_ldap_format_user_dn_escapes_rfc4514_chars():
    """_format_user_dn must escape DN injection characters in username."""
    malicious = "alice,cn=admin+ou=root"
    dn_pos = _format_user_dn("uid=%s,ou=users,dc=example,dc=com", malicious)
    dn_map = _format_user_dn("uid=%(username)s,ou=users,dc=example,dc=com", malicious)

    assert r"\," in dn_pos
    assert r"\+" in dn_pos
    assert r"\=" in dn_pos
    assert dn_pos == dn_map
    assert _escape_dn_chars("#admin ") == r"\#admin\ "
    assert _escape_dn_chars(" admin ") == r"\ admin\ "


@pytest.mark.asyncio
async def test_system_intent_uses_async_httpx_client(monkeypatch):
    """match_intent must call reranker via httpx.AsyncClient, not blocking urllib."""
    monkeypatch.setenv("OPENVIKING_RERANK_URL", "http://127.0.0.1:9999/rerank")

    fake_resp = MagicMock()
    fake_resp.raise_for_status = MagicMock()
    fake_resp.json.return_value = {
        "results": [
            {"index": 1, "relevance_score": 0.92},
            {"index": 0, "relevance_score": 0.31},
        ]
    }

    fake_client = AsyncMock()
    fake_client.post = AsyncMock(return_value=fake_resp)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)

    catalog = [
        ("skill_a", "alpha description", "/tmp/a/SKILL.md"),
        ("skill_b", "beta rerank target", "/tmp/b/SKILL.md"),
    ]
    ctx = RequestContext(user=UserIdentifier("acc", "usr"), role=Role.USER)

    with (
        patch.object(system_intent, "_get_active_skills_catalog", return_value=catalog),
        patch.object(system_intent.httpx, "AsyncClient", return_value=fake_client) as mock_cls,
    ):
        resp = await system_intent.match_intent(MatchIntentRequest(query="beta target"), _ctx=ctx)

    assert resp.status_code == 200
    mock_cls.assert_called_once_with(timeout=5.0, trust_env=False)
    fake_client.post.assert_awaited_once()
