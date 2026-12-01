from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from openviking.server.identity import RequestContext, Role
from openviking.server.mcp_endpoint import _mcp_ctx, find, glob, grep, ls, search, tree
from openviking_cli.session.user_id import UserIdentifier


@pytest.fixture
def mcp_ctx_token():
    ctx = RequestContext(user=UserIdentifier("account", "alice"), role=Role.USER)
    token = _mcp_ctx.set(ctx)
    try:
        yield ctx
    finally:
        _mcp_ctx.reset(token)


@pytest.mark.asyncio
async def test_mcp_find_and_search_forward_tags_filter(monkeypatch, mcp_ctx_token):
    captured: list[dict] = []

    async def _fake_find(**kwargs):
        captured.append(("find", kwargs))
        return SimpleNamespace(memories=[], resources=[], skills=[])

    async def _fake_search(**kwargs):
        captured.append(("search", kwargs))
        return SimpleNamespace(memories=[], resources=[], skills=[])

    fake_service = SimpleNamespace(
        search=SimpleNamespace(
            find=_fake_find,
            search=_fake_search,
            is_intent_enabled=lambda: False,
        ),
        fs=SimpleNamespace(),
        sessions=SimpleNamespace(),
    )
    monkeypatch.setattr("openviking.server.mcp_endpoint.get_service", lambda: fake_service)

    await find(query="auth", tags=["env=prod"], read_content=False)
    await search(query="auth", tags=["env=prod", "team=core"], mode="list")

    assert captured[0][0] == "find"
    assert captured[0][1]["filter"] == {"op": "must", "field": "search_tags", "conds": ["env=prod"]}
    assert captured[1][0] == "search"
    assert captured[1][1]["filter"] == {
        "op": "and",
        "conds": [
            {"op": "must", "field": "search_tags", "conds": ["env=prod"]},
            {"op": "must", "field": "search_tags", "conds": ["team=core"]},
        ],
    }


@pytest.mark.asyncio
async def test_mcp_ls_tree_grep_glob_forward_tags_and_render(monkeypatch, mcp_ctx_token):
    fake_fs = SimpleNamespace(
        ls=AsyncMock(
            return_value=[{"name": "a.md", "isDir": False, "uri": "viking://resources/a.md", "tags": ["env=prod"]}]
        ),
        tree=AsyncMock(
            return_value=[{"rel_path": "a.md", "name": "a.md", "isDir": False, "size": 12, "tags": ["env=prod"]}]
        ),
        grep=AsyncMock(
            return_value={"matches": [{"uri": "viking://resources/a.md", "line": 3, "content": "ok", "tags": ["env=prod"]}]}
        ),
        glob=AsyncMock(
            return_value={"matches": [{"uri": "viking://resources/a.md", "tags": ["env=prod"]}]}
        ),
    )
    fake_service = SimpleNamespace(fs=fake_fs, search=SimpleNamespace(), sessions=SimpleNamespace())
    monkeypatch.setattr("openviking.server.mcp_endpoint.get_service", lambda: fake_service)

    ls_out = await ls("viking://resources", tags=["env=prod"], include_tags=True)
    tree_out = await tree("viking://resources", tags=["env=prod"], include_tags=True)
    grep_out = await grep("viking://resources", "ok", tags=["env=prod"], include_tags=True)
    glob_out = await glob("*.md", "viking://resources", tags=["env=prod"], include_tags=True)

    assert 'tags=["env=prod"]' in ls_out
    assert 'tags=["env=prod"]' in tree_out
    assert 'tags=["env=prod"]' in grep_out
    assert 'tags=["env=prod"]' in glob_out
    assert fake_fs.ls.call_args.kwargs["tags"] == ["env=prod"]
    assert fake_fs.tree.call_args.kwargs["tags"] == ["env=prod"]
    assert fake_fs.grep.call_args.kwargs["tags"] == ["env=prod"]
    assert fake_fs.glob.call_args.kwargs["tags"] == ["env=prod"]
