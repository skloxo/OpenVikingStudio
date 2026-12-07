# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #590 (#529b): parser, retrieval, and storage boundary/leak fixes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openviking.parse.understanding_api import UnderstandingAPI
from openviking.retrieve.memory_lifecycle import hotness_score
from openviking.search.zg_engine import ZGSearchEngine
from openviking.storage.observers.filesystem_observer import FilesystemObserver


def test_hotness_score_clamps_negative_active_count_and_non_positive_half_life():
    now = datetime.now(timezone.utc)
    recent = now - timedelta(days=1)

    score_neg = hotness_score(-5, recent, now=now, half_life_days=7.0)
    assert 0.0 <= score_neg <= 1.0

    score_zero_hl = hotness_score(10, recent, now=now, half_life_days=0.0)
    assert 0.0 <= score_zero_hl <= 1.0

    score_future = hotness_score(100, now + timedelta(days=5), now=now, half_life_days=7.0)
    assert 0.0 <= score_future <= 1.0


def test_zg_engine_overwrite_does_not_double_count_lines(tmp_path: Path):
    code_dir = tmp_path / "pkg"
    code_dir.mkdir()
    sample_py = code_dir / "demo.py"
    sample_py.write_text(
        "def alpha(x):\n"
        "    return x + 1\n\n"
        "def beta(y):\n"
        "    return y * 2\n",
        encoding="utf-8",
    )

    engine = ZGSearchEngine(repo_root=tmp_path, db_path=tmp_path / "zg.db")
    count1 = engine.index_directory(code_dir)
    assert count1 > 0
    lines_first = engine.total_lines_indexed
    assert lines_first > 0

    # Re-indexing the same directory must keep total_lines_indexed stable
    count2 = engine.index_directory(code_dir)
    assert count2 == count1
    assert engine.total_lines_indexed == lines_first


def test_filesystem_observer_health_reflects_real_errors():
    obs = FilesystemObserver.__new__(FilesystemObserver)
    obs.mount_path = "/mock"

    healthy_collector = MagicMock()
    healthy_collector.get_filesystem_stats = AsyncMock(
        return_value={"operations": {"read": {"count": 10, "errors": 0}}}
    )
    obs._get_collector = lambda: healthy_collector
    assert obs.has_errors() is False
    assert obs.is_healthy() is True

    error_collector = MagicMock()
    error_collector.get_filesystem_stats = AsyncMock(
        return_value={"operations": {"write": {"count": 5, "errors": 2}}}
    )
    obs._get_collector = lambda: error_collector
    assert obs.has_errors() is True
    assert obs.is_healthy() is False

    broken_collector = MagicMock()
    broken_collector.get_filesystem_stats = AsyncMock(side_effect=RuntimeError("boom"))
    obs._get_collector = lambda: broken_collector
    assert obs.has_errors() is True
    assert obs.is_healthy() is False


def test_understanding_api_feishu_empty_path_no_index_error():
    api = UnderstandingAPI.__new__(UnderstandingAPI)
    api._is_feishu_url = lambda url: True
    api._resolve_lark_file = AsyncMock(return_value=None)
    api._create_response_for_url = AsyncMock(return_value={"id": "resp_123"})

    resp_id = asyncio.run(api.submit_url("https://demo.feishu.cn/"))
    assert resp_id == "resp_123"
    api._create_response_for_url.assert_awaited_once_with(
        url="https://demo.feishu.cn/",
        doc_type="unknown",
        lark_file=None,
    )
