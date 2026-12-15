# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Cross-bucket canonical URI deduplication for retrieval FindResult (#803)."""

from __future__ import annotations

import re
from typing import Any

_LEGACY_AGENT_SKILL_RE = re.compile(r"^viking://agent/skills/(.+)$", re.IGNORECASE)
_CANONICAL_SKILL_RE = re.compile(r"^viking://resources/skills/(.+)$", re.IGNORECASE)
_MASTER_LESSON_RE = re.compile(
    r"^viking://resources/master_memory/evolution_lessons/([^/]+)$", re.IGNORECASE
)
_USER_EXP_LESSON_RE = re.compile(
    r"^viking://user/[^/]+/memories/experiences/([^/]+)$", re.IGNORECASE
)


def canonical_dedup_key(uri: str) -> tuple[str, int]:
    """Return ``(dedup_key, authority_rank)`` where higher rank wins on ties.

    Normalizes:
    - ``viking://agent/skills/<rest>`` <-> ``viking://resources/skills/<rest>``
    - ``viking://user/<uid>/memories/experiences/<file>`` <->
      ``viking://resources/master_memory/evolution_lessons/<file>``
    """
    norm = str(uri or "").strip().rstrip("/")
    if not norm:
        return ("", 0)
    m = _CANONICAL_SKILL_RE.match(norm)
    if m:
        return (f"skill:{m.group(1).lower()}", 2)
    m = _LEGACY_AGENT_SKILL_RE.match(norm)
    if m:
        return (f"skill:{m.group(1).lower()}", 1)
    m = _MASTER_LESSON_RE.match(norm)
    if m:
        return (f"lesson:{m.group(1).lower()}", 2)
    m = _USER_EXP_LESSON_RE.match(norm)
    if m:
        return (f"lesson:{m.group(1).lower()}", 1)
    return (f"uri:{norm.lower()}", 1)


def _item_uri(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("uri") or "")
    return str(getattr(item, "uri", "") or "")


def _item_score(item: Any) -> float:
    val = item.get("score", 0.0) if isinstance(item, dict) else getattr(item, "score", 0.0)
    try:
        return float(val or 0.0)
    except (TypeError, ValueError):
        return 0.0


def deduplicate_find_result(result: Any) -> Any:
    """Remove duplicate URIs and legacy/mirrored copies across FindResult buckets in-place."""
    if result is None:
        return result

    buckets = ("resources", "skills", "memories")
    best_by_key: dict[str, tuple[int, float, str, int]] = {}
    for bucket in buckets:
        items = getattr(result, bucket, None)
        if not isinstance(items, list):
            continue
        for idx, item in enumerate(items):
            key, rank = canonical_dedup_key(_item_uri(item))
            if not key:
                continue
            score = _item_score(item)
            candidate = (rank, score, bucket, idx)
            prev = best_by_key.get(key)
            if prev is None or (candidate[0], candidate[1]) > (prev[0], prev[1]):
                best_by_key[key] = candidate

    winners = {(b, i) for (_, _, b, i) in best_by_key.values()}
    for bucket in buckets:
        items = getattr(result, bucket, None)
        if not isinstance(items, list):
            continue
        kept = [
            item
            for idx, item in enumerate(items)
            if not canonical_dedup_key(_item_uri(item))[0] or (bucket, idx) in winners
        ]
        if len(kept) != len(items):
            setattr(result, bucket, kept)

    return result
