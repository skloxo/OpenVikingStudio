#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared Antigravity transcript helpers for PreInvocation & Stop hooks."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Callable, Tuple

IN_PROGRESS_STATUSES = frozenset({"PENDING", "QUEUED", "WAITING", "RUNNING", "GENERATING"})
TAIL_READ_BYTES = 65536


def resolve_transcript_path(transcript_path: str | Path) -> Path:
    """Prefer sibling ``transcript_full.jsonl`` when ``transcript.jsonl`` is passed."""
    path = Path(transcript_path)
    if path.name == "transcript.jsonl":
        full_path = path.with_name("transcript_full.jsonl")
        if full_path.exists():
            return full_path
    return path


def extract_conv_id(transcript_path: str | Path | None, fallback_id: str = "") -> str:
    """Extract canonical conversation ID from brain/<id>/.system_generated/logs/transcript*.jsonl."""
    if fallback_id and str(fallback_id).strip():
        return str(fallback_id).strip()
    if not transcript_path:
        return ""
    try:
        p = Path(transcript_path)
        if (
            p.parent.name == "logs"
            and p.parent.parent.name == ".system_generated"
            and p.parent.parent.parent.name
        ):
            return p.parent.parent.parent.name
        # Fallback for non-standard paths (e.g. unit test temp dirs): use resolved parent dir or path
        return str(p.resolve().parent) if p.name in ("transcript.jsonl", "transcript_full.jsonl") else str(p.resolve())
    except Exception:
        return str(transcript_path)


def conv_hash(conv_id: str) -> str:
    """Return 16-hex-char SHA256 shard key for a conversation ID."""
    return hashlib.sha256(str(conv_id).encode("utf-8", errors="replace")).hexdigest()[:16]


def read_tail_lines(path: str | Path, max_bytes: int = TAIL_READ_BYTES) -> Tuple[list[str], bool]:
    """O(1) tail read of up to `max_bytes` bytes from a JSONL transcript.

    Returns ``(lines, truncated_head)``. When ``truncated_head`` is True, the
    first partial line cut at the seek boundary is discarded.
    """
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            offset = max(0, size - max_bytes)
            f.seek(offset, os.SEEK_SET)
            chunk = f.read(max_bytes)
        text = chunk.decode("utf-8", errors="replace")
        lines = text.splitlines()
        truncated_head = offset > 0
        if truncated_head and lines:
            lines = lines[1:]
        return lines, truncated_head
    except Exception:
        return [], False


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

    lines, truncated_head = read_tail_lines(resolved, max_bytes=TAIL_READ_BYTES)
    for raw_line in lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            step = json.loads(raw_line)
        except Exception:
            continue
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
        elif source == "MODEL" and (last_user_step >= 0 or truncated_head):
            model_ran_since_user = True

    if not saw_step:
        return False
    if last_user_step < 0 or model_ran_since_user:
        pending = _normalize_ws(cleaned_query)
        if pending and last_user_text is not None and pending != last_user_text:
            return False
        return True
    return False
