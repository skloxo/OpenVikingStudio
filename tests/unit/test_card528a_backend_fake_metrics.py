# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Wave 4 Card #528a (#586): backend fake metrics & telemetry stubs."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openviking.core.failure_taxonomy_telemetry import FailureTaxonomyTelemetry
from openviking.core.hitl_offload_telemetry import HITLOffloadTelemetry
from openviking.core.spec_driven_fs import WhitelistType
from openviking.models.embedder.vikingdb_embedders import VikingDBDenseEmbedder
from openviking.models.rerank.openai_rerank import OpenAIRerankClient
from openviking.models.vlm.backends.openai_vlm import OpenAIVLM
from openviking.service.skill_eval_engine import AgentJudge
from openviking.service.skill_eval_types import EvalCase, JudgeType, JudgeVerdict


def test_hitl_danger_interception_rate_not_hardcoded_100(tmp_path):
    HITLOffloadTelemetry._instance = None
    tel = HITLOffloadTelemetry(db_path=str(tmp_path / "hitl.db"))
    snap = tel.get_metrics_snapshot()
    assert snap["summary"]["danger_interception_rate_pct"] is None
    assert snap["summary"]["approval_timeout_abort_rate_pct"] is None
    HITLOffloadTelemetry._instance = None


def test_failure_taxonomy_whitelist_uses_public_api_and_returns_none_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "openviking.core.failure_taxonomy_telemetry.resolve_default_kv_db_path",
        lambda: tmp_path / "kv.db",
    )
    FailureTaxonomyTelemetry._instance = None
    tel = FailureTaxonomyTelemetry()
    snap = tel.get_snapshot()
    assert snap.whitelist_items_count == 0
    assert snap.whitelist_preservation_rate is None

    tel._whitelist.register(
        payload_id="plan-1",
        whitelist_type=WhitelistType.TASK_PLAN,
        content={"step": 1},
    )
    tel.record_whitelist_registration(WhitelistType.TASK_PLAN, "plan-1", 120)
    snap2 = tel.get_snapshot()
    assert snap2.whitelist_items_count == 1
    assert snap2.whitelist_preservation_rate == 100.0
    FailureTaxonomyTelemetry._instance = None


def test_agent_judge_uses_vlm_or_skips_cleanly():
    case = EvalCase(
        case_id="c1",
        skill_name="demo",
        description="check greeting",
        judge_type=JudgeType.AGENT,
        input="hello world",
        expect="contains greeting",
    )
    mock_vlm = MagicMock()
    mock_vlm.get_completion.return_value = '{"verdict": "PASS", "reason": "ok"}'
    res = AgentJudge(vlm_client=mock_vlm).judge(case)
    assert res.verdict == JudgeVerdict.PASS
    assert res.error is None

    with patch.object(AgentJudge, "_resolve_vlm", return_value=None):
        skip_res = AgentJudge().judge(case)
        assert skip_res.verdict == JudgeVerdict.SKIP


def test_openai_rerank_and_vlm_streaming_pass_duration_seconds():
    client = OpenAIRerankClient(api_key="k", api_base="https://example.com/v1/reranks", model_name="m")
    fake_resp = MagicMock()
    fake_resp.json.return_value = {"results": [{"index": 0, "relevance_score": 0.9}]}
    captured = {}

    def _capture_update(result, query, documents, duration_seconds=0.0):
        captured["rerank_duration"] = duration_seconds

    with patch("requests.post", return_value=fake_resp), patch.object(
        client, "_extract_and_update_token_usage", side_effect=_capture_update
    ):
        scores = client.rerank_batch("q", ["d"])
    assert scores == [0.9]
    assert "rerank_duration" in captured and captured["rerank_duration"] >= 0.0

    vlm = OpenAIVLM({"model": "gpt-4o-mini", "api_key": "k"})
    chunk = SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"))],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2),
    )
    with patch.object(vlm, "update_token_usage") as mock_upd:
        out = vlm._process_streaming_response([chunk], elapsed=0.25)
    assert out == "hi"
    assert mock_upd.call_count == 1
    assert mock_upd.call_args.kwargs["duration_seconds"] >= 0.25


def test_vikingdb_embedders_use_self_provider_and_no_volcengine_hardcode():
    src = Path("openviking/models/embedder/vikingdb_embedders.py").read_text(encoding="utf-8")
    assert 'provider="volcengine"' not in src
    assert "provider=self.provider" in src


@pytest.mark.asyncio
async def test_system_harness_metrics_returns_503_on_failure():
    from openviking.server.routers.system_harness import get_harness_metrics

    with patch(
        "openviking.telemetry.telemetry_store.get_telemetry_store",
        side_effect=RuntimeError("db offline"),
    ):
        resp = await get_harness_metrics(_ctx=MagicMock())
    assert resp.status_code == 503
