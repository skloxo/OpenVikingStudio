#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared Antigravity transcript helpers for PreInvocation & Stop hooks."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

IN_PROGRESS_STATUSES = frozenset({"PENDING", "QUEUED", "WAITING", "RUNNING", "GENERATING"})


def resolve_transcript_path(transcript_path: str | Path) -> Path:
    """Prefer sibling ``transcript_full.jsonl`` when ``transcript.jsonl`` is passed."""
    path = Path(transcript_path)
    if path.name == "transcript.jsonl":
        full_path = path.with_name("transcript_full.jsonl")
        if full_path.exists():
            return full_path
    return path


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def should_skip_pre_invocation_wakeup(
    payload: dict,
    transcript_path: str | Path | None,
    cleaned_query: str,
    clean_fn: Callable[[str], str] | None = None,
) -> bool:
    """Skip duplicate recall inside tool loops or reactive wakeups (subagent/timer/Stop)."""
    invocation_num = payload.get("invocationNum")
    if invocation_num is not None:
        try:
            if int(invocation_num) != 0:
                return True
        except (TypeError, ValueError):
            pass

    if not transcript_path:
        return False

    resolved = resolve_transcript_path(transcript_path)
    if not resolved.exists():
        return False

    initial_steps = payload.get("initialNumSteps")
    limit = initial_steps if isinstance(initial_steps, int) and initial_steps > 0 else None

    last_user_step = -1
    last_user_text: str | None = None
    model_ran_since_user = False
    saw_step = False
    normalizer = clean_fn or _normalize_ws

    try:
        with open(resolved, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    step = json.loads(raw_line)
                except Exception:
                    break
                index = step.get("step_index")
                if isinstance(index, int) and limit is not None and index >= limit:
                    break
                saw_step = True
                step_type = step.get("type")
                source = step.get("source")
                if step_type == "USER_INPUT" and source in ("USER_EXPLICIT", None, ""):
                    last_user_step = index if isinstance(index, int) else last_user_step + 1
                    truncated = step.get("truncated_fields") or []
                    if isinstance(truncated, list) and "content" in truncated:
                        last_user_text = None
                    else:
                        last_user_text = _normalize_ws(normalizer(str(step.get("content") or "")))
                    model_ran_since_user = False
                elif last_user_step >= 0 and source == "MODEL":
                    model_ran_since_user = True
    except Exception:
        return False

    if not saw_step:
        return False
    if last_user_step < 0 or model_ran_since_user:
        pending = _normalize_ws(cleaned_query)
        if pending and last_user_text is not None and pending != last_user_text:
            return False
        return True
    return False
