# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #587 (#528b): backend hardcoded path/port cleanup, dead code removal, and shared helpers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from openviking.models.embedder import base as embedder_base_mod
from openviking.models.embedder.base import EmbedderBase, EmbedResult
from openviking.models.vlm import llm as vlm_llm_mod
from openviking.service.agent_peer_registry import AgentPeerRegistry
from openviking.service.entropy_watchdog import _resolve_api_key
from openviking.service.memory_governance_snapshot import MemoryGovernanceSnapshotStore
from openviking.service.memory_purity import MemoryPurityBenchmark
from openviking.service.offline_dreamer import OfflineDreamer
from openviking.service.search_key_rotator import SearchKeyRotator
from openviking.service.wiki_dehydration_engine import (
    WikiDehydrationEngine,
    _resolve_remote_dehydration_endpoints,
)
from openviking.utils.token_estimation import estimate_text_tokens
from openviking.utils.volcengine_headers import (
    VOLCENGINE_CLIENT_REQUEST_ID,
    VOLCENGINE_CLIENT_REQUEST_ID_HEADER,
    build_volcengine_headers,
)


class _DummyEmbedder(EmbedderBase):
    def __init__(self, provider: str = "openai"):
        super().__init__(model_name="dummy-embed", config={"provider": provider})
        self.recorded_calls = []

    def embed(self, content, is_query: bool = False) -> EmbedResult:
        return EmbedResult(dense_vector=[0.1, 0.2])

    def update_token_usage(
        self,
        model_name: str,
        provider: str,
        prompt_tokens: int,
        completion_tokens: int,
        duration_seconds: float = 0.0,
    ) -> None:
        self.recorded_calls.append((model_name, provider, prompt_tokens, completion_tokens))


def test_services_respect_openviking_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    custom_data_dir = tmp_path / "ov_data"
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(custom_data_dir))
    monkeypatch.delenv("OPENVIKING_HARNESS_METRICS_PATH", raising=False)

    dreamer = OfflineDreamer()
    assert dreamer.crystals_dir == custom_data_dir / "viking" / "default" / "resources" / "master_memory" / "crystals"
    assert dreamer.ledger_path == custom_data_dir / "entropy_gatekeeper.jsonl"
    assert dreamer.source_dir == custom_data_dir / "viking" / "default" / "resources" / "master_memory"
    assert dreamer.snapshot_store.snapshot_dir == custom_data_dir / "snapshots" / "dream"

    purity = MemoryPurityBenchmark()
    assert purity.ledger_path == custom_data_dir / "entropy_gatekeeper.jsonl"
    assert purity.crystals_dir == custom_data_dir / "viking" / "default" / "resources" / "master_memory" / "crystals"

    snap_store = MemoryGovernanceSnapshotStore()
    assert snap_store.snapshot_dir == custom_data_dir / "snapshots" / "dream"

    peer_registry = AgentPeerRegistry()
    assert peer_registry.registry_file == custom_data_dir / "agent_peers_registry.json"
    assert peer_registry.staging_base == custom_data_dir / "viking" / "default" / "resources" / "staging"
    assert peer_registry.harness_file == custom_data_dir.parent / "harness_metrics.json"

    search_cfg = custom_data_dir / "search" / "search_keys.json"
    search_cfg.parent.mkdir(parents=True, exist_ok=True)
    search_cfg.write_text('{"tavily": [{"alias": "t1", "key": "tvly-test-123"}]}', encoding="utf-8")
    rotator = SearchKeyRotator()
    key_item = rotator.get_next_key("tavily")
    assert key_item is not None and key_item.api_key == "tvly-test-123"


def test_entropy_watchdog_resolves_ov_conf_from_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENVIKING_API_KEY", raising=False)
    ov_conf = tmp_path / "custom_ov.conf"
    ov_conf.write_text('api_key = "secret-from-conf"\n', encoding="utf-8")
    monkeypatch.setenv("OPENVIKING_CONFIG_FILE", str(ov_conf))
    assert _resolve_api_key() == "secret-from-conf"


def test_dehydration_endpoints_configurable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENVIKING_DEHYDRATION_ENDPOINTS", raising=False)
    monkeypatch.delenv("OPENVIKING_DEHYDRATION_HOST", raising=False)
    monkeypatch.delenv("OPENVIKING_DEHYDRATION_PORTS", raising=False)
    assert _resolve_remote_dehydration_endpoints() == [
        "http://127.0.0.1:11432",
        "http://127.0.0.1:11433",
    ]

    monkeypatch.setenv("OPENVIKING_DEHYDRATION_HOST", "10.0.0.8")
    monkeypatch.setenv("OPENVIKING_DEHYDRATION_PORTS", "12001, 12002")
    assert _resolve_remote_dehydration_endpoints() == [
        "http://10.0.0.8:12001",
        "http://10.0.0.8:12002",
    ]

    monkeypatch.setenv(
        "OPENVIKING_DEHYDRATION_ENDPOINTS",
        "https://gpu-a.internal/ , http://gpu-b.internal:9000",
    )
    assert _resolve_remote_dehydration_endpoints() == [
        "https://gpu-a.internal",
        "http://gpu-b.internal:9000",
    ]


def test_dead_code_removed():
    assert not hasattr(embedder_base_mod, "exponential_backoff_retry")
    assert not hasattr(vlm_llm_mod, "StructuredVLM")
    assert not hasattr(vlm_llm_mod, "parse_json_to_model")
    assert not hasattr(vlm_llm_mod, "get_json_schema_prompt")
    assert vlm_llm_mod.parse_json_from_response(SimpleNamespace(content='{"ok": true}')) == {"ok": True}
    assert vlm_llm_mod.parse_json_from_response('```json\n{"n": 42}\n```') == {"n": 42}


def test_shared_estimate_tokens_and_telemetry_usage():
    embedder = _DummyEmbedder(provider="dashscope")
    engine = WikiDehydrationEngine()
    sample = "OpenViking 统一记忆引擎 token estimation test"
    expected = max(1, estimate_text_tokens(sample))
    assert embedder._estimate_tokens(sample) == expected
    assert engine._estimate_tokens(sample) == expected
    assert embedder._estimate_tokens("") == 0
    assert engine._estimate_tokens("") == 0

    # OpenAI / Ark SDK-style response
    sdk_resp = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=15, total_tokens=20))
    embedder._update_telemetry_token_usage(sdk_resp)

    # httpx JSON response with input_tokens
    httpx_resp = SimpleNamespace(json=lambda: {"usage": {"input_tokens": 12, "total_tokens": 12}})
    embedder._update_telemetry_token_usage(httpx_resp)

    assert embedder.recorded_calls == [
        ("dummy-embed", "dashscope", 15, 5),
        ("dummy-embed", "dashscope", 12, 0),
    ]


def test_shared_volcengine_headers():
    default_headers = build_volcengine_headers(None)
    assert default_headers[VOLCENGINE_CLIENT_REQUEST_ID_HEADER] == VOLCENGINE_CLIENT_REQUEST_ID

    custom_headers = build_volcengine_headers({"x-client-request-id": "custom-id", "X-Other": "1"})
    assert custom_headers == {"x-client-request-id": "custom-id", "X-Other": "1"}
