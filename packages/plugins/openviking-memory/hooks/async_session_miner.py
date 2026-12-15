#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking 异步会话脱水与记忆挖掘 Worker (v2.0.46 - Async Session Miner)

职责：
1. 运行于独立脱钩后台子进程中，完全不阻塞 IDE 心流与 Stop 钩子 <=50ms 门禁；
2. 每会话原子 PID 锁 (.state/miner_<conv_hash>.lock, O_CREAT|O_EXCL, 60s 僵尸回收)；
3. 后台执行 /api/v1/system/status 轻量探活；
4. 扫描 transcript.jsonl，识别会话执行结果、排障因果链与 Master Memory 对账单；
5. 当会话体积 >= 2MB 或步数 >= 300（且未在 split_ledger.json 中登记）时，写入 .state/split_advisory_<conv_hash>.json。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openviking_plugin_common import (
    acquire_pid_lock,
    atomic_write_json,
    file_lock,
    prune_pending_harvest,
    release_pid_lock,
)

# SECTION: UTF-8 Safeguard
if sys.platform == "win32":
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PLUGIN_VERSION = "2.0.46"
PLUGIN_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = PLUGIN_DIR / "config.json"
CACHE_FILE = PLUGIN_DIR / ".miner_cache.json"
LOG_FILE = PLUGIN_DIR / "session_miner.log"
STATE_DIR = PLUGIN_DIR / ".state"

MINER_LOCK_STALE_SECONDS = 60.0
SPLIT_SIZE_BYTES = int(os.environ.get("OPENVIKING_SPLIT_SIZE_MB", "8")) * 1024 * 1024  # 8MB
SPLIT_STEP_THRESHOLD = int(os.environ.get("OPENVIKING_SPLIT_STEP_THRESHOLD", "1500"))


