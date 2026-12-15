"""Unit tests for skills list TTL cache and evolution lesson alias compatibility (#804)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from openviking.server.identity import RequestContext, Role
from openviking.server.mcp_tools import evolution_tools
from openviking.server.routers import skills as skills_router
from openviking.server.routers.skills_list_cache import invalidate_skills_list_cache
from openviking.service.skill_event_bus import SkillEvent, SkillEventBus
from openviking_cli.session.user_id import UserIdentifier


@pytest.mark.asyncio
async def test_list_skills_uses_ttl_cache_and_invalidates_on_event(monkeypatch):
    invalidate_skills_list_cache()
    calls = 0

    async def _fake_list_from_root(service, ctx, root_uri):
        nonlocal calls
        calls += 1
        if root_uri == "viking://agent/skills":
            return [{"name": f"skill-{calls}", "uri": root_uri}]
        return []

    fake_service = SimpleNamespace(viking_fs=None)
    ctx = RequestContext(user=UserIdentifier("default", "alice"), role=Role.USER)
    monkeypatch.setattr(skills_router, "get_service", lambda: fake_service)
    monkeypatch.setattr(skills_router, "_list_skills_from_root", _fake_list_from_root)

    first = await skills_router.list_skills(_ctx=ctx)
    second = await skills_router.list_skills(_ctx=ctx)
    assert first.result["skills"] == second.result["skills"]
    assert calls == 2  # agent + user on first call only; second call served from cache

    # Emitting a mutation event on SkillEventBus bumps epoch and invalidates cache
    SkillEventBus.get_instance().emit(SkillEvent.SKILL_UPDATED, {"name": "skill-1"})
    third = await skills_router.list_skills(_ctx=ctx)
    assert calls == 4
    assert third.result["skills"][0]["name"] == "skill-3"


@pytest.mark.asyncio
async def test_record_evolution_lesson_accepts_title_alias_and_default_skill_name(monkeypatch):
    writes: list[str] = []

    async def _fake_write(*, uri: str, content: str, ctx, mode: str, wait: bool):
        writes.append(uri)
        return {"uri": uri}

    fake_service = SimpleNamespace(fs=SimpleNamespace(write=AsyncMock(side_effect=_fake_write)))
    ctx = RequestContext(user=UserIdentifier("default", "alice"), role=Role.ADMIN)
    monkeypatch.setattr(evolution_tools, "get_service", lambda: fake_service)
    monkeypatch.setattr(evolution_tools, "_get_ctx", lambda: ctx)

    raw = await evolution_tools.openviking_record_evolution_lesson(
        title="通用排查教训：缺失 skill_name 与 title 别名兼容",
        root_cause="历史调用常传 title 和 root_cause 且省略 skill_name",
        lesson="兼容 title/root_cause 别名并默认归入 general",
    )
    payload = json.loads(raw)
    assert payload["status"] == "ok"
    assert payload["most_evolved_skill"] == "general"
    assert any("general_" in u for u in writes)


@pytest.mark.asyncio
async def test_record_evolution_lesson_fastmcp_schema_and_call_tool(monkeypatch):
    from openviking.server.mcp_tools.shared import mcp

    tools = {t.name: t for t in mcp._tool_manager.list_tools()}
    tool = tools["openviking_record_evolution_lesson"]
    required = set(tool.parameters.get("required") or [])
    props = tool.parameters.get("properties") or {}
    assert "skill_name" not in required
    assert "lesson_title" not in required
    assert {"title", "root_cause", "tags"} <= set(props)

    writes: list[str] = []

    async def _fake_write(*, uri: str, content: str, ctx, mode: str, wait: bool):
        writes.append(uri)
        return {"uri": uri}

    fake_service = SimpleNamespace(fs=SimpleNamespace(write=AsyncMock(side_effect=_fake_write)))
    ctx = RequestContext(user=UserIdentifier("default", "alice"), role=Role.ADMIN)
    monkeypatch.setattr(evolution_tools, "get_service", lambda: fake_service)
    monkeypatch.setattr(evolution_tools, "_get_ctx", lambda: ctx)

    result = await mcp._tool_manager.call_tool(
        "openviking_record_evolution_lesson",
        {"title": "FastMCP Schema Validation", "lesson": "Annotated defaults work via FastMCP", "tags": ["test"]},
    )
    text = result[0].text if isinstance(result, list) else str(result)
    payload = json.loads(text)
    assert payload["status"] == "ok"
    assert payload["most_evolved_skill"] == "general"
    assert any("general_" in u for u in writes)


@pytest.mark.asyncio
async def test_trusted_auth_rejects_non_ascii_api_key_with_401_not_500():
    from openviking.server.auth.plugins.trusted import TrustedAuthPlugin
    from openviking_cli.exceptions import UnauthenticatedError

    plugin = TrustedAuthPlugin()
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(config=SimpleNamespace(root_api_key="secret-ascii-key"), api_key_manager=None)),
        headers={},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    with pytest.raises(UnauthenticatedError):
        await plugin.resolve_identity(req, api_key="非ASCII密钥-🔑")


def test_hermes_slug_validator_rejects_dotdot_and_allows_dots():
    from pydantic import ValidationError

    from openviking.server.routers.hermes import RecordExperienceRequest

    ok = RecordExperienceRequest(session_id="sess_1.2-a", role="user", content="hi")
    assert ok.session_id == "sess_1.2-a"
    with pytest.raises(ValidationError):
        RecordExperienceRequest(session_id="sess..bad", role="user", content="hi")


def test_embedding_terminal_success_extracts_uri_from_context_data(monkeypatch):
    from openviking.service import vector_sync_tracker
    from openviking.storage.collection_schemas import TextEmbeddingHandler
    from openviking.storage.queuefs.embedding_msg import EmbeddingMsg

    marked: list[tuple[str, str]] = []
    fake_tracker = SimpleNamespace(
        mark_indexed=lambda *, uri, account_id="default", content_hash=None: marked.append((uri, account_id))
    )
    monkeypatch.setattr(vector_sync_tracker.VectorSyncTracker, "get_instance", classmethod(lambda cls: fake_tracker))

    handler = TextEmbeddingHandler.__new__(TextEmbeddingHandler)
    msg = EmbeddingMsg(
        message="sample content",
        context_data={"uri": "viking://resources/master_memory/sample.md", "account_id": "default"},
    )
    handler._record_terminal_success(msg, {}, "rec-123")
    assert marked == [("viking://resources/master_memory/sample.md", "default")]


@pytest.mark.asyncio
async def test_vector_delete_cleans_sync_tracker(monkeypatch):
    from openviking.service import vector_sync_tracker
    from openviking.storage.viking_fs._vector import _VectorMixin

    removed: list[str] = []
    fake_tracker = SimpleNamespace(remove=lambda uri: removed.append(uri))
    monkeypatch.setattr(vector_sync_tracker.VectorSyncTracker, "get_instance", classmethod(lambda cls: fake_tracker))

    class _DummyFS(_VectorMixin):
        def _get_vector_store(self):
            return SimpleNamespace(delete_uris=AsyncMock())

        def _ctx_or_default(self, ctx):
            return ctx or RequestContext(user=UserIdentifier("default", "alice"), role=Role.ADMIN)

    await _DummyFS()._delete_from_vector_store(["viking://resources/old.md"])
    assert removed == ["viking://resources/old.md"]


def test_retrieval_stats_forwards_to_telemetry_store(monkeypatch, tmp_path):
    from openviking.retrieve.retrieval_stats import RetrievalStatsCollector
    from openviking.telemetry import telemetry_store

    recorded: list[dict] = []
    fake_store = SimpleNamespace(record_retrieval=lambda **kw: recorded.append(kw))
    monkeypatch.setattr(telemetry_store, "get_telemetry_store", lambda: fake_store)

    collector = RetrievalStatsCollector(persistence_file=tmp_path / "rstats.db")
    collector.record_query(
        context_type="resource",
        result_count=3,
        scores=[0.8, 0.7, 0.6],
        rerank_used=True,
        latency_ms=123.4,
    )
    assert len(recorded) == 1
    assert recorded[0]["context_type"] == "resource"
    assert recorded[0]["result_count"] == 3
    assert recorded[0]["rerank_used"] is True


@pytest.mark.asyncio
async def test_mcp_find_uses_bounded_overfetch_and_honors_limit(monkeypatch):
    from openviking.server.mcp_tools import search_tools

    captured_limits: list[int] = []

    async def _fake_find(**kwargs):
        captured_limits.append(kwargs["limit"])
        items = [
            SimpleNamespace(uri=f"viking://resources/doc_{i}.md", abstract=f"doc {i}", score=0.9 - i * 0.05)
            for i in range(10)
        ]
        return SimpleNamespace(memories=[], resources=items, skills=[])

    fake_service = SimpleNamespace(
        search=SimpleNamespace(find=AsyncMock(side_effect=_fake_find)),
        fs=SimpleNamespace(read_visible=AsyncMock(return_value="body")),
    )
    ctx = RequestContext(user=UserIdentifier("default", "alice"), role=Role.ADMIN)
    monkeypatch.setattr(search_tools, "get_service", lambda: fake_service)
    monkeypatch.setattr(search_tools, "_get_ctx", lambda: ctx)

    out = await search_tools.find(query="GateKit", limit=4, read_content=False)
    assert captured_limits == [16]
    assert "Found 4 item(s):" in out


@pytest.mark.asyncio
async def test_client_caps_probe_cache_reuses_within_ttl_and_bypasses_on_full():
    from openviking.server.routers.client_caps_probe_cache import get_or_run_probes, invalidate_probes_cache

    invalidate_probes_cache()
    calls = 0

    async def _runner():
        nonlocal calls
        calls += 1
        return {"memory": {"status": "ok", "seq": calls}}

    key = ("default", "alice", "root", "openviking-memory", 34, 3)
    first = await get_or_run_probes(key, _runner, force_refresh=False, ttl_seconds=30.0)
    second = await get_or_run_probes(key, _runner, force_refresh=False, ttl_seconds=30.0)
    third = await get_or_run_probes(key, _runner, force_refresh=True, ttl_seconds=30.0)
    assert calls == 2
    assert first["memory"]["seq"] == 1
    assert second["memory"]["seq"] == 1
    assert third["memory"]["seq"] == 2


@pytest.mark.asyncio
async def test_tasks_root_list_avoids_redundant_store_scans_within_ttl(monkeypatch):
    from openviking.server.routers import tasks as tasks_router

    tasks_router._invalidate_root_store_sync()
    list_all_calls = 0
    list_tasks_calls = 0

    class _FakeStore:
        async def list_all(self):
            nonlocal list_all_calls
            list_all_calls += 1
            return [{"task_id": "t1"}]

    class _FakeTracker:
        _store = _FakeStore()

        def _record_from_payload(self, p):
            return SimpleNamespace(task_id=p["task_id"], created_at=1.0, to_dict=lambda: p)

        def _merge_loaded_tasks(self, recs):
            pass

        async def list_tasks(self, **kwargs):
            nonlocal list_tasks_calls
            list_tasks_calls += 1
            assert kwargs.get("account_id") is None
            return [SimpleNamespace(task_id="t1", created_at=1.0, to_dict=lambda: {"task_id": "t1"})]

    fake_tracker = _FakeTracker()
    monkeypatch.setattr(tasks_router, "get_task_tracker", lambda: fake_tracker)
    ctx = RequestContext(user=UserIdentifier("default", "root"), role=Role.ROOT)

    r1 = await tasks_router.list_tasks(task_type=None, status=None, resource_id=None, q=None, pagination=None, cursor=None, limit=50, _ctx=ctx)
    r2 = await tasks_router.list_tasks(task_type=None, status=None, resource_id=None, q=None, pagination=None, cursor=None, limit=50, _ctx=ctx)
    assert list_all_calls == 1
    assert list_tasks_calls == 2
    assert len(r1.result) == 1 and len(r2.result) == 1
