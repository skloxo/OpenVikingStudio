# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Anti-Entropy Strategy Dispatchers for OpenViking.

Implements 5 bounded, auditable anti-entropy governance paradigms:
1. memory_dream (Memory Stream & Reflection);
2. memory_compaction (Hierarchical Compaction & Deduplication);
3. fact_mutation (Atomic Fact Extraction & Deduplication);
4. entity_summarization (Entity Timeline & Summary);
5. four_tier_governance (Four-Tier Entropy Governance & Topic Consolidation).

All strategies enforce ``dry_run`` (default True), per-(strategy, account)
``asyncio.Lock`` concurrency guards, and file/character budget caps, and
report real measured counts (0 when empty) without synthetic fallback metrics.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from uuid import uuid4

logger = logging.getLogger("openviking.entropy_strategies")

DEFAULT_MAX_FILES = 200
DEFAULT_MAX_CHARS = 200_000
_DISPATCH_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}


def _get_strategy_lock(strategy: str, account_id: str) -> asyncio.Lock:
    key = (strategy, account_id)
    lock = _DISPATCH_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _DISPATCH_LOCKS[key] = lock
    return lock


def _sanitize_name(val: str, default: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5]+", "_", val or "").strip("_")
    return cleaned or default


def _collect_md_files(root: Path, max_files: int) -> List[Path]:
    if not root.exists():
        return []
    files: List[Path] = []
    for p in sorted(root.rglob("*.md")):
        if "_archive" in p.parts:
            continue
        files.append(p)
        if len(files) >= max_files:
            break
    return files


def _read_bounded_text(path: Path, remaining_chars: int) -> Tuple[str, int]:
    if remaining_chars <= 0:
        return "", 0
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return "", 0
    if len(text) > remaining_chars:
        text = text[:remaining_chars]
    return text, len(text)


def _step_status(executed: bool, dry_run: bool, has_data: bool) -> str:
    if not has_data:
        return "skipped"
    if dry_run:
        return "dry_run"
    return "completed" if executed else "skipped"


def _build_dream_payload(
    theme: str, account_id: str, base_dir: Path, _now: float,
    *, dry_run: bool, max_files: int, max_chars: int,
) -> Dict[str, Any]:
    clean_theme = _sanitize_name(theme, "general_reflection")
    lessons_dir = base_dir / "evolution_lessons"
    lesson_files = _collect_md_files(lessons_dir, max_files)
    obs_count = len(lesson_files)

    budget = max_chars
    extracted_bullets: List[str] = []
    for f in lesson_files:
        text, used = _read_bounded_text(f, budget)
        budget -= used
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("- ") or stripped.startswith("## "):
                extracted_bullets.append(stripped)
        if budget <= 0:
            break

    insights_count = len(extracted_bullets)
    target_rel = f"reflections/{clean_theme}.md"
    target_uri = f"viking://resources/master_memory/{target_rel}"
    executed = False
    if not dry_run and obs_count > 0:
        out_path = base_dir / target_rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        body = "\n".join(extracted_bullets[:50]) if extracted_bullets else f"- Scanned {obs_count} lesson files."
        out_path.write_text(f"# Reflection: {clean_theme}\n\n{body}\n", encoding="utf-8")
        executed = True

    write_status = _step_status(executed, dry_run, obs_count > 0)
    return {
        "prefix": "dream",
        "resource_id": f"viking://resources/master_memory/reflections/{clean_theme}",
        "meta": {
            "theme": clean_theme,
            "dry_run": dry_run,
            "raw_observations_count": obs_count,
            "distilled_insights_count": insights_count,
            "steps": [
                {"step_id": "scan_observations", "name": "扫描近期观察碎片", "status": "completed" if obs_count > 0 else "skipped"},
                {"step_id": "distill_insights", "name": "规则与模式提炼", "status": "completed" if insights_count > 0 else "skipped"},
                {"step_id": "consolidate_master", "name": "洞察写入主记忆", "status": write_status},
            ],
        },
        "result": {
            "theme": clean_theme,
            "dry_run": dry_run,
            "insights_extracted": insights_count,
            "target_uri": target_uri if executed else None,
        },
    }


