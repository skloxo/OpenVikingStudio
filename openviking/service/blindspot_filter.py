# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Conversational chatter filter for blindspot deficit intake (#803)."""

from __future__ import annotations

import re

_ACK_PHRASES = frozenset(
    {
        "同意",
        "继续",
        "好的",
        "好",
        "可以",
        "可以的",
        "好，可以的",
        "确认",
        "收到",
        "明白",
        "谢谢",
        "ok",
        "yes",
        "no",
        "done",
        "continue",
        "proceed",
    }
)

_CHATTER_PREFIX_RE = re.compile(
    r"^(?:@\[Quote\]|我还在|对，其实|好，可以|看看今天|还有什么|基本一致|请帮我|帮我看看|你觉得|要不要|是不是)",
    re.IGNORECASE,
)
_SENTENCE_PUNCT_RE = re.compile(r"[。！？!?；;]")
_CLAUSE_PUNCT_RE = re.compile(r"[，,、]")


def is_conversational_chatter(text: str) -> bool:
    """Return True when a query is conversational chatter rather than a knowledge lookup."""
    clean = str(text or "").strip()
    if not clean:
        return True
    low = clean.lower().rstrip("。！？!?. ")
    if low in _ACK_PHRASES:
        return True
    if "@[quote]" in low or "@[item]" in low:
        return True
    # Long multi-sentence chat messages from PreInvocation hooks are not entity lookups.
    if len(clean) > 80:
        return True
    if len(clean) > 36 and len(_SENTENCE_PUNCT_RE.findall(clean)) >= 1:
        return True
    if len(clean) > 28 and len(_CLAUSE_PUNCT_RE.findall(clean)) >= 2:
        return True
    if _CHATTER_PREFIX_RE.match(clean):
        return True
    return False
