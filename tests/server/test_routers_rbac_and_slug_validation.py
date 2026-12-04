from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext, Role
from openviking.server.routers.ahe import router as ahe_router
from openviking.server.routers.hermes import router as hermes_router
from openviking.server.routers.rsi import router as rsi_router
from openviking.server.routers.skill_kd import router as skill_kd_router
from openviking_cli.exceptions import PermissionDeniedError
from openviking_cli.session.user_id import UserIdentifier


def _build_client(role: Role) -> TestClient:
    app = FastAPI()

    @app.exception_handler(PermissionDeniedError)
    async def _forbidden_handler(_req, exc: PermissionDeniedError):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    app.include_router(ahe_router)
    app.include_router(hermes_router)
    app.include_router(rsi_router)
    app.include_router(skill_kd_router)
    app.state.config = SimpleNamespace(get_effective_auth_mode=lambda: "api_key")
    app.dependency_overrides[get_request_context] = lambda: RequestContext(
        user=UserIdentifier(account_id="acct_test", user_id="user_test"),
        role=role,
    )
    return TestClient(app)


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("POST", "/api/v1/ahe/manifest", {"skill_name": "valid-skill"}),
        ("POST", "/api/v1/hermes/patch/propose", {"skill_name": "valid-skill", "file_path": "SKILL.md", "target_content": "x"}),
        ("POST", "/api/v1/rsi/phase/switch", {"target_phase": "day"}),
        ("POST", "/api/v1/skill-kd/rules/consolidate", {"max_lines_limit": 200}),
    ],
)
def test_user_role_forbidden_on_privileged_router_mutations(method: str, path: str, payload: dict):
    client = _build_client(Role.USER)
    resp = client.request(method, path, json=payload)
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/ahe/summary",
        "/api/v1/hermes/summary",
        "/api/v1/rsi/status",
        "/api/v1/skill-kd/metrics",
    ],
)
def test_user_role_allowed_on_read_endpoints(path: str):
    client = _build_client(Role.USER)
    resp = client.get(path)
    assert resp.status_code == 200


@pytest.mark.parametrize(
    "path,payload",
    [
        ("/api/v1/ahe/manifest", {"skill_name": "../etc/passwd"}),
        ("/api/v1/hermes/experience", {"session_id": "bad session;rm", "role": "user", "content": "hi"}),
        ("/api/v1/rsi/trajectory/record", {"session_id": "../traversal", "turn_data": {}}),
        ("/api/v1/skill-kd/reexecute", {"patch_id": "../bad", "task_id": "t1"}),
    ],
)
def test_invalid_slugs_rejected_with_422(path: str, payload: dict):
    client = _build_client(Role.ADMIN)
    resp = client.post(path, json=payload)
    assert resp.status_code == 422
