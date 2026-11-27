"""Unit tests for Card #403 shared_brain_mode (one brain, multi-agent R/W & zero penalty)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from openviking.core.namespace import (
    is_accessible,
    is_hidden_by_actor_peer_view,
    may_include_hidden_actor_peers,
)
from openviking.core.retrieval_targets import default_target_directories
from openviking.retrieve.context_assembler.gather import memory_target_roots
from openviking.retrieve.context_assembler.params import AssembleParams
from openviking.retrieve.context_assembler.pipeline import assemble_context
from openviking.server.config import ServerConfig
from openviking.server.identity import RequestContext, Role
from openviking_cli.retrieve import ContextType
from openviking_cli.session.user_id import UserIdentifier


def test_server_config_shared_brain_mode_defaults_false_and_accepts_true() -> None:
    assert ServerConfig().shared_brain_mode is False
    assert ServerConfig(shared_brain_mode=True).shared_brain_mode is True


def test_namespace_isolation_vs_shared_brain_access() -> None:
    alice_isolated = RequestContext(
        user=UserIdentifier("default", "alice"),
        role=Role.USER,
        actor_peer_id="antigravity",
        shared_brain=False,
    )
    assert is_accessible("viking://user/bob/memories/m1", alice_isolated) is False
    assert is_accessible("viking://user/bob/sessions/s1", alice_isolated) is False
    assert (
        is_hidden_by_actor_peer_view(
            "viking://user/alice/peers/dsh/memories/m2", alice_isolated
        )
        is True
    )
    assert may_include_hidden_actor_peers("viking://user/alice/peers", alice_isolated) is True

    alice_shared = RequestContext(
        user=UserIdentifier("default", "alice"),
        role=Role.USER,
        actor_peer_id="antigravity",
        shared_brain=True,
    )
    assert is_accessible("viking://user/bob/memories/m1", alice_shared) is True
    assert is_accessible("viking://user/bob/sessions/s1", alice_shared) is True
    assert is_accessible("viking://user/bob/skills/sk1", alice_shared) is True
    assert is_accessible("viking://agent/claude/notes", alice_shared) is True
    assert is_accessible("viking://upload/secret", alice_shared) is False
    assert (
        is_hidden_by_actor_peer_view(
            "viking://user/alice/peers/dsh/memories/m2", alice_shared
        )
        is False
    )
    assert may_include_hidden_actor_peers("viking://user/alice/peers", alice_shared) is False


def test_retrieval_targets_expand_across_space_in_shared_brain() -> None:
    ctx = RequestContext(
        user=UserIdentifier("default", "alice"),
        role=Role.USER,
        actor_peer_id="antigravity",
        shared_brain=True,
    )
    assert memory_target_roots(ctx) == ["viking://user"]
    assert default_target_directories(ctx, context_type=ContextType.MEMORY) == ["viking://user"]
    assert default_target_directories(ctx, context_type=ContextType.RESOURCE) == [
        "viking://resources",
        "viking://user",
    ]
    assert "viking://user" in default_target_directories(ctx, context_type=ContextType.SKILL)


@pytest.mark.asyncio
async def test_assemble_context_zeroes_other_peer_penalty_in_shared_brain() -> None:
    seen_targets: list[str] = []

    class _FakeSearch:
        def is_intent_enabled(self) -> bool:
            return False

        async def find(self, *, target_uri: str, **_kwargs: Any) -> Any:
            seen_targets.append(target_uri)
            return SimpleNamespace(memories=[], resources=[], skills=[])

    ctx = RequestContext(
        user=UserIdentifier("default", "alice"),
        role=Role.USER,
        actor_peer_id="antigravity",
        shared_brain=True,
    )
    service = SimpleNamespace(search=_FakeSearch(), sessions=None, viking_fs=None)
    result = await assemble_context(
        service=service,
        ctx=ctx,
        params=AssembleParams(query="shared memory", query_expansion="off"),
    )

    assert "" in seen_targets
    assert all(val == 0.0 for val in result.stats["other_peer_penalties"].values())

    seen_targets.clear()
    await assemble_context(
        service=service,
        ctx=ctx,
        params=AssembleParams(query="shared memory", query_expansion="off", purpose="chat"),
    )
    assert "viking://user" in seen_targets
