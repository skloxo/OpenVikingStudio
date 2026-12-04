from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from openviking.server.auth import get_request_context
from openviking.server.auth.plugins.api_key import ApiKeyAuthPlugin
from openviking.server.identity import AuthMode, RequestContext, Role
from openviking.server.routers.agent_sensors import router as agent_sensors_router
from openviking.server.routers.agents import global_agents_router, router as agents_router
from openviking.server.routers.capability_page import router as capability_page_router
from openviking.server.routers.client_caps import router as client_caps_router
from openviking.server.routers.code_catalog import router as code_catalog_router
from openviking.server.routers.context_router import router as context_router
from openviking.server.routers.evolution_cicd import router as evolution_router
from openviking.server.routers.gateway import router as gateway_router
from openviking.server.routers.plugins import router as plugins_router
from openviking.server.routers.queue import router as queue_router
from openviking.server.routers.skill_eval import router as skill_eval_router
from openviking.server.routers.skills import router as skills_router
from openviking_cli.exceptions import PermissionDeniedError, UnauthenticatedError
from openviking_cli.session.user_id import UserIdentifier


def _build_unauth_app() -> FastAPI:
    app = FastAPI()

    @app.exception_handler(UnauthenticatedError)
    async def _unauth_handler(_req, exc: UnauthenticatedError):
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @app.exception_handler(PermissionDeniedError)
    async def _forbidden_handler(_req, exc: PermissionDeniedError):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    app.state.config = SimpleNamespace(
        get_effective_auth_mode=lambda: AuthMode.API_KEY,
        root_api_key="root-secret",
    )
    app.state.api_key_manager = SimpleNamespace(resolve=lambda _k: None)
    app.state.auth_plugin = ApiKeyAuthPlugin()
    for r in (
        agent_sensors_router,
        agents_router,
        global_agents_router,
        capability_page_router,
        client_caps_router,
        code_catalog_router,
        context_router,
        evolution_router,
        gateway_router,
        plugins_router,
        queue_router,
        skill_eval_router,
    ):
        app.include_router(r)
    app.include_router(skills_router, prefix="/api/v1/skills")
    return app


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/metrics/agent-sensors"),
        ("GET", "/api/v1/users/u1/agents"),
        ("GET", "/api/v1/agents"),
        ("GET", "/api/v1/capability-pages"),
        ("GET", "/api/v1/system/client-capabilities"),
        ("GET", "/api/v1/catalog/summary"),
        ("GET", "/api/v1/context-router/stats"),
        ("GET", "/api/v1/evolution/governance"),
        ("GET", "/api/v1/gateway/overview"),
        ("GET", "/api/v1/plugins"),
        ("GET", "/api/v1/queue/status"),
        ("GET", "/api/v1/skill-eval/summary"),
    ],
)
def test_anonymous_requests_rejected_with_401(method: str, path: str):
    client = TestClient(_build_unauth_app())
    resp = client.request(method, path)
    assert resp.status_code == 401


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("POST", "/api/v1/capability-pages", {"skill_id": "s1", "title": "t", "summary": "s"}),
        ("DELETE", "/api/v1/capability-pages/s1", None),
        ("POST", "/api/v1/context-router/reset-stats", None),
        ("POST", "/api/v1/evolution/governance/rollback", {}),
        ("POST", "/api/v1/queue/clear_dlq", None),
        ("POST", "/api/v1/skill-eval/run", {"skill_name": "s1"}),
    ],
)
def test_user_role_rejected_with_403_on_admin_endpoints(method: str, path: str, payload):
    app = _build_unauth_app()
    app.state.auth_plugin = None
    app.dependency_overrides[get_request_context] = lambda: RequestContext(
        user=UserIdentifier(account_id="acct_a", user_id="user_a"),
        role=Role.USER,
    )
    client = TestClient(app)
    resp = client.request(method, path, json=payload)
    assert resp.status_code == 403


def test_audit_only_mode_warns_instead_of_403(monkeypatch, caplog):
    monkeypatch.setenv("OPENVIKING_AUTH_AUDIT_ONLY", "1")
    app = _build_unauth_app()
    app.dependency_overrides[get_request_context] = lambda: RequestContext(
        user=UserIdentifier(account_id="acct_a", user_id="user_a"),
        role=Role.USER,
    )
    client = TestClient(app)
    with caplog.at_level("WARNING", logger="openviking.server.auth"):
        resp = client.post("/api/v1/context-router/reset-stats")
    assert resp.status_code == 200
    assert any("[AuthAudit]" in rec.message for rec in caplog.records)


def test_skills_ws_rejects_unauthenticated_with_1008():
    client = TestClient(_build_unauth_app())
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/api/v1/skills/ws"):
            pass
    assert exc_info.value.code in (1000, 1008)
