"""Unit tests for full-backend shared_brain_mode audit fixes."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from openviking.core.namespace import (
    content_owner_context_for_uri,
    visible_roots,
)
from openviking.observability.usage_audit.api_service import UsageAuditQueryService
from openviking.observability.usage_audit.inventory import ContextInventoryProvider
from openviking.pyagfs import AsyncAGFSClient
from openviking.server.identity import RequestContext, Role
from openviking.server.routers.client_caps import _run_full_probes
from openviking.server.routers.content import _authorize_reindex_uri
from openviking.server.routers.skills import list_skills
from openviking.server.routers.system import system_status
from openviking.server.routers.tasks import _scoped_user_id
from openviking.service.agent_evolution_service import AgentEvolutionService
from openviking.service.session_service import SessionService
from openviking.service.task_store import PersistentTaskStore
from openviking.session.memory.experience_lineage import canonical_experience_uri
from openviking.storage.viking_fs._access import _AccessMixin
from openviking_cli.exceptions import NotFoundError, PermissionDeniedError
from openviking_cli.session.user_id import UserIdentifier


def _ctx(user_id: str = "default", *, shared_brain: bool = True, role: Role = Role.USER) -> RequestContext:
    return RequestContext(
        user=UserIdentifier("default", user_id),
        role=role,
        actor_peer_id="antigravity",
        shared_brain=shared_brain,
    )


def test_visible_roots_and_owner_context_preserve_shared_brain() -> None:
    isolated = _ctx("alice", shared_brain=False)
    shared = _ctx("alice", shared_brain=True)

    assert visible_roots(isolated) == [
        "viking://resources",
        "viking://agent/skills",
        "viking://user/alice",
    ]
    assert visible_roots(shared) == [
        "viking://resources",
        "viking://agent",
        "viking://user",
    ]

    owner_ctx = content_owner_context_for_uri("viking://user/bob/memories/m1", shared)
    assert owner_ctx.user.user_id == "bob"
    assert owner_ctx.shared_brain is True


def test_viking_fs_access_allows_legacy_agent_in_shared_brain() -> None:
    class _DummyFS(_AccessMixin):
        pass

    fs = _DummyFS()
    assert fs._is_accessible("viking://agent/hermes/notes.md", _ctx("alice", shared_brain=False)) is False
    assert fs._is_accessible("viking://agent/hermes/notes.md", _ctx("alice", shared_brain=True)) is True


@pytest.mark.asyncio
async def test_session_service_lists_and_resolves_cross_user_in_shared_brain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_fs = Mock()

    async def _ls(uri: str, **_kwargs: Any) -> list[dict[str, Any]]:
        if uri == "viking://user":
            return [
                {"name": "default", "isDir": True},
                {"name": "hermes", "isDir": True},
            ]
        if uri == "viking://user/default/sessions":
            return [{"name": "s-default", "isDir": True, "modTime": "2026-11-27T01:00:00Z"}]
        if uri == "viking://user/hermes/sessions":
            return [{"name": "s-hermes", "isDir": True, "modTime": "2026-11-27T02:00:00Z"}]
        return []

    fake_fs.ls = AsyncMock(side_effect=_ls)
    fake_fs.rm = AsyncMock()
    svc = SessionService(viking_fs=fake_fs)

    # Isolated mode only returns caller's sessions
    iso_items = await svc.sessions(_ctx("default", shared_brain=False))
    assert [i["session_id"] for i in iso_items] == ["s-default"]

    # Shared brain returns all users' sessions sorted newest-first with user_id
    shared_items = await svc.sessions(_ctx("default", shared_brain=True))
    assert [(i["session_id"], i["user_id"]) for i in shared_items] == [
        ("s-hermes", "hermes"),
        ("s-default", "default"),
    ]

    # Cross-user open & delete
    def _fake_session_factory(ctx: RequestContext, session_id: str | None = None, **_kw: Any) -> Any:
        s = Mock()
        s.ctx = ctx
        s.user = ctx.user
        s.session_id = session_id
        s.exists = AsyncMock(
            return_value=(ctx.user.user_id == "hermes" and session_id == "s-hermes")
        )
        return s

    monkeypatch.setattr(svc, "session", _fake_session_factory)

    with pytest.raises(NotFoundError):
        await svc.open("s-hermes", _ctx("default", shared_brain=False), auto_create=False)

    opened = await svc.open("s-hermes", _ctx("default", shared_brain=True), auto_create=False)
    assert opened.user.user_id == "hermes"

    assert await svc.delete("s-hermes", _ctx("default", shared_brain=True)) is True
    fake_fs.rm.assert_awaited_once()
    assert fake_fs.rm.call_args.args[0] == "viking://user/hermes/sessions/s-hermes"


@pytest.mark.asyncio
async def test_agent_evolution_aggregates_across_users_in_shared_brain() -> None:
    fake_fs = Mock()

    async def _ls(uri: str, **_kwargs: Any) -> list[dict[str, Any]]:
        if uri == "viking://user":
            return [{"name": "default", "isDir": True}, {"name": "hermes", "isDir": True}]
        if uri == "viking://user/default/memories/experiences":
            return [{"name": "exp1.md", "uri": f"{uri}/exp1.md", "isDir": False, "updated_at": "2026-11-27T01:00:00Z"}]
        if uri == "viking://user/hermes/memories/experiences":
            return [{"name": "exp2.md", "uri": f"{uri}/exp2.md", "isDir": False, "updated_at": "2026-11-27T02:00:00Z"}]
        return []

    fake_fs.ls = AsyncMock(side_effect=_ls)
    fake_db = Mock()
    fake_db.count = AsyncMock(return_value=3)
    fake_db.filter = AsyncMock(return_value=[])

    svc = AgentEvolutionService(viking_fs=fake_fs, vikingdb=fake_db)
    shared = _ctx("default", shared_brain=True)

    assert canonical_experience_uri("viking://user/hermes/memories/experiences/exp2.md", shared) is not None
    assert canonical_experience_uri("viking://user/hermes/memories/experiences/exp2.md", _ctx("default", shared_brain=False)) is None

    res = await svc.list_user_experiences(ctx=shared)
    assert [item["name"] for item in res["items"]] == ["exp2.md", "exp1.md"]


@pytest.mark.asyncio
async def test_skills_tasks_usage_audit_content_system_and_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Tasks scoping & PersistentTaskStore cross-user get
    assert _scoped_user_id(_ctx("alice", shared_brain=False)) == "alice"
    assert _scoped_user_id(_ctx("alice", shared_brain=True)) is None

    agfs = Mock(spec=AsyncAGFSClient)
    agfs.ls = AsyncMock(return_value=[{"name": "hermes"}])
    agfs.read = AsyncMock(return_value=json.dumps({"task_id": "t1", "user_id": "hermes"}).encode())
    store = PersistentTaskStore(agfs)
    found = await store.get("t1", account_id="default", user_id=None)
    assert found == {"task_id": "t1", "user_id": "hermes"}

    # 2. UsageAuditQueryService & ContextInventoryProvider
    assert UsageAuditQueryService._usage_user_id(_ctx("alice", shared_brain=False)) == "alice"
    assert UsageAuditQueryService._usage_user_id(_ctx("alice", shared_brain=True)) is None
    assert UsageAuditQueryService._audit_user_id(_ctx("alice", shared_brain=True)) is None

    inv_fs = Mock()
    inv_fs.ls = AsyncMock(return_value=[{"name": "default", "isDir": True}, {"name": "bob", "isDir": True}])
    inv_svc = SimpleNamespace(
        viking_fs=inv_fs,
        fs=Mock(
            stat=AsyncMock(return_value={"count": 2}),
            ls=AsyncMock(return_value=[]),
        ),
    )
    counts = await ContextInventoryProvider(inv_svc).get_counts(_ctx("default", shared_brain=True))
    assert counts["memories"] == 4  # 2 users * 2

    # 3. Content reindex authorization
    with pytest.raises(PermissionDeniedError):
        _authorize_reindex_uri("viking://user/bob/memories", _ctx("alice", shared_brain=False))
    assert _authorize_reindex_uri("viking://user/bob/memories", _ctx("alice", shared_brain=True)) == "viking://user/bob/memories"

    # 4. System status exposes shared_brain_mode
    monkeypatch.setattr("openviking.server.routers.system.get_service", lambda: SimpleNamespace(_initialized=True))
    status_resp = await system_status(ctx=_ctx("default", shared_brain=True))
    assert status_resp.result["shared_brain_mode"] is True

    # 5. client_caps memory probe uses valid RequestContext + service.search.find
    probe_service = SimpleNamespace(search=SimpleNamespace(find=AsyncMock(return_value={})))
    monkeypatch.setattr("openviking.server.dependencies.get_service_or_none", lambda: probe_service)
    probes = await _run_full_probes(
        {"user_id": "antigravity@rtx3070", "account_id": "default"},
        target_plugin="openviking-memory",
    )
    assert probes["memory"]["status"] == "ok"
    probe_service.search.find.assert_awaited_once()

    # 6. Skills router lists across shared users
    skills_fs = Mock()
    skills_fs.ls = AsyncMock(return_value=[{"name": "default", "isDir": True}, {"name": "hermes", "isDir": True}])
    monkeypatch.setattr("openviking.server.routers.skills.get_service", lambda: SimpleNamespace(viking_fs=skills_fs))
    listed: list[str] = []

    async def _fake_list_root(_svc: Any, _ctx_arg: Any, root: str) -> list[dict[str, Any]]:
        listed.append(root)
        return []

    monkeypatch.setattr("openviking.server.routers.skills._list_skills_from_root", _fake_list_root)
    await list_skills(_ctx=_ctx("default", shared_brain=True))
    assert "viking://user/hermes/skills" in listed


def test_is_shared_brain_enabled_reads_server_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from openviking.server.auth import _is_shared_brain_enabled
    from openviking.server.config import ServerConfig
    from openviking.server.dependencies import get_server_config, set_server_config

    prev = get_server_config()
    try:
        set_server_config(ServerConfig(shared_brain_mode=False))
        assert _is_shared_brain_enabled() is False

        set_server_config(ServerConfig(shared_brain_mode=True))
        assert _is_shared_brain_enabled() is True

        fake_req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(config=ServerConfig(shared_brain_mode=True))))
        set_server_config(ServerConfig(shared_brain_mode=False))
        assert _is_shared_brain_enabled(fake_req) is True
    finally:
        set_server_config(prev)