def log(msg: str) -> None:
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] [SessionMiner] {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def load_config() -> Tuple[str, str]:
    api = os.environ.get("OPENVIKING_API", "").strip()
    key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                if not api:
                    api = str(cfg.get("api_url", "")).strip()
                if not key:
                    key = str(cfg.get("api_key", "")).strip()
        except Exception:
            pass
    return (api or "http://127.0.0.1:1933").rstrip("/"), key


def _ground_entities(text: str) -> List[str]:
    shared_dir = PLUGIN_DIR / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    try:
        from entity_grounder import ground_entities
        return ground_entities(text)
    except Exception:
        return []


def _resolve_workspace_state(cwd: str = "") -> Dict[str, Any]:
    shared_dir = PLUGIN_DIR / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    local_cfg: Dict[str, Any] = {}
    if CONFIG_FILE.exists():
        try:
            local_cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        from workspace_resolver import resolve_workspace_runtime
        return resolve_workspace_runtime(
            cwd=cwd or os.environ.get("OPENVIKING_WORKSPACE", "") or os.getcwd(),
            plugin_config=local_cfg,
            harness="antigravity",
        )
    except Exception:
        return {"peer_id": "", "workspace_root": "", "capture_enabled": True}


def load_cache() -> Dict[str, Any]:
    if CACHE_FILE.exists():
        try:
            with file_lock(CACHE_FILE.with_name(f".{CACHE_FILE.name}.lock")):
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
    return {}


def save_cache(cache: Dict[str, Any]) -> None:
    try:
        atomic_write_json(CACHE_FILE, cache, use_lock=True, fail_open=True)
    except Exception:
        pass


def extract_session_id(transcript_path: Path) -> str:
    """Extract conversation-id from brain/<id>/.system_generated/logs/transcript.jsonl."""
    shared_dir = PLUGIN_DIR / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    try:
        from antigravity_transcript import extract_conv_id
        cid = extract_conv_id(transcript_path)
        if cid:
            return cid
    except Exception:
        pass
    if (
        transcript_path.parent.name == "logs"
        and transcript_path.parent.parent.name == ".system_generated"
        and transcript_path.parent.parent.parent.name
    ):
        return transcript_path.parent.parent.parent.name
    return str(transcript_path.resolve().parent)


def session_conv_hash(conv_id: str) -> str:
    return hashlib.sha256(str(conv_id).encode("utf-8", errors="replace")).hexdigest()[:16]


def probe_backend_status(api: str, key: str, timeout: float = 1.5) -> Tuple[bool, str]:
    """Asynchronous /api/v1/system/status liveness probe (moved out of Stop hook)."""
    url = f"{api.rstrip('/')}/api/v1/system/status"
    headers = {"User-Agent": f"Antigravity-OpenViking-Miner/{PLUGIN_VERSION}"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def maybe_write_split_advisory(
    state_dir: Path,
    conv_id: str,
    transcript_path: Path,
    step_count: int,
    *,
    size_threshold: int = SPLIT_SIZE_BYTES,
    step_threshold: int = SPLIT_STEP_THRESHOLD,
) -> Optional[Path]:
    """Write .state/split_advisory_<conv_hash>.json when session exceeds size/step threshold."""
    if not conv_id:
        return None
    if os.environ.get("OPENVIKING_SPLIT_ADVISORY_ENABLED", "1").strip().lower() in ("0", "false", "off", "no"):
        return None
    try:
        size_bytes = transcript_path.stat().st_size if transcript_path.exists() else 0
    except OSError:
        size_bytes = 0

    reasons: List[str] = []
    if size_threshold > 0 and size_bytes >= size_threshold:
        reasons.append(f"size>={size_threshold // (1024 * 1024)}MB")
    if step_threshold > 0 and step_count >= step_threshold:
        reasons.append(f"steps>={step_threshold}")
    if not reasons:
        return None

    # Check split_ledger.json: skip if this source conversation was already handed over
    ledger_file = state_dir / "split_ledger.json"
    if ledger_file.exists():
        try:
            ledger = json.loads(ledger_file.read_text(encoding="utf-8"))
            if isinstance(ledger, dict) and conv_id in (ledger.get("splits") or {}):
                return None
        except Exception:
            pass

    chash = session_conv_hash(conv_id)
    advisory_file = state_dir / f"split_advisory_{chash}.json"
    if advisory_file.exists():
        # Preserve existing advisory (especially shown=True)
        return None

    payload = {
        "conv_id": conv_id,
        "conv_hash": chash,
        "transcript_path": str(transcript_path),
        "size_bytes": size_bytes,
        "step_count": step_count,
        "reason": ",".join(reasons),
        "created_at": time.time(),
        "shown": False,
    }
    if atomic_write_json(advisory_file, payload, indent=2, use_lock=False, fail_open=True):
        return advisory_file
    return None


def _entry_recorded_experience(entry: Dict[str, Any]) -> bool:
    for tc in entry.get("tool_calls") or entry.get("toolCalls") or []:
        if isinstance(tc, dict):
            name = str(tc.get("name") or "")
            if any(k in name for k in ("record_evolution_lesson", "openviking_write", "openviking_store")):
                return True
    return False


def _resolve_full_transcript(transcript_path: Path) -> Path:
    shared_dir = PLUGIN_DIR / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    try:
        from antigravity_transcript import resolve_transcript_path
        return resolve_transcript_path(transcript_path)
    except Exception:
        return transcript_path


_IN_PROGRESS_STATUSES = {"PENDING", "QUEUED", "WAITING", "RUNNING", "GENERATING"}


def analyze_transcript(transcript_path: Path, after_step: int = -1) -> Dict[str, Any]:
    """脱水分析 transcript.jsonl（优先 transcript_full.jsonl），提取对账单、工具报错及游标进度"""
    effective_path = _resolve_full_transcript(transcript_path)
    if not effective_path.exists():
        return {"error": "transcript_not_found"}

    lines: List[Dict[str, Any]] = []
    try:
        with open(effective_path, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                raw_line = raw_line.strip()
                if raw_line:
                    try:
                        lines.append(json.loads(raw_line))
                    except Exception:
                        break
    except Exception as e:
        return {"error": f"read_error: {e}"}

    total_steps = len(lines)
    has_ledger = False
    ledger_content = ""
    had_error = False
    error_summary = []
    resolved_in_turn = False
    green_violations = []
    detected_cwd = ""
    cursor_step = after_step
    last_terminal_status = ""

    for idx, entry in enumerate(lines):
        if not detected_cwd and isinstance(entry.get("cwd"), str) and entry["cwd"].strip():
            detected_cwd = entry["cwd"].strip()

        step_index = entry.get("step_index")
        index = step_index if isinstance(step_index, int) else idx
        if index <= after_step:
            continue

        step_type = entry.get("type")
        source = entry.get("source")
        status = str(entry.get("status") or "")
        is_turn_step = (
            (step_type == "USER_INPUT" and source in ("USER_EXPLICIT", None, ""))
            or step_type == "PLANNER_RESPONSE"
        )
        if not is_turn_step:
            cursor_step = index
            continue
        if status in _IN_PROGRESS_STATUSES:
            break
        cursor_step = index
        last_terminal_status = status

        content = str(entry.get("content") or "")
        if "体外大脑对账单" in content or "Master Memory Ledger" in content or _entry_recorded_experience(entry):
            has_ledger = True
            if not ledger_content:
                ledger_content = content

        if status in ("ERROR", "FAILED") or "Command exited with code 1" in content:
            had_error = True
            if len(error_summary) < 3:
                snippet = content[:150].replace("\n", " ").strip()
                error_summary.append(snippet)

        if re.search(r"#4ade80|Terminal Neon Green|荧光绿", content):
            green_violations.append(index)

    if had_error and last_terminal_status in ("DONE", "OK"):
        resolved_in_turn = True

    return {
        "total_steps": total_steps,
        "effective_path": str(effective_path),
        "has_ledger": has_ledger,
        "had_error": had_error,
        "error_summary": error_summary,
        "resolved_in_turn": resolved_in_turn,
        "green_violations_count": len(green_violations),
        "last_step_index": cursor_step,
        "detected_cwd": detected_cwd,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenViking Async Session Miner")
    parser.add_argument("--transcript", type=str, required=True, help="Path to transcript.jsonl")
    parser.add_argument("--cwd", type=str, default="", help="Workspace cwd from hook payload")
    args = parser.parse_args()

    transcript_path = Path(args.transcript).resolve()
    conv_id = extract_session_id(transcript_path)
    chash = session_conv_hash(conv_id)
    lock_file = STATE_DIR / f"miner_{chash}.lock"

    # Per-session atomic PID lock (O_CREAT|O_EXCL, 60s stale reclaim)
    if not acquire_pid_lock(lock_file, stale_seconds=MINER_LOCK_STALE_SECONDS):
        return

    try:
        api, key = load_config()
        ok_status, status_detail = probe_backend_status(api, key, timeout=1.5)
        if not ok_status:
            log(f"后端 /api/v1/system/status 探活降级: {status_detail} (继续本地分析)")

        cache = load_cache()
        cached_session = cache.get(str(transcript_path), {})
        last_processed = cached_session.get("last_step_index", -1)

        result = analyze_transcript(transcript_path, after_step=last_processed)
        if "error" in result:
            log(f"跳过处理: {result['error']} ({transcript_path})")
            return

        effective_path = Path(result.get("effective_path") or transcript_path)
        advisory_written = maybe_write_split_advisory(
            STATE_DIR,
            conv_id,
            effective_path,
            int(result["total_steps"]),
        )
        if advisory_written is not None:
            log(f"📌 已写入里程碑分裂建议: {advisory_written.name} (steps={result['total_steps']})")

        ws_state = _resolve_workspace_state(args.cwd or result.get("detected_cwd", ""))
        if not ws_state.get("capture_enabled", True):
            log(f"跳过处理: Workspace 已关闭 capture.enabled ({ws_state.get('workspace_root')})")
            return

        current_last_step = result["last_step_index"]
        if current_last_step <= last_processed:
            return

        cache[str(transcript_path)] = {
            "last_step_index": current_last_step,
            "timestamp": time.time(),
            "has_ledger": result["has_ledger"],
            "resolved_error": result["resolved_in_turn"],
        }
        save_cache(cache)

        log(
            f"会话扫描完成: steps={result['total_steps']}, "
            f"has_ledger={result['has_ledger']}, "
            f"had_error={result['had_error']}, "
            f"self_healed={result['resolved_in_turn']}"
        )

        if result["green_violations_count"] > 0:
            log(f"⚠️ [NO GREEN EVER 警报] 检测到 {result['green_violations_count']} 处疑似绿色历史色值提及！")

        if result["had_error"] and result["resolved_in_turn"] and not result["has_ledger"]:
            pending_dir = PLUGIN_DIR / "pending_harvest"
            pending_dir.mkdir(parents=True, exist_ok=True)
            prune_pending_harvest(pending_dir, ttl_seconds=7 * 86400)
            record_file = pending_dir / f"harvest_{chash}.json"
            ground_text = " ".join(
                [str(ws_state.get("workspace_root", "")), *result.get("error_summary", [])]
            )
            canonical_entities = _ground_entities(ground_text)
            try:
                atomic_write_json(
                    record_file,
                    {
                        "session_id": conv_id,
                        "transcript_path": str(transcript_path),
                        "peer_id": ws_state.get("peer_id", ""),
                        "workspace_root": ws_state.get("workspace_root", ""),
                        "timestamp": datetime.datetime.now().isoformat(),
                        "error_summary": result["error_summary"],
                        "canonical_entities": canonical_entities,
                        "note": "检测到会话成功自愈报错但未显式写入体外大脑，已加入待结晶对账队列",
                    },
                    use_lock=False,
                    fail_open=True,
                )
                log(f"📌 已生成未回填经验候选题材: {record_file.name}")
            except Exception:
                pass
    finally:
        release_pid_lock(lock_file)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"运行异常: {e}")
    sys.exit(0)
