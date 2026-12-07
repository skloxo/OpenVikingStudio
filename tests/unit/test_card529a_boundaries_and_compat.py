# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #589 (#529a): cross-platform compatibility, boundary checks, and singleton safety."""

from __future__ import annotations

import asyncio
import importlib
import os
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openviking.core.harness_invariants import CheckpointRegistry
from openviking.core.hook_aspects import AspectContext
from openviking.core.polar_judge import PolarJudge
from openviking.core.read_write_offload import ReadOffloadManager
from openviking.models.rerank.cohere_rerank import CohereRerankClient
from openviking.service.entropy_gatekeeper import EntropyGatekeeper
from openviking.service.entropy_watchdog import EntropyWatchdog
from openviking.service.skill_auto_remediator import SkillAutoRemediator
from openviking.telemetry.request_wait_tracker import RequestWaitTracker

tracer_mod = importlib.import_module("openviking.telemetry.tracer")


def test_checkpoint_prune_keep_latest_zero():
    store = CheckpointRegistry()
    store.save("sess-1", turn_index=1, state_data={"a": 1})
    store.save("sess-1", turn_index=2, state_data={"a": 2})

    pruned = store.prune("sess-1", keep_latest=0)
    assert pruned == 2
    assert store.list_by_session("sess-1") == []

    # Negative keep_latest also prunes everything safely
    store.save("sess-1", turn_index=3, state_data={"a": 3})
    assert store.prune("sess-1", keep_latest=-1) == 1
    assert store.list_by_session("sess-1") == []


def test_polar_judge_uses_non_posix_shlex_on_windows(monkeypatch: pytest.MonkeyPatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr("openviking.core.polar_judge.os", SimpleNamespace(name="nt"))
    monkeypatch.setattr("openviking.core.polar_judge.subprocess.run", fake_run)

    judge = PolarJudge()
    res = judge.probe(r"python C:\Users\demo\script.py --flag")
    assert res.exit_code == 0
    assert captured["args"] == ["python", r"C:\Users\demo\script.py", "--flag"]


def test_read_offload_manager_bounded_cache():
    mgr = ReadOffloadManager(max_lines=2, max_bytes=10, max_cache_entries=2)
    ctx = AspectContext(session_id="s1")

    for idx in range(4):
        payload = "\n".join(f"line-{idx}-{j}" for j in range(5))
        mgr.after_tool_call("read_file", {"path": f"f{idx}.txt"}, payload, ctx)

    assert len(mgr._cache) == 2


def test_entropy_gatekeeper_bounded_fingerprints(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    gk = EntropyGatekeeper(max_fingerprints=3)
    for i in range(6):
        gk._record_fingerprint(f"fp-{i}", f"viking://resources/doc-{i}.md")
    assert len(gk._content_fingerprints) == 3
    assert "fp-0" not in gk._content_fingerprints
    assert "fp-5" in gk._content_fingerprints


def test_entropy_watchdog_empty_gold_queries_not_drift(monkeypatch: pytest.MonkeyPatch):
    wd = EntropyWatchdog()
    persisted = []

    async def fake_eval():
        return []

    async def fake_persist(task_dict):
        persisted.append(task_dict)

    monkeypatch.setattr(wd, "_run_real_evaluation", fake_eval)
    monkeypatch.setattr(wd, "_persist_task", fake_persist)

    res = asyncio.run(wd.trigger_cycle(reason="unit_test"))
    assert res["fault_count"] == 0
    assert persisted[0]["result"]["status_verdict"] == "skipped_no_gold_queries"


def test_skill_auto_remediator_split_idx_clamped():
    remediator = SkillAutoRemediator()
    # Huge frontmatter so max_lines - len(fm) - 30 <= 0
    fm = "\n".join(f"key_{i}: value_{i}" for i in range(60))
    body = "\n".join(f"body line {i}" for i in range(50))
    content = f"---\n{fm}\n---\n{body}"

    remediated, fixes = remediator.auto_compact_and_split(
        content=content,
        skill_name="demo",
        source_path=None,
        max_lines=70,
    )
    assert "body line 0" in remediated
    assert fixes


def test_cohere_rerank_ignores_out_of_bounds_indices():
    client = CohereRerankClient(api_key="test-key", model="rerank-v3.5")
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "results": [
            {"index": 1, "relevance_score": 0.9},
            {"index": 99, "relevance_score": 0.8},
            {"index": -1, "relevance_score": 0.7},
            {"index": "bad", "relevance_score": 0.6},
        ]
    }
    with patch.object(client._client, "post", return_value=mock_resp):
        scores = client.rerank_batch("q", ["doc0", "doc1"])
    assert scores == [0.0, 0.9]
    client.close()


def test_request_wait_tracker_thread_safe_singleton():
    RequestWaitTracker._instance = None
    instances = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        instances.append(RequestWaitTracker.get_instance())

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({id(inst) for inst in instances}) == 1


def test_tracer_get_trace_id_returns_empty_for_invalid_span(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tracer_mod, "_otel_tracer", object())
    invalid_span = SimpleNamespace(
        get_span_context=lambda: SimpleNamespace(trace_id=0, is_valid=False)
    )
    monkeypatch.setattr(tracer_mod.otel_trace, "get_current_span", lambda: invalid_span)
    assert tracer_mod.get_trace_id() == ""

    valid_span = SimpleNamespace(
        get_span_context=lambda: SimpleNamespace(trace_id=0xABCDEF, is_valid=True)
    )
    monkeypatch.setattr(tracer_mod.otel_trace, "get_current_span", lambda: valid_span)
    assert tracer_mod.get_trace_id() == f"{0xABCDEF:032x}"
