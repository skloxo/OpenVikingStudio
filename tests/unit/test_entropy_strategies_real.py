import asyncio
from pathlib import Path

import pytest

from openviking.service import entropy_strategies


@pytest.mark.asyncio
async def test_empty_master_memory_reports_zero_without_fake_metrics(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "openviking.service.skill_path_resolver.resolve_master_memory_root",
        lambda _account_id: tmp_path,
    )
    persisted = []

    async def capture(task_dict):
        persisted.append(task_dict)

    for strategy in (
        "memory_dream",
        "memory_compaction",
        "fact_mutation",
        "entity_summarization",
        "four_tier_governance",
    ):
        await entropy_strategies.dispatch_entropy_strategy(strategy, persist_fn=capture)

    by_type = {item["task_type"]: item for item in persisted}
    assert by_type["memory_dream"]["meta"]["raw_observations_count"] == 0
    assert by_type["memory_dream"]["meta"]["distilled_insights_count"] == 0
    assert by_type["memory_compaction"]["meta"]["scanned_records"] == 0
    assert by_type["memory_compaction"]["meta"]["pruned_duplicates"] == 0
    assert by_type["fact_mutation"]["meta"]["extracted_facts"] == 0
    assert by_type["entity_summarization"]["meta"]["timeline_events_count"] == 0
    assert by_type["four_tier_governance"]["meta"]["total_memory_notes"] == 0
    assert by_type["four_tier_governance"]["meta"]["token_compression_pct"] == 0.0


@pytest.mark.asyncio
async def test_dry_run_does_not_mutate_while_live_run_writes_and_archives(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "openviking.service.skill_path_resolver.resolve_master_memory_root",
        lambda _account_id: tmp_path,
    )
    lessons = tmp_path / "evolution_lessons"
    lessons.mkdir()
    (lessons / "lesson_1.md").write_text("## Lesson 1\n- Avoid bare except\n", encoding="utf-8")

    (tmp_path / "dup_a.md").write_text("identical memory content\n", encoding="utf-8")
    (tmp_path / "dup_b.md").write_text("identical memory content\n", encoding="utf-8")

    persisted = []

    async def capture(task_dict):
        persisted.append(task_dict)

    await entropy_strategies.dispatch_entropy_strategy(
        "memory_dream", target="safety", persist_fn=capture, dry_run=True
    )
    assert not (tmp_path / "reflections" / "safety.md").exists()
    assert persisted[-1]["meta"]["dry_run"] is True

    await entropy_strategies.dispatch_entropy_strategy(
        "memory_dream", target="safety", persist_fn=capture, dry_run=False
    )
    assert (tmp_path / "reflections" / "safety.md").exists()
    assert persisted[-1]["meta"]["distilled_insights_count"] == 2

    await entropy_strategies.dispatch_entropy_strategy(
        "memory_compaction", persist_fn=capture, dry_run=False
    )
    assert persisted[-1]["meta"]["pruned_duplicates"] == 1
    assert (tmp_path / "_archive" / "duplicates" / "dup_b.md").exists()


@pytest.mark.asyncio
async def test_file_budget_cap_and_strategy_lock_serialize_calls(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "openviking.service.skill_path_resolver.resolve_master_memory_root",
        lambda _account_id: tmp_path,
    )
    for idx in range(5):
        (tmp_path / f"note_{idx}.md").write_text(f"# Note {idx}\nOpenViking detail\n", encoding="utf-8")

    persisted = []

    async def capture(task_dict):
        persisted.append(task_dict)

    await asyncio.gather(
        entropy_strategies.dispatch_entropy_strategy(
            "four_tier_governance", target="OpenViking", persist_fn=capture, max_files=2
        ),
        entropy_strategies.dispatch_entropy_strategy(
            "four_tier_governance", target="OpenViking", persist_fn=capture, max_files=2
        ),
    )
    assert len(persisted) == 2
    assert all(item["meta"]["total_memory_notes"] == 2 for item in persisted)
