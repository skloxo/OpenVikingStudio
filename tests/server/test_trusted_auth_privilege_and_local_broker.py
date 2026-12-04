from types import SimpleNamespace
import pytest
from starlette.requests import Request

from openviking.server.auth.plugins.trusted import (
    TrustedAuthPlugin,
    mint_local_trust_token,
    verify_local_trust_broker,
)
from openviking.server.identity import ResolvedIdentity, Role
from openviking_cli.exceptions import InvalidArgumentError, UnauthenticatedError


def _make_request(
    path: str,
    *,
    headers: dict[str, str] | None = None,
    client_host: str = "127.0.0.1",
    root_api_key: str = "root-secret",
    key_identity: ResolvedIdentity | None = None,
    local_trust_token: str | None = None,
) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]

    class FakeManager:
        def resolve(self, _key: str):
            return key_identity

        def get_user_role(self, _acc: str, _usr: str):
            return key_identity.role if key_identity else None

    state = SimpleNamespace(
        config=SimpleNamespace(root_api_key=root_api_key),
        api_key_manager=FakeManager() if key_identity is not None else None,
        local_trust_token=local_trust_token,
        local_trust_token_path=None,
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": b"",
        "headers": raw_headers,
        "client": (client_host, 54321),
        "app": SimpleNamespace(state=state),
    }
    return Request(scope)


@pytest.mark.asyncio
async def test_user_api_key_on_admin_route_never_escalates_to_root():
    plugin = TrustedAuthPlugin()
    user_ident = ResolvedIdentity(role=Role.USER, account_id="acct_a", user_id="user_a")
    req = _make_request("/api/v1/admin/accounts", key_identity=user_ident)

    resolved = await plugin.resolve_identity(req, api_key="user-key-123")
    assert resolved.role == Role.USER
    assert resolved.role != Role.ROOT
    assert resolved.account_id == "acct_a"


@pytest.mark.asyncio
async def test_user_api_key_cannot_assert_admin_role_header():
    plugin = TrustedAuthPlugin()
    user_ident = ResolvedIdentity(role=Role.USER, account_id="acct_a", user_id="user_a")
    req = _make_request(
        "/api/v1/resources",
        headers={"X-OpenViking-Role": "admin"},
        key_identity=user_ident,
    )

    with pytest.raises(InvalidArgumentError):
        await plugin.resolve_identity(req, api_key="user-key-123")


@pytest.mark.asyncio
async def test_local_trust_broker_allows_loopback_and_rejects_spoofing(tmp_path):
    token, token_path = mint_local_trust_token(tmp_path)
    assert token_path.is_file()

    plugin = TrustedAuthPlugin()
    ok_req = _make_request(
        "/api/v1/admin/accounts",
        headers={"Host": "127.0.0.1:1933", "X-OpenViking-Local-Token": token},
        client_host="127.0.0.1",
        local_trust_token=token,
    )
    assert verify_local_trust_broker(ok_req) is True
    resolved = await plugin.resolve_identity(ok_req, api_key=None)
    assert resolved.role == Role.ROOT

    xff_req = _make_request(
        "/api/v1/admin/accounts",
        headers={
            "Host": "127.0.0.1:1933",
            "X-OpenViking-Local-Token": token,
            "X-Forwarded-For": "10.0.0.5",
        },
        client_host="127.0.0.1",
        local_trust_token=token,
    )
    assert verify_local_trust_broker(xff_req) is False
    with pytest.raises(UnauthenticatedError):
        await plugin.resolve_identity(xff_req, api_key=None)

    spoof_host_req = _make_request(
        "/api/v1/admin/accounts",
        headers={"Host": "evil.example.com", "X-OpenViking-Local-Token": token},
        client_host="127.0.0.1",
        local_trust_token=token,
    )
    assert verify_local_trust_broker(spoof_host_req) is False

    remote_req = _make_request(
        "/api/v1/admin/accounts",
        headers={"Host": "127.0.0.1:1933", "X-OpenViking-Local-Token": token},
        client_host="192.168.1.50",
        local_trust_token=token,
    )
    assert verify_local_trust_broker(remote_req) is False
