# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #523b (Tududi #559, v1.8.20):
model_retry model_errors_only & ModelError.kind/__cause__ classification,
LiteLLM rerank/embedder timeout & num_retries=0, and Jina/Voyage/DashScope/Volcengine close().
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from openviking._version import __version__
from openviking.models.embedder.jina_embedders import JinaDenseEmbedder
from openviking.models.embedder.litellm_embedders import LiteLLMDenseEmbedder
from openviking.models.embedder.voyage_embedders import VoyageDenseEmbedder
from openviking.models.rerank.litellm_rerank import LiteLLMRerankClient
from openviking.utils.model_retry import (
    ERROR_CLASS_TRANSIENT,
    classify_api_error,
    retry_sync,
)


def test_model_retry_classifies_structured_kind_and_cause():
    class FakeModelError(Exception):
        def __init__(self, msg: str, kind: str):
            super().__init__(msg)
            self.kind = kind

    assert classify_api_error(FakeModelError("oops", "rate_limit")) == ERROR_CLASS_TRANSIENT

    try:
        try:
            raise TimeoutError("request timed out")
        except TimeoutError as inner:
            raise RuntimeError("outer wrapper") from inner
    except RuntimeError as outer:
        assert classify_api_error(outer) == ERROR_CLASS_TRANSIENT

    assert __version__ == "1.8.20"


def test_model_retry_model_errors_only_blocks_programming_errors():
    attempts = 0

    def _bad():
        nonlocal attempts
        attempts += 1
        raise KeyError("rate_limit_429_transient")

    with pytest.raises(KeyError):
        retry_sync(
            _bad,
            max_retries=3,
            base_delay=0.001,
            model_errors_only=True,
        )
    assert attempts == 1


def test_litellm_embedder_sets_timeout_and_zero_internal_retries():
    emb = LiteLLMDenseEmbedder(
        model_name="text-embedding-3-small",
        api_key="sk-test",
        dimension=1536,
        config={"timeout": 45.0},
    )
    kwargs = emb._build_kwargs()
    assert kwargs["timeout"] == 45.0
    assert kwargs["num_retries"] == 0


def test_litellm_rerank_passes_timeout_and_has_close():
    client = LiteLLMRerankClient(api_key="sk-test", api_base="https://api.example.com", model_name="rerank-v1", timeout=30.0)
    assert client.timeout == 30.0
    client.close()


def test_jina_and_voyage_embedders_set_timeout_zero_retries_and_close():
    with patch("openai.OpenAI") as mock_openai:
        mock_instance = MagicMock()
        mock_openai.return_value = mock_instance

        jina = JinaDenseEmbedder(model_name="jina-embeddings-v3", api_key="jina-test")
        _, jina_kwargs = mock_openai.call_args
        assert jina_kwargs["timeout"] == 60.0
        assert jina_kwargs["max_retries"] == 0
        jina.close()
        mock_instance.close.assert_called_once()

        mock_instance.reset_mock()
        voyage = VoyageDenseEmbedder(model_name="voyage-3", api_key="pa-test")
        _, voyage_kwargs = mock_openai.call_args
        assert voyage_kwargs["timeout"] == 60.0
        assert voyage_kwargs["max_retries"] == 0
        voyage.close()
        mock_instance.close.assert_called_once()