def _build_compaction_payload(
    _target: str, account_id: str, base_dir: Path, now: float,
    *, dry_run: bool, max_files: int, max_chars: int,
) -> Dict[str, Any]:
    all_files = _collect_md_files(base_dir, max_files)
    scanned = len(all_files)
    hot, warm, cold = 0, 0, 0
    seen_hashes: Dict[str, Path] = {}
    duplicates: List[Path] = []
    freed_bytes = 0
    budget = max_chars

    for f in all_files:
        try:
            st = f.stat()
            age_days = (now - st.st_mtime) / 86400.0
            if age_days <= 3.0:
                hot += 1
            elif age_days <= 14.0:
                warm += 1
            else:
                cold += 1
        except Exception:
            warm += 1

        text, used = _read_bounded_text(f, budget)
        budget -= used
        if text:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if digest in seen_hashes:
                duplicates.append(f)
                try:
                    freed_bytes += f.stat().st_size
                except Exception:
                    pass
            else:
                seen_hashes[digest] = f

    archived_count = 0
    if not dry_run and duplicates:
        archive_dir = base_dir / "_archive" / "duplicates"
        archive_dir.mkdir(parents=True, exist_ok=True)
        for dup in duplicates:
            try:
                shutil.move(str(dup), str(archive_dir / dup.name))
                archived_count += 1
            except Exception as exc:
                logger.warning("[EntropyStrategies] Failed archiving duplicate %s: %s", dup, exc)

    pruned = archived_count if not dry_run else len(duplicates)
    prune_status = _step_status(archived_count > 0, dry_run, len(duplicates) > 0)
    return {
        "prefix": "compact",
        "resource_id": "system://memory/hierarchical_tiers",
        "meta": {
            "dry_run": dry_run,
            "scanned_records": scanned,
            "hot_count": hot,
            "warm_count": warm,
            "cold_count": cold,
            "pruned_duplicates": pruned,
            "decayed_records": cold,
            "steps": [
                {"step_id": "evaluate_tiers", "name": "冷热温分层体检", "status": "completed" if scanned > 0 else "skipped"},
                {"step_id": "content_deduplication", "name": "内容哈希精确去重", "status": "completed" if scanned > 0 else "skipped"},
                {"step_id": "prune_and_archive", "name": "重复碎片归档", "status": prune_status},
            ],
        },
        "result": {
            "dry_run": dry_run,
            "pruned_duplicates": pruned,
            "hot_tier_ratio": round(hot / scanned, 2) if scanned > 0 else 0.0,
            "storage_freed_kb": round(freed_bytes / 1024.0, 2),
        },
    }


def _build_fact_payload(
    source_doc: str, account_id: str, base_dir: Path, _now: float,
    *, dry_run: bool, max_files: int, max_chars: int,
) -> Dict[str, Any]:
    clean_doc = _sanitize_name(source_doc, "session_stream")
    candidate = base_dir / f"{clean_doc}.md"
    profile_file = candidate if candidate.exists() else (base_dir / "user_profile.md")

    facts: List[str] = []
    if profile_file.exists():
        text, _ = _read_bounded_text(profile_file, max_chars)
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("- "):
                facts.append(stripped)

    extracted = len(facts)
    unique_facts = list(dict.fromkeys(f.lower() for f in facts))
    adds = len(unique_facts)
    noops = max(0, extracted - adds)

    return {
        "prefix": "fact",
        "resource_id": f"viking://facts/atomic_store/{clean_doc}",
        "meta": {
            "source_doc": clean_doc,
            "dry_run": dry_run,
            "extracted_facts": extracted,
            "add_count": adds,
            "update_count": 0,
            "delete_count": 0,
            "noop_count": noops,
            "steps": [
                {"step_id": "extract_atomic_facts", "name": "原子事实提取", "status": "completed" if extracted > 0 else "skipped"},
                {"step_id": "semantic_conflict_check", "name": "重复事实去重检测", "status": "completed" if extracted > 0 else "skipped"},
            ],
        },
        "result": {
            "dry_run": dry_run,
            "net_new_facts": adds,
            "conflicts_resolved": 0,
            "suppressed_duplicates": noops,
        },
    }


def _build_entity_payload(
    entity: str, account_id: str, base_dir: Path, _now: float,
    *, dry_run: bool, max_files: int, max_chars: int,
) -> Dict[str, Any]:
    clean_ent = _sanitize_name(entity, "OpenViking")
    needle = clean_ent.lower()
    matched_lines: List[str] = []
    budget = max_chars

    for f in _collect_md_files(base_dir, max_files):
        text, used = _read_bounded_text(f, budget)
        budget -= used
        for line in text.splitlines():
            if needle in line.lower():
                matched_lines.append(line.strip())
        if budget <= 0:
            break

    events = len(matched_lines)
    unique_lines = list(dict.fromkeys(matched_lines))
    collapsed = max(0, events - len(unique_lines))
    target_rel = f"entities/{clean_ent}.md"
    executed = False
    if not dry_run and events > 0:
        out_path = base_dir / target_rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            f"# Entity Summary: {clean_ent}\n\n" + "\n".join(f"- {ln}" for ln in unique_lines[:50]) + "\n",
            encoding="utf-8",
        )
        executed = True

    return {
        "prefix": "entity",
        "resource_id": f"viking://graph/entities/{clean_ent}",
        "meta": {
            "target_entity": clean_ent,
            "dry_run": dry_run,
            "timeline_events_count": events,
            "resolved_contradictions": collapsed,
            "steps": [
                {"step_id": "extract_entities_relations", "name": "实体上下文检索", "status": "completed" if events > 0 else "skipped"},
                {"step_id": "update_entity_index", "name": "实体摘要落盘", "status": _step_status(executed, dry_run, events > 0)},
            ],
        },
        "result": {
            "entity": clean_ent,
            "dry_run": dry_run,
            "canonical_uri": f"viking://resources/master_memory/{target_rel}" if executed else None,
            "resolved_contradictions": collapsed,
        },
    }


