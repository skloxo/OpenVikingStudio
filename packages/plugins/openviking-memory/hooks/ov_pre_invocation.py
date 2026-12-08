#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking Antigravity Plugin PreInvocation Hook (v2.0.46)
自包含钩子：
- 进程级 stdout 物理隔离（_RAW_OUT + devnull + warnings ignore）
- O(1) 尾部 64KB 读取 + 全局单调时钟硬预算 (2.8s)
- Layer-1 USER_INPUT 游标/哈希短路 (<1ms, 0 网络 IO)
- Layer-2 会话级 URI 去重 (25 轮 / 3600s TTL) + 双信号 Compaction 复位
- Layer-3 score_threshold (默认 0.45 / 显式召回 0.25) + Fail-Open + Rank-2 相对落差 (0.85)
- 里程碑会话分裂建议单次消费 (split_advisory_<conv_hash>.json)
"""

import os
import sys
import warnings

_RAW_OUT = getattr(sys.stdout, "buffer", None)
_STDOUT_ISOLATED = False


def _enable_stdout_isolation() -> None:
    global _RAW_OUT, _STDOUT_ISOLATED
    if _STDOUT_ISOLATED:
        return
    if _RAW_OUT is None:
        _RAW_OUT = getattr(sys.stdout, "buffer", None)
    warnings.filterwarnings("ignore")
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except Exception:
        pass
    _STDOUT_ISOLATED = True


if __name__ == "__main__":
    _enable_stdout_isolation()

import hashlib
import json
import random
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openviking_plugin_common import (
    atomic_write_json,
    is_hook_enabled_in_cloud as _is_hook_enabled_in_cloud,
    load_plugin_config as _load_plugin_config,
    prune_old_files,
)

PLUGIN_VERSION = "2.0.46"
BUDGET_SECONDS = 2.8
TAIL_READ_BYTES = 65536
DEDUP_MAX_TURNS = 25
DEDUP_TTL_SECONDS = 3600.0
STATE_GC_PROBABILITY = 0.05
STATE_GC_TTL_SECONDS = 7 * 86400.0
STATE_GC_MAX_DELETE = 50
DEFAULT_SCORE_THRESHOLD = 0.45
EXPLICIT_RECALL_THRESHOLD = 0.25
RANK2_TOP1_RATIO = 0.85
EXPLICIT_RECALL_KEYWORDS = ("规范", "sop", "架构", "之前", "上次", "viking://")


def _ensure_shared_path(plugin_dir: Optional[Path] = None) -> None:
    base = plugin_dir if plugin_dir is not None else Path(__file__).resolve().parent.parent
    shared_dir = base / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))


def load_plugin_config() -> Tuple[str, str, Path]:
    return _load_plugin_config(__file__)


def is_hook_enabled_in_cloud(api: str, key: str, plugin_dir: Path, timeout: float = 1.2) -> bool:
    """带 60s TTL 缓存，动态感知云端用户中心是否开启了 ov_pre_invocation"""
    return _is_hook_enabled_in_cloud(api, key, plugin_dir, "ov_pre_invocation", timeout=timeout)


def _remaining_timeout(deadline: float, cap: float = 1.5, floor: float = 0.3) -> Optional[float]:
    rem = deadline - time.monotonic()
    if rem <= 0.15:
        return None
    if rem < floor:
        return max(0.15, rem)
    return min(cap, max(floor, rem))


def emit_json(payload: dict, raw_out: Any = None) -> None:
    out = raw_out
    if out is None:
        out = _RAW_OUT if _STDOUT_ISOLATED else getattr(sys.stdout, "buffer", None)
    if out is None:
        return
    try:
        data = json.dumps(payload, ensure_ascii=False)
        out.write(data.encode("utf-8", errors="replace") + b"\n")
        out.flush()
    except BaseException:
        try:
            out.write(b"{}\n")
            out.flush()
        except BaseException:
            pass


def clean_query(query: str) -> str:
    """Strip Antigravity/OpenViking XML, metadata, prefetch, and mention wrappers."""
    if not query:
        return ""
    text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", " ", query, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</?USER_REQUEST\b[^>]*>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"【OpenViking 核心记忆预取[^】]*】(?:\s*\n\s*-\s*\[[^\]]+\]:[^\n]*)*", " ", text)
    text = re.sub(r"Comments on artifact URI:[^\n]*", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"@\[[^\]]*\]", " ", text)
    text = re.sub(r"^\s*@[a-zA-Z0-9_-]+\s*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _short_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def _read_tail_lines_fallback(path: str | Path, max_bytes: int = TAIL_READ_BYTES) -> List[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            offset = max(0, size - max_bytes)
            f.seek(offset, os.SEEK_SET)
            chunk = f.read(max_bytes)
        lines = chunk.decode("utf-8", errors="replace").splitlines()
        if offset > 0 and lines:
            lines = lines[1:]
        return lines
    except Exception:
        return []


def extract_hook_context_v2() -> Dict[str, Any]:
    """Read stdin payload & O(1) last 64KB of transcript for cursor/compaction/query."""
    query = ""
    hook_cwd = ""
    stdin_payload: Dict[str, Any] = {}
    conv_id = ""
    transcript_path = ""
    user_input_sig = ""
    max_step_idx = -1
    latest_compaction_sig = ""

    _ensure_shared_path()
    try:
        from antigravity_transcript import (
            extract_conv_id,
            read_tail_lines,
            resolve_transcript_path,
        )
    except Exception:
        extract_conv_id = None  # type: ignore[assignment]
        read_tail_lines = None  # type: ignore[assignment]
        resolve_transcript_path = None  # type: ignore[assignment]

    try:
        if not sys.stdin.isatty():
            line = sys.stdin.readline()
            if line and line.strip():
                data = json.loads(line.strip())
                if isinstance(data, dict):
                    stdin_payload = data
                hook_cwd = str(
                    stdin_payload.get("cwd")
                    or stdin_payload.get("workspacePath")
                    or stdin_payload.get("workspace_path")
                    or ""
                ).strip()
                raw_tp = str(
                    stdin_payload.get("transcriptPath")
                    or stdin_payload.get("transcript_path")
                    or ""
                ).strip()
                fallback_cid = str(
                    stdin_payload.get("conversationId")
                    or stdin_payload.get("conversation_id")
                    or ""
                ).strip()
                if extract_conv_id is not None:
                    conv_id = extract_conv_id(raw_tp, fallback_id=fallback_cid)
                else:
                    conv_id = fallback_cid or raw_tp

                if raw_tp:
                    if resolve_transcript_path is not None:
                        try:
                            transcript_path = str(resolve_transcript_path(raw_tp))
                        except Exception:
                            transcript_path = raw_tp
                    else:
                        transcript_path = raw_tp

                transcript_query = ""
                transcript_user_sig = ""
                fallback_user_query = ""
                fallback_user_sig = ""

                if transcript_path and os.path.exists(transcript_path):
                    if read_tail_lines is not None:
                        tail_lines, _ = read_tail_lines(transcript_path, max_bytes=TAIL_READ_BYTES)
                    else:
                        tail_lines = _read_tail_lines_fallback(transcript_path, max_bytes=TAIL_READ_BYTES)

                    for raw_line in tail_lines:
                        stripped = raw_line.strip()
                        if not stripped:
                            continue
                        try:
                            entry = json.loads(stripped)
                        except Exception:
                            continue
                        if not isinstance(entry, dict):
                            continue
                        if not hook_cwd and isinstance(entry.get("cwd"), str) and entry["cwd"].strip():
                            hook_cwd = entry["cwd"].strip()
                        step_idx = entry.get("step_index")
                        if isinstance(step_idx, int) and step_idx > max_step_idx:
                            max_step_idx = step_idx
                        entry_type = str(entry.get("type") or "")
                        upper_type = entry_type.upper()
                        if "COMPACT" in upper_type or "CONTEXT_SUMMARY" in upper_type:
                            c_step = step_idx if isinstance(step_idx, int) else -1
                            latest_compaction_sig = f"{c_step}:{_short_sha256(stripped)}"
                        if entry_type == "USER_INPUT" and entry.get("content"):
                            content = str(entry["content"]).strip()
                            if content:
                                u_step = step_idx if isinstance(step_idx, int) else -1
                                sig = f"{u_step}:{_short_sha256(stripped)}"
                                source = entry.get("source")
                                if source in ("USER_EXPLICIT", None, ""):
                                    transcript_query = content
                                    transcript_user_sig = sig
                                else:
                                    fallback_user_query = content
                                    fallback_user_sig = sig

                if not transcript_query and fallback_user_query:
                    transcript_query = fallback_user_query
                    transcript_user_sig = fallback_user_sig

                stdin_last_input = (
                    stdin_payload["lastUserInput"].strip()
                    if isinstance(stdin_payload.get("lastUserInput"), str)
                    else ""
                )
                if stdin_last_input and (
                    not transcript_query
                    or clean_query(stdin_last_input) != clean_query(transcript_query)
                ):
                    query = stdin_last_input
                    user_input_sig = f"stdin:{max_step_idx}:{_short_sha256(stdin_last_input)}"
                elif transcript_query:
                    query = transcript_query
                    user_input_sig = transcript_user_sig
    except Exception:
        pass

    return {
        "query": query,
        "hook_cwd": hook_cwd or os.environ.get("OPENVIKING_WORKSPACE", "") or os.getcwd(),
        "stdin_payload": stdin_payload,
        "conv_id": conv_id,
        "transcript_path": transcript_path,
        "user_input_sig": user_input_sig,
        "max_step_idx": max_step_idx,
        "latest_compaction_sig": latest_compaction_sig,
    }


def extract_hook_context() -> Tuple[str, str, Dict[str, Any]]:
    ctx = extract_hook_context_v2()
    return ctx["query"], ctx["hook_cwd"], ctx["stdin_payload"]


def extract_query_from_stdin() -> str:
    query, _, _ = extract_hook_context()
    return query


def _load_local_config(plugin_dir: Path) -> Dict[str, Any]:
    cfg_file = plugin_dir / "config.json"
    if cfg_file.exists():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _resolve_workspace_state(plugin_dir: Path, hook_cwd: str, local_cfg: Optional[Dict[str, Any]] = None) -> dict:
    _ensure_shared_path(plugin_dir)
    cfg = local_cfg if local_cfg is not None else _load_local_config(plugin_dir)
    try:
        from workspace_resolver import resolve_workspace_runtime
        return resolve_workspace_runtime(cwd=hook_cwd, plugin_config=cfg, harness="antigravity")
    except Exception:
        return {"peer_id": "", "peer_scope": "all", "recall_enabled": True}


def _conv_hash(conv_id: str) -> str:
    return hashlib.sha256(str(conv_id).encode("utf-8", errors="replace")).hexdigest()[:16]


def _state_dir(plugin_dir: Path) -> Path:
    return plugin_dir / ".state"


def _load_session_state(state_file: Path) -> Dict[str, Any]:
    if not state_file.exists():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_session_state(state_file: Path, state: Dict[str, Any]) -> None:
    atomic_write_json(state_file, state, indent=2, use_lock=False, fail_open=True)
    if random.random() < STATE_GC_PROBABILITY:
        prune_old_files(
            state_file.parent,
            "prefetch_*.json",
            ttl_seconds=STATE_GC_TTL_SECONDS,
            max_delete=STATE_GC_MAX_DELETE,
        )


def _consume_split_advisory(plugin_dir: Path, conv_id: str) -> str:
    if not conv_id:
        return ""
    advisory_file = _state_dir(plugin_dir) / f"split_advisory_{_conv_hash(conv_id)}.json"
    if not advisory_file.exists():
        return ""
    try:
        advisory = json.loads(advisory_file.read_text(encoding="utf-8"))
        if not isinstance(advisory, dict) or advisory.get("shown"):
            return ""
        steps = int(advisory.get("step_count") or 0)
        size_mb = float(advisory.get("size_bytes") or 0) / (1024 * 1024)
        advisory["shown"] = True
        advisory["shown_at"] = time.time()
        atomic_write_json(advisory_file, advisory, indent=2, use_lock=False, fail_open=True)
        return (
            f"⚠️ [会话体积预警] 当前会话已达 {steps} 步 / {size_mb:.1f}MB，"
            "建议完成当前里程碑后执行 scripts/session_split.py 或触发 session-handover 交接开新会话。"
        )
    except Exception:
        return ""


def _resolve_score_threshold(
    target_query: str,
    ws_state: Dict[str, Any],
    local_cfg: Dict[str, Any],
) -> float:
    base = DEFAULT_SCORE_THRESHOLD
    for candidate in (ws_state.get("score_threshold"), local_cfg.get("score_threshold")):
        if candidate is not None and not isinstance(candidate, bool):
            try:
                base = float(candidate)
                break
            except (TypeError, ValueError):
                pass
    lowered = target_query.lower()
    if any(kw in lowered for kw in EXPLICIT_RECALL_KEYWORDS):
        return EXPLICIT_RECALL_THRESHOLD
    return base


def _prune_injected_uris(
    raw_injected: Any,
    *,
    current_turn: int,
    now: float,
) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw_injected, dict):
        return {}
    active: Dict[str, Dict[str, Any]] = {}
    for uri, meta in raw_injected.items():
        if not isinstance(uri, str) or not isinstance(meta, dict):
            continue
        try:
            turn_age = current_turn - int(meta.get("turn", 0))
            time_age = now - float(meta.get("ts", 0.0))
        except (TypeError, ValueError):
            continue
        if turn_age < DEDUP_MAX_TURNS and time_age < DEDUP_TTL_SECONDS:
            active[uri] = {"turn": int(meta.get("turn", 0)), "ts": float(meta.get("ts", 0.0))}
    return active


def filter_ranked_items(
    items: List[Dict[str, Any]],
    *,
    threshold: float,
    active_uris: set[str],
    max_items: int = 2,
) -> List[Dict[str, Any]]:
    """Apply Layer-2 URI dedup + Layer-3 threshold (Fail-Open on None) + Rank-2 relative floor."""
    selected: List[Dict[str, Any]] = []
    top1_score: Optional[float] = None
    seen_in_batch: set[str] = set()

    for item in items:
        if not isinstance(item, dict):
            continue
        uri = str(item.get("uri") or "").strip()
        if not uri or uri in active_uris or uri in seen_in_batch:
            continue

        raw_score = item.get("score")
        parsed_score: Optional[float] = None
        if raw_score is not None and not isinstance(raw_score, bool):
            try:
                parsed_score = float(raw_score)
            except (TypeError, ValueError):
                parsed_score = None

        if parsed_score is not None:
            if parsed_score < threshold:
                continue
            if len(selected) >= 1 and top1_score is not None:
                if parsed_score < top1_score * RANK2_TOP1_RATIO:
                    continue

        selected.append(item)
        seen_in_batch.add(uri)
        if len(selected) == 1 and parsed_score is not None:
            top1_score = parsed_score
        if len(selected) >= max_items:
            break

    return selected


def _emit_advisory_or_empty(advisory_line: str) -> None:
    if advisory_line:
        emit_json({"injectSteps": [{"ephemeralMessage": advisory_line}]})
    else:
        emit_json({})


def main() -> None:
    deadline = time.monotonic() + BUDGET_SECONDS
    api, key, plugin_dir = load_plugin_config()
    ctx = extract_hook_context_v2()

    conv_id = ctx["conv_id"]
    user_input_sig = ctx["user_input_sig"]
    max_step_idx = ctx["max_step_idx"]
    latest_compaction_sig = ctx["latest_compaction_sig"]
    state_file = _state_dir(plugin_dir) / f"prefetch_{_conv_hash(conv_id)}.json" if conv_id else None
    session_state = _load_session_state(state_file) if state_file is not None else {}

    # Layer-1: USER_INPUT cursor/hash short-circuit (<1ms, 0 network IO)
    if state_file is not None and user_input_sig and session_state.get("last_user_input_sig") == user_input_sig:
        advisory_line = _consume_split_advisory(plugin_dir, conv_id)
        _emit_advisory_or_empty(advisory_line)
        return

    t_cloud = _remaining_timeout(deadline, cap=1.2)
    if t_cloud is None or not is_hook_enabled_in_cloud(api, key, plugin_dir, timeout=t_cloud):
        emit_json({})
        return

    local_cfg = _load_local_config(plugin_dir)
    ws_state = _resolve_workspace_state(plugin_dir, ctx["hook_cwd"], local_cfg=local_cfg)
    if not ws_state.get("recall_enabled", True):
        emit_json({})
        return

    target_query = clean_query(ctx["query"])
    if not target_query or len(target_query) < 2:
        advisory_line = _consume_split_advisory(plugin_dir, conv_id)
        _emit_advisory_or_empty(advisory_line)
        return

    try:
        from antigravity_transcript import should_skip_pre_invocation_wakeup
        stdin_payload = ctx["stdin_payload"]
        tp = stdin_payload.get("transcriptPath") or stdin_payload.get("transcript_path")
        if should_skip_pre_invocation_wakeup(stdin_payload, tp, target_query, clean_fn=clean_query):
            advisory_line = _consume_split_advisory(plugin_dir, conv_id)
            _emit_advisory_or_empty(advisory_line)
            return
    except Exception:
        pass

    lowered = target_query.lower()
    if lowered in {"ok", "yes", "好", "好的", "收到", "继续", "同意"}:
        advisory_line = _consume_split_advisory(plugin_dir, conv_id)
        _emit_advisory_or_empty(advisory_line)
        return

    bypass_keywords = ("自检", "health", "whoami", "selfcheck", "自查", "ping", "体检")
    known_slash_commands = {
        "/learn", "/goal", "/schedule", "/browser", "/plan", "/compact",
        "/boost", "/teamwork", "/automation", "/clear", "/reset", "/help", "/grill-me",
    }
    first_token = target_query.split()[0].lower() if target_query.split() else ""
    if any(k in lowered for k in bypass_keywords) or first_token in known_slash_commands:
        advisory_line = _consume_split_advisory(plugin_dir, conv_id)
        _emit_advisory_or_empty(advisory_line)
        return

    # Layer-2: Compaction reset + active session URI dedup table
    now = time.time()
    turn_count = int(session_state.get("turn_count") or 0) + 1
    prev_max_step = session_state.get("last_max_step_idx")
    compacted = False
    if latest_compaction_sig and latest_compaction_sig != session_state.get("last_compaction_sig"):
        compacted = True
    if (
        max_step_idx >= 0
        and isinstance(prev_max_step, int)
        and prev_max_step >= 0
        and max_step_idx < prev_max_step
    ):
        compacted = True

    if compacted:
        injected_uris: Dict[str, Dict[str, Any]] = {}
    else:
        injected_uris = _prune_injected_uris(
            session_state.get("injected_uris"),
            current_turn=turn_count,
            now=now,
        )

    # Layer-3: score_threshold + Rank-2 relative floor
    effective_threshold = _resolve_score_threshold(target_query, ws_state, local_cfg)
    t_search = _remaining_timeout(deadline, cap=1.5)
    selected_items: List[Dict[str, Any]] = []

    if t_search is not None:
        url = f"{api}/api/v1/search/find"
        find_body: Dict[str, Any] = {
            "query": target_query[:300],
            "limit": 4,
            "score_threshold": effective_threshold,
        }
        if ws_state.get("peer_scope") == "actor":
            find_body["peer_scope"] = "actor"
        payload = json.dumps(find_body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": f"Antigravity-OpenViking-Plugin/{PLUGIN_VERSION}",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if ws_state.get("peer_id"):
            headers["X-OpenViking-Actor-Peer"] = str(ws_state["peer_id"])

        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=t_search) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                raw_items = data.get("result", {}).get("resources", [])
                if isinstance(raw_items, list):
                    selected_items = filter_ranked_items(
                        raw_items,
                        threshold=effective_threshold,
                        active_uris=set(injected_uris.keys()),
                        max_items=2,
                    )
        except Exception:
            selected_items = []

    for r in selected_items:
        uri = str(r.get("uri") or "").strip()
        if uri:
            injected_uris[uri] = {"turn": turn_count, "ts": now}

    if state_file is not None and user_input_sig:
        new_state = {
            "conv_id": conv_id,
            "last_user_input_sig": user_input_sig,
            "turn_count": turn_count,
            "last_max_step_idx": max_step_idx,
            "last_compaction_sig": latest_compaction_sig or session_state.get("last_compaction_sig", ""),
            "updated_at": now,
            "injected_uris": injected_uris,
        }
        _save_session_state(state_file, new_state)

    advisory_line = _consume_split_advisory(plugin_dir, conv_id)

    lines: List[str] = []
    if selected_items:
        lines.append(f"【OpenViking 核心记忆预取 ({api})】")
        for r in selected_items:
            uri = r.get("uri", "")
            abstract = (r.get("abstract") or "").replace("\n", " ").strip()
            if len(abstract) > 180:
                abstract = abstract[:180] + "..."
            lines.append(f"- [{uri}]: {abstract}")

    if advisory_line:
        lines.append(advisory_line)

    if lines:
        emit_json({"injectSteps": [{"ephemeralMessage": "\n".join(lines)}]})
        return

    emit_json({})


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        emit_json({})
    sys.exit(0)
