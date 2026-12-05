from fastapi import FastAPI
from fastapi.testclient import TestClient

from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext, Role
from openviking.server.routers.ahe import router as ahe_router
from openviking.server.routers.rsi import router as rsi_router
from openviking_cli.session.user_id import UserIdentifier


def _admin_client() -> TestClient:
    app = FastAPI()
    app.include_router(ahe_router)
    app.include_router(rsi_router)
    app.dependency_overrides[get_request_context] = lambda: RequestContext(
        user=UserIdentifier(account_id="acct_test", user_id="admin_test"),
        role=Role.ADMIN,
    )
    return TestClient(app)


def test_ahe_batch_verify_endpoint_returns_200():
    client = _admin_client()
    resp = client.post("/api/v1/ahe/verify")
    assert resp.status_code == 200
    body = resp.json()
    assert "verified_count" in body and isinstance(body["results"], list)


def test_rsi_verify_split_accepts_skill_name_without_422():
    client = _admin_client()
    resp = client.post("/api/v1/rsi/gate/verify_split", json={"skill_name": "openviking-memory"})
    assert resp.status_code == 200
    body = resp.json()
    assert "passed" in body