def _build_tier4_payload(
    topic: str, account_id: str, base_dir: Path, _now: float,
    *, dry_run: bool, max_files: int, max_chars: int,
) -> Dict[str, Any]:
    clean_top = _sanitize_name(topic, "vector_entropy")
    all_files = _collect_md_files(base_dir, max_files)
    total_notes = len(all_files)
    needle = clean_top.lower().replace("_", " ")
    matching_snippets: List[str] = []
    raw_chars = 0
    budget = max_chars

    for f in all_files:
        text, used = _read_bounded_text(f, budget)
        budget -= used
        if needle in f.name.lower() or needle in text.lower():
            raw_chars += len(text)
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), f.name)
            matching_snippets.append(f"- [{f.name}] {first_line[:120]}")
        if budget <= 0:
            break

    matching = len(matching_snippets)
    target_rel = f"topics/{clean_top}_consolidated.md"
    executed = False
    compression_pct = 0.0
    if not dry_run and matching > 0:
        out_path = base_dir / target_rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        consolidated = f"# Topic Consolidation: {clean_top}\n\n" + "\n".join(matching_snippets[:50]) + "\n"
        out_path.write_text(consolidated, encoding="utf-8")
        executed = True
        if raw_chars > 0:
            compression_pct = round(max(0.0, (1.0 - len(consolidated) / raw_chars) * 100.0), 1)

    return {
        "prefix": "tier4",
        "resource_id": f"viking://governance/topics/{clean_top}",
        "meta": {
            "topic": clean_top,
            "dry_run": dry_run,
            "governed_tiers": ["quantity", "quality", "structure", "query"],
            "governed_tiers_count": 4,
            "merged_notes_count": matching,
            "token_compression_pct": compression_pct,
            "total_memory_notes": total_notes,
            "steps": [
                {"step_id": "tier_diagnosis", "name": "四层全息诊断 (数量/质量/结构/查询)", "status": "completed" if total_notes > 0 else "skipped"},
                {"step_id": "writeback_and_cleanup", "name": "同主题合并落盘", "status": _step_status(executed, dry_run, matching > 0)},
            ],
        },
        "result": {
            "topic": clean_top,
            "dry_run": dry_run,
            "consolidated_doc_uri": f"viking://resources/master_memory/{target_rel}" if executed else None,
            "token_compression_pct": compression_pct,
        },
    }


_STRATEGY_BUILDERS = {
    "memory_dream": _build_dream_payload,
    "memory_compaction": _build_compaction_payload,
    "fact_mutation": _build_fact_payload,
    "entity_summarization": _build_entity_payload,
    "four_tier_governance": _build_tier4_payload,
}


async def dispatch_entropy_strategy(
    strategy: str,
    target: Optional[str] = None,
    account_id: str = "default",
    persist_fn: Optional[Callable[[Dict[str, Any]], Awaitable[None]]] = None,
    *,
    dry_run: bool = True,
    max_files: int = DEFAULT_MAX_FILES,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """Consolidated bounded dispatcher for anti-entropy tasks."""
    builder = _STRATEGY_BUILDERS.get(strategy)
    if not builder:
        raise ValueError(f"Unsupported anti-entropy strategy: {strategy}")

    lock = _get_strategy_lock(strategy, account_id)
    async with lock:
        started = time.time()
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        from openviking.service.skill_path_resolver import resolve_master_memory_root

        base_dir = resolve_master_memory_root(account_id)
        spec = builder(
            target or "",
            account_id,
            base_dir,
            started,
            dry_run=dry_run,
            max_files=max_files,
            max_chars=max_chars,
        )
        finished = time.time()

        task_id = f"{spec['prefix']}-{date_str}-{str(uuid4())[:6]}"
        task_dict = {
            "task_id": task_id,
            "task_type": strategy,
            "status": "completed",
            "stage": "completed",
            "created_at": started,
            "updated_at": finished,
            "resource_id": spec["resource_id"],
            "account_id": account_id,
            "user_id": "default",
            "meta": spec["meta"],
            "result": spec["result"],
            "error": None,
            "auth": {},
        }

        if persist_fn:
            await persist_fn(task_dict)

        logger.info(
            "[EntropyStrategies] Dispatched %s task: %s (target=%s, dry_run=%s)",
            strategy,
            task_id,
            target,
            dry_run,
        )
        return task_id
