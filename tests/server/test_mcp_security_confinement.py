from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from starlette.routing import Route

from openviking.server import mcp_endpoint
from openviking.server.auth.plugins import DevAuthPlugin
from openviking.server.identity import AuthMode


@pytest.mark.asyncio
async def test_openviking_diff_rejects_arbitrary_host_path(tmp_path: Path, monkeypatch):
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    secret_file = tmp_path / "outside_secret.txt"
    secret_file.write_text("TOP_SECRET_VALUE", encoding="utf-8")

    monkeypatch.setattr(
        "openviking.storage.sqlite_base.get_openviking_data_dir",
        lambda *_a, **_kw: allowed_root,
    )
    monkeypatch.setattr(mcp_endpoint, "get_service", lambda: SimpleNamespace(fs=SimpleNamespace(read_visible=AsyncMock(return_value=""))))
    monkeypatch.setattr(mcp_endpoint, "_get_ctx", lambda: SimpleNamespace(account_id="default"))

    in_a = allowed_root / "a.md"
    in_b = allowed_root / "b.md"
    in_a.write_text("line1\n", encoding="utf-8")
    in_b.write_text("line2\n", encoding="utf-8")
    diff_ok = await mcp_endpoint.openviking_diff(str(in_a), str(in_b))
    assert "-line1" in diff_ok and "+line2" in diff_ok

    with pytest.raises(PermissionError, match="outside allowed data root"):
        await mcp_endpoint.openviking_diff(str(in_a), str(secret_file))


def test_openviking_skills_not_marked_readonly():
    tools = {t.name: t for t in mcp_endpoint.mcp._tool_manager.list_tools()}
    skills_tool = tools["openviking_skills"]
    assert skills_tool.annotations is not None
    assert skills_tool.annotations.readOnlyHint is False


@pytest.mark.asyncio
async def test_mcp_jsonrpc_batch_type_validation_prevents_acl_bypass():
    downstream_called = False

    async def downstream(scope, receive, send):
        nonlocal downstream_called
        downstream_called = True
        resp = httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {}})
        await send({"type": "http.response.start", "status": resp.status_code, "headers": []})
        await send({"type": "http.response.body", "body": resp.content})

    app = FastAPI()
    app.state.config = SimpleNamespace(get_effective_auth_mode=lambda: AuthMode.DEV)
    app.state.auth_plugin = DevAuthPlugin()
    app.routes.append(Route("/mcp", endpoint=mcp_endpoint._IdentityASGIMiddleware(downstream), methods=["POST"]))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://ov.test") as client:
        # Malformed batch item -> must return 400 and never reach downstream
        r_bad_batch = await client.post("/mcp", json=["not-an-object"])
        assert r_bad_batch.status_code == 400
        assert r_bad_batch.json()["error"]["code"] == -32600
        assert downstream_called is False

        # Malformed tools/call params (list instead of dict) -> must return 400
        r_bad_params = await client.post(
            "/mcp",
            json=[{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["bad"]}],
        )
        assert r_bad_params.status_code == 400
        assert r_bad_params.json()["error"]["code"] == -32602
        assert downstream_called is False

        # Unauthorized tool in batch for default openviking-memory plugin -> 403
        r_denied = await client.post(
            "/mcp",
            json=[{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "openviking_fleet_check"}}],
        )
        assert r_denied.status_code == 403
        assert downstream_called is False

        # Authorized openviking-memory tool -> 200
        r_ok = await client.post(
            "/mcp",
            json=[{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "openviking_store"}}],
        )
        assert r_ok.status_code == 200
        assert downstream_called is True
