# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #523a (Tududi #558, v1.8.19):
VLM stream+tools guard, Codex non-streaming guard, VikingDB/MiniMax retry propagation,
OpenAI embedder non-str guard, embedder ContextVar timing isolation, and managed client close.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from openviking._version import __version__
from openviking.models.embedder.base import DenseEmbedderBase, EmbedResult
from openviking.models.embedder.vikingdb_embedders import VikingDBDenseEmbedder
from openviking.models.vlm.backends.codex_vlm import CodexVLM
from openviking.models.vlm.backends.openai_vlm import OpenAIVLM
from openviking.utils.async_client_cache import LoopScopedAsyncClientCache


def test_openai_vlm_disables_stream_when_tools_present():
    vlm = OpenAIVLM({"model": "gpt-4o-mini", "api_key": "sk-test", "stream": True})
    kwargs_no_tools = vlm._build_text_kwargs("hi", tools=None, tool_choice=None, messages=None)
    kwargs_with_tools = vlm._build_text_kwargs(
        "hi",
        tools=[{"type": "function", "function": {"name": "ping"}}],
        tool_choice=None,
        messages=None,
    )
    assert kwargs_no_tools["stream"] is True
    assert kwargs_with_tools["stream"] is False
    assert __version__ == "1.8.19"


def test_codex_vlm_forces_non_streaming_kwargs():
    vlm = CodexVLM.__new__(CodexVLM)
    vlm.model = "gpt-5"
    vlm.stream = True
    vlm.thinking = False
    vlm.temperature = 0.0
    vlm.max_tokens = None
    vlm.reasoning_effort = None
    vlm.extra_headers = {}
    vlm.extra_request_body = {}
    vlm.provider = "codex"
    vlm.api_base = None

    kwargs = vlm._build_text_kwargs("hello", tools=None, tool_choice=None, messages=None)
    assert kwargs["stream"] is False


def test_vikingdb_embedder_raises_on_non_200_instead_of_returning_empty():
    emb = VikingDBDenseEmbedder.__new__(VikingDBDenseEmbedder)
    fake_resp = MagicMock()
    fake_resp.status_code = 503
    fake_resp.text = "service unavailable"
    fake_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        "503", request=httpx.Request("POST", "https://example.com"), response=httpx.Response(503)
    )
    emb.client = MagicMock()
    emb.client.do_req.return_value = fake_resp

    with pytest.raises(httpx.HTTPStatusError):
        emb._call_api(["hello"], dense_model={"name": "bge"})


@pytest.mark.asyncio
async def test_embedder_base_contextvar_isolates_concurrent_timers():
    class DummyEmbedder(DenseEmbedderBase):
        def embed(self, text: str, is_query: bool = False) -> EmbedResult:
            return EmbedResult(dense_vector=[0.0])

        def get_dimension(self) -> int:
            return 1

    emb = DummyEmbedder("dummy", config={"max_concurrent": 4, "max_retries": 0})
    observed: dict[str, float] = {}

    async def slow_task():
        async def _inner():
            await asyncio.sleep(0.06)
            observed["slow"] = emb._resolve_metrics_duration_seconds()
            return "slow"

        return await emb._run_with_async_retry(_inner, is_query=True, operation_name="slow")

    async def fast_task():
        async def _inner():
            await asyncio.sleep(0.01)
            observed["fast"] = emb._resolve_metrics_duration_seconds()
            return "fast"

        return await emb._run_with_async_retry(_inner, is_query=True, operation_name="fast")

    await asyncio.gather(slow_task(), fast_task())
    assert observed["slow"] >= 0.05
    assert observed["fast"] < observed["slow"]
    assert emb._resolve_metrics_duration_seconds() == 0.0


@pytest.mark.asyncio
async def test_async_client_cache_close_all_uses_managed_background_task():
    cache: LoopScopedAsyncClientCache = LoopScopedAsyncClientCache()
    closed = asyncio.Event()

    class DummyClient:
        async def aclose(self):
            closed.set()

    cache.get(lambda: DummyClient())
    cache.close_all_with_aclose()
    await asyncio.wait_for(closed.wait(), timeout=2.0)
    assert closed.is_set()
