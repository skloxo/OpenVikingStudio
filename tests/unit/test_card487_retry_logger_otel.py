"""Unit tests for #487: unified retry, logger, and httpx/network_guard OTel exporter."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def test_agent_loop_reuses_retry_sync_and_records_telemetry() -> None:
    from openviking.core.agent_loop import AgentMessage, OnionGuardConfig, TwoTierAgentLoop
    from openviking.core.agent_loop_telemetry import get_agent_loop_telemetry_collector

    collector = get_agent_loop_telemetry_collector()
    calls = {"n": 0}

    def _flaky_invoker(msgs):
        calls["n"] += 1
        if calls["n"] < 2:
            raise TimeoutError("transient error")
        return AgentMessage(role="assistant", content="ok")

    loop = TwoTierAgentLoop(
        model_invoker=_flaky_invoker,
        tool_dispatcher=MagicMock(),
        config=OnionGuardConfig(max_retries=3, retry_delay_sec=0.0),
    )
    with patch.object(collector, "record_model_retry") as mock_rec:
        res = loop._invoke_model_with_defense([AgentMessage(role="user", content="hi")])

    assert res.content == "ok"
    assert calls["n"] == 2
    mock_rec.assert_called_with(exhausted=False)

    def _always_fail(msgs):
        raise RuntimeError("boom")

    loop_fail = TwoTierAgentLoop(
        model_invoker=_always_fail,
        tool_dispatcher=MagicMock(),
        config=OnionGuardConfig(max_retries=2, retry_delay_sec=0.0),
    )
    with patch.object(collector, "record_model_retry") as mock_rec_fail:
        with pytest.raises(RuntimeError, match="exhausted all 2 retries"):
            loop_fail._invoke_model_with_defense([AgentMessage(role="user", content="hi")])
    assert mock_rec_fail.call_args_list[-1].kwargs == {"exhausted": True}


def test_defensive_decorator_reuses_retry_sync_and_async() -> None:
    from openviking.core.defensive import DefensiveRegistry, defensive

    DefensiveRegistry.get_instance().reset_for_testing()
    sync_calls = {"n": 0}

    @defensive(domain="test", name="sync_retry_487", fallback="fb", retry_count=2, retry_backoff=0.0)
    def _sync_fn() -> str:
        sync_calls["n"] += 1
        if sync_calls["n"] < 2:
            raise ValueError("retry me")
        return "ok-sync"

    assert _sync_fn() == "ok-sync"
    assert sync_calls["n"] == 2

    async_calls = {"n": 0}

    @defensive(domain="test", name="async_retry_487", fallback="fb", retry_count=1, retry_backoff=0.0)
    async def _async_fn() -> str:
        async_calls["n"] += 1
        raise RuntimeError("always fail")

    assert asyncio.run(_async_fn()) == "fb"
    assert async_calls["n"] == 2


def test_unified_get_logger_across_core_and_observability() -> None:
    targets = [
        _ROOT / "openviking" / "observability" / "events.py",
        _ROOT / "openviking" / "core" / "agent_loop.py",
        _ROOT / "openviking" / "core" / "defensive.py",
        _ROOT / "openviking" / "core" / "hermes_nudge_engine.py",
        _ROOT / "openviking" / "core" / "hitl_offload_telemetry.py",
        _ROOT / "openviking" / "core" / "quarantine_manager.py",
        _ROOT / "openviking" / "utils" / "model_retry.py",
    ]
    for path in targets:
        src = path.read_text(encoding="utf-8")
        assert "logging.getLogger" not in src, f"Found raw logging.getLogger in {path}"
        assert "get_logger(" in src, f"Expected get_logger in {path}"


def test_otel_exporter_uses_httpx_and_env_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    from openviking.metrics.exporters import otel as otel_mod
    from openviking.metrics.core.registry import MetricRegistry

    monkeypatch.setenv("OPENVIKING_OTEL_ENDPOINT", "http://otel.internal:4318/v1/metrics")
    with patch.object(otel_mod.OTelMetricExporter, "_protobuf_available", return_value=True):
        exp = otel_mod.OTelMetricExporter(
            registry=MetricRegistry(),
            protocol="http",
            enabled=True,
        )
        assert exp._endpoint == "http://otel.internal:4318/v1/metrics"
        assert isinstance(exp._http_session, httpx.Client)
        asyncio.run(exp.shutdown())

    with pytest.raises(ValueError, match="valid destination host"):
        exp._validate_http_endpoint("http:///v1/metrics")
