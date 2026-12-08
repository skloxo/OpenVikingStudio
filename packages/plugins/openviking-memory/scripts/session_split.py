#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking Antigravity Milestone Session Split CLI (v2.0.46)

Programmatic milestone handover over Antigravity ConversationService HTTP+JSON with
4-way circuit breakers (Munger D1/D3/D4):
  (a) GetConversation asserts metadata.parentConversationId == "" (blocks subagents/swarms)
  (b) Idempotent .state/split_ledger.json (1 successor per source_conv_id unless --force)
  (c) handover-gen-<N> cap (N < 5 / 24h), 300s cooldown, source steps >= 50 unless --force
  (d) Idle creation (NO auto-executing prompt by default), tag source 'handed-over',
      dirty-git snapshot check (refuse auto-archive on dirty tree unless --snapshot-dirty;
      NEVER runs git stash/reset)
  + Graceful fallback: if ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN missing or HTTP 403,
    prints ready-to-paste Six-Section Handover Brief with exit code 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

if sys.platform == "win32":
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PLUGIN_DIR = Path(__file__).resolve().parent.parent
HOOKS_DIR = PLUGIN_DIR / "hooks"
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

try:
    from openviking_plugin_common import atomic_write_json
except Exception:
    def atomic_write_json(target_path: Path, payload: Any, *, indent: int = 2, use_lock: bool = False, fail_open: bool = False) -> bool:
        target = Path(target_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent), encoding="utf-8")
            os.replace(tmp, target)
            return True
        except Exception:
            if fail_open:
                return False
            raise

MAX_GEN_CAP = 5
MAX_SPLITS_24H = 5
COOLDOWN_SECONDS = 300.0
MIN_SOURCE_STEPS = 50
_GEN_TAG_RE = re.compile(r"^handover-gen-(\d+)$")


class ConversationAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None, fallback_eligible: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.fallback_eligible = fallback_eligible


def call_conversation_service(
    method: str,
    body: Dict[str, Any],
    *,
    ls_address: str,
    csrf_token: str,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Call http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>."""
    addr = ls_address.strip().removeprefix("http://").removeprefix("https://").rstrip("/")
    url = f"http://{addr}/product.v1.ConversationService/{method}"
    headers = {
        "Content-Type": "application/json",
        "Connect-Protocol-Version": "1",
        "x-antigravity-csrf-token": csrf_token,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        detail = ""
        try:
            detail = err.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise ConversationAPIError(
            f"HTTP {err.code} on {method}: {detail or err.reason}",
            status_code=err.code,
            fallback_eligible=(err.code == 403),
        ) from err
    except urllib.error.URLError as err:
        raise ConversationAPIError(
            f"Connection error on {method}: {err.reason}",
            status_code=None,
            fallback_eligible=True,
        ) from err


def find_git_executable() -> str:
    """Resolve git executable from PATH or common Windows/WorkBuddy PortableGit locations."""
    found = shutil.which("git")
    if found:
        return found
    if sys.platform == "win32":
        candidates = [
            Path(r"C:\Program Files\Git\cmd\git.exe"),
            Path(r"C:\Program Files\Git\bin\git.exe"),
            Path.home() / "AppData" / "Local" / "Programs" / "Git" / "cmd" / "git.exe",
        ]
        for wb_base in (
            Path(r"C:\Program Files\WorkBuddy"),
            Path(r"C:\Program Files (x86)\WorkBuddy"),
            Path.home() / "AppData" / "Local" / "Programs" / "WorkBuddy",
        ):
            if wb_base.exists():
                for p in sorted(wb_base.glob("**/PortableGit/cmd/git.exe"), reverse=True):
                    candidates.append(p)
        for cand in candidates:
            if cand.is_file():
                return str(cand)
    return "git"


def collect_git_snapshot(cwd: str | Path) -> Dict[str, Any]:
    """Collect read-only git branch/HEAD/status/diff-stat snapshot (NEVER mutates git state)."""
    work_dir = str(Path(cwd).resolve())
    git_bin = find_git_executable()

    def _run_git(*git_args: str) -> Tuple[int, str]:
        try:
            res = subprocess.run(
                [git_bin, *git_args],
                cwd=work_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3.0,
            )
            return res.returncode, (res.stdout or "").strip()
        except Exception:
            return 1, ""

    rc, branch = _run_git("rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        return {
            "is_git_repo": False,
            "is_dirty": False,
            "branch": "",
            "head": "",
            "status_lines": [],
            "diff_stat": "",
        }
    _, head = _run_git("rev-parse", "--short", "HEAD")
    _, porcelain = _run_git("status", "--porcelain")
    _, diff_stat = _run_git("diff", "--stat")
    status_lines = [ln for ln in porcelain.splitlines() if ln.strip()]
    return {
        "is_git_repo": True,
        "is_dirty": bool(status_lines),
        "branch": branch,
        "head": head,
        "status_lines": status_lines,
        "diff_stat": diff_stat,
    }


def count_transcript_steps(source_conv_id: str, transcript_override: str = "") -> Optional[int]:
    """Count lines in source conversation's transcript.jsonl (or transcript_full.jsonl)."""
    candidates: List[Path] = []
    if transcript_override:
        candidates.append(Path(transcript_override))
    elif source_conv_id:
        base = Path.home() / ".gemini" / "antigravity" / "brain" / source_conv_id / ".system_generated" / "logs"
        candidates.extend([base / "transcript_full.jsonl", base / "transcript.jsonl"])

    for path in candidates:
        if path.is_file():
            try:
                count = 0
                with open(path, "rb") as f:
                    for line in f:
                        if line.strip():
                            count += 1
                return count
            except OSError:
                continue
    return None


def extract_generation_from_tags(tags: List[str]) -> int:
    max_gen = 0
    for tag in tags:
        m = _GEN_TAG_RE.match(str(tag or "").strip())
        if m:
            try:
                max_gen = max(max_gen, int(m.group(1)))
            except ValueError:
                pass
    return max_gen


def load_split_ledger(state_dir: Path) -> Dict[str, Any]:
    ledger_file = state_dir / "split_ledger.json"
    if not ledger_file.exists():
        return {"splits": {}, "history": []}
    try:
        data = json.loads(ledger_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("splits", {})
            data.setdefault("history", [])
            return data
    except Exception:
        pass
    return {"splits": {}, "history": []}


def save_split_ledger(state_dir: Path, ledger: Dict[str, Any]) -> None:
    ledger_file = state_dir / "split_ledger.json"
    atomic_write_json(ledger_file, ledger, indent=2, use_lock=False, fail_open=False)


def build_handover_brief(
    *,
    source_conv_id: str,
    mission: str,
    skills: List[str],
    facts: List[str],
    gotchas: List[str],
    pending: List[str],
    git_snap: Dict[str, Any],
    snapshot_dirty: bool = False,
) -> str:
    """Build standard Six-Section Handover Brief aligned with session-handover SKILL.md."""
    skill_lines = [f"- `{s}`" for s in skills] or ["- `skills/session-handover/SKILL.md`: 三阶交接规约"]
    fact_lines = []
    if git_snap.get("is_git_repo"):
        fact_lines.append(
            f"- **当前 Git 分支/基线**: `{git_snap.get('branch', '?')}` @ `{git_snap.get('head', '?')}`"
            + (" (DIRTY WORKTREE)" if git_snap.get("is_dirty") else " (clean)")
        )
    if source_conv_id:
        fact_lines.append(f"- **源会话 ID**: `{source_conv_id}`")
    for item in facts:
        fact_lines.append(f"- {item}")
    if git_snap.get("is_dirty") and snapshot_dirty:
        fact_lines.append("- **脏工作区文件快照 (`git status --porcelain`)**:")
        for ln in git_snap.get("status_lines", [])[:30]:
            fact_lines.append(f"  - `{ln}`")
        if git_snap.get("diff_stat"):
            fact_lines.append(f"- **Diff 摘要 (`git diff --stat`)**:\n```text\n{git_snap['diff_stat']}\n```")

    gotcha_lines = [f"- 🚫 {g}" for g in gotchas]
    if git_snap.get("is_dirty"):
        gotcha_lines.append(
            "- 🚫 工作区存在未提交改动，新会话开局必须先核对脏文件归属，严禁盲目 `git checkout`/`reset` 覆盖现场。"
        )
    if not gotcha_lines:
        gotcha_lines.append("- 🚫 严禁越过两阶段点火门禁直接修改线上环境或执行破坏性命令。")

    pending_lines = [f"- [ ] {p}" for p in pending] or ["- [ ] 接续上一里程碑剩余任务并完成验收"]

    return "\n".join([
        "# 🚀 会话无缝接力任务单 (Handover Brief)",
        "",
        "## 1. 🎯 [MISSION] 核心使命与业务终局",
        mission or "接续上一会话里程碑任务，保持上下文清爽并零损耗推进剩余工单。",
        "",
        "## 2. 📚 [SKILLS, MEMORY & CREDENTIALS] 开局必载技能、体外记忆与凭据路由",
        *skill_lines,
        "",
        "## 3. 🛡️ [VERIFIED FACTS & TOOLS] 已确认物理事实与预制工具链",
        *fact_lines,
        "",
        "## 4. ⚠️ [GOTCHAS & CONSTRAINTS] 踩坑教训与绝对红线 (避坑视网膜)",
        *gotcha_lines,
        "",
        "## 5. 📋 [PENDING TASKS] 待完成工单 (按优先级排序)",
        *pending_lines,
        "",
        "## 6. ⚡ [FIRST STEP] 新会话开局第 1 个物理动作 (两阶段点火门禁)",
        "- **阶段 A（开局静默备战 · 零硬件/网络副作用）**：仅读取必载技能、体外记忆与工作区状态；未获用户明确“开始”指令前，严禁擅自发起写操作或远程变更。",
        "- **阶段 B（确认就绪待命点火）**：向用户汇报备战就绪，待用户下达“开始”口令后推进第 1 项待办工单。",
    ])


def execute_session_split(
    *,
    source_conv_id: str,
    title: str = "",
    mission: str = "",
    skills: Optional[List[str]] = None,
    facts: Optional[List[str]] = None,
    gotchas: Optional[List[str]] = None,
    pending: Optional[List[str]] = None,
    model: str = "",
    cwd: str = "",
    transcript_path: str = "",
    steps_override: Optional[int] = None,
    auto_prompt: bool = False,
    archive_source: bool = False,
    snapshot_dirty: bool = False,
    force: bool = False,
    dry_run: bool = False,
    env: Optional[Mapping[str, str]] = None,
    state_dir: Optional[Path] = None,
    now_ts: Optional[float] = None,
    api_caller: Any = None,
) -> Dict[str, Any]:
    """Run milestone session split with 4-way circuit breakers and graceful fallback."""
    environ = env if env is not None else os.environ
    st_dir = state_dir if state_dir is not None else (PLUGIN_DIR / ".state")
    now = now_ts if now_ts is not None else time.time()
    caller = api_caller or call_conversation_service

    effective_source_id = (source_conv_id or environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
    work_cwd = cwd or os.getcwd()
    git_snap = collect_git_snapshot(work_cwd)

    brief = build_handover_brief(
        source_conv_id=effective_source_id,
        mission=mission,
        skills=skills or [],
        facts=facts or [],
        gotchas=gotchas or [],
        pending=pending or [],
        git_snap=git_snap,
        snapshot_dirty=snapshot_dirty,
    )

    # Breaker (d) pre-check: dirty git tree refuses auto-archive unless --snapshot-dirty
    if git_snap.get("is_dirty") and archive_source and not snapshot_dirty:
        return {
            "ok": False,
            "status": "blocked",
            "breaker": "dirty_tree_blocks_archive",
            "message": "Git working tree is dirty; commit WIP changes or pass --snapshot-dirty before archiving.",
            "git_dirty_files": git_snap.get("status_lines", []),
            "handover_brief": brief,
        }

    # Graceful fallback when ConversationService env vars are missing
    ls_address = str(environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
    csrf_token = str(environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
    project_id = str(environ.get("ANTIGRAVITY_PROJECT_ID") or "").strip()

    if not ls_address or not csrf_token:
        return {
            "ok": True,
            "status": "fallback",
            "reason": "missing_env_vars",
            "message": "ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN not set; outputting ready-to-paste Handover Brief.",
            "handover_brief": brief,
        }

    if not effective_source_id:
        return {
            "ok": True,
            "status": "fallback",
            "reason": "missing_source_conv_id",
            "message": "Source conversation ID not provided; outputting ready-to-paste Handover Brief.",
            "handover_brief": brief,
        }

    # Breaker (b): idempotent split_ledger.json check
    ledger = load_split_ledger(st_dir)
    splits = ledger.get("splits") if isinstance(ledger.get("splits"), dict) else {}
    history = ledger.get("history") if isinstance(ledger.get("history"), list) else []

    if not force and effective_source_id in splits:
        existing = splits[effective_source_id]
        return {
            "ok": False,
            "status": "blocked",
            "breaker": "already_split",
            "message": f"Source conversation {effective_source_id} already has successor {existing.get('successor_conv_id')}; pass --force to override.",
            "existing_successor": existing.get("successor_conv_id"),
            "handover_brief": brief,
        }

    # Breaker (a): GetConversation asserts parentConversationId == "" (blocks subagents/swarms)
    try:
        conv_resp = caller(
            "GetConversation",
            {"conversationId": effective_source_id},
            ls_address=ls_address,
            csrf_token=csrf_token,
        )
    except ConversationAPIError as err:
        if err.fallback_eligible:
            return {
                "ok": True,
                "status": "fallback",
                "reason": f"api_error_{err.status_code or 'connect'}",
                "message": f"ConversationService unreachable/blocked ({err}); outputting ready-to-paste Handover Brief.",
                "handover_brief": brief,
            }
        return {
            "ok": False,
            "status": "error",
            "message": str(err),
            "handover_brief": brief,
        }

    conv_obj = conv_resp.get("conversation") if isinstance(conv_resp.get("conversation"), dict) else conv_resp
    metadata = conv_obj.get("metadata") if isinstance(conv_obj.get("metadata"), dict) else {}
    annotations = conv_obj.get("annotations") if isinstance(conv_obj.get("annotations"), dict) else {}

    parent_id = str(metadata.get("parentConversationId") or "").strip()
    if parent_id != "":
        return {
            "ok": False,
            "status": "blocked",
            "breaker": "parent_conversation_blocked",
            "message": f"Refused: source conversation is a child/subagent/swarm (parentConversationId={parent_id}).",
            "handover_brief": brief,
        }

    # Breaker (c): handover-gen-<N> cap N<5/24h, 300s cooldown, source steps >= 50
    all_tags: List[str] = []
    for tag_list in (metadata.get("tags"), annotations.get("tags")):
        if isinstance(tag_list, list):
            all_tags.extend(str(t) for t in tag_list if t)
    source_gen = extract_generation_from_tags(all_tags)
    next_gen = source_gen + 1

    if not force:
        if next_gen >= MAX_GEN_CAP:
            return {
                "ok": False,
                "status": "blocked",
                "breaker": "generation_cap_exceeded",
                "message": f"Refused: handover-gen-{next_gen} reaches cap (<{MAX_GEN_CAP}); pass --force to override.",
                "handover_brief": brief,
            }

        recent_24h = [
            h for h in history
            if isinstance(h, dict) and (now - float(h.get("created_at") or 0.0)) < 86400.0
        ]
        if len(recent_24h) >= MAX_SPLITS_24H:
            return {
                "ok": False,
                "status": "blocked",
                "breaker": "daily_split_cap_exceeded",
                "message": f"Refused: {len(recent_24h)} splits in last 24h (cap {MAX_SPLITS_24H}); pass --force to override.",
                "handover_brief": brief,
            }

        if history:
            last_ts = max(float(h.get("created_at") or 0.0) for h in history if isinstance(h, dict))
            elapsed = now - last_ts
            if 0 <= elapsed < COOLDOWN_SECONDS:
                return {
                    "ok": False,
                    "status": "blocked",
                    "breaker": "cooldown_active",
                    "message": f"Refused: last split was {int(elapsed)}s ago (<{int(COOLDOWN_SECONDS)}s cooldown); pass --force to override.",
                    "handover_brief": brief,
                }

        source_steps = (
            steps_override
            if steps_override is not None
            else count_transcript_steps(effective_source_id, transcript_path)
        )
        if source_steps is not None and source_steps < MIN_SOURCE_STEPS:
            return {
                "ok": False,
                "status": "blocked",
                "breaker": "insufficient_steps",
                "message": f"Refused: source conversation has only {source_steps} steps (<{MIN_SOURCE_STEPS}); pass --force to override.",
                "handover_brief": brief,
            }

    # Build CreateConversation request (idle creation by default: NO prompt unless --auto-prompt)
    eff_title = title.strip() or f"Handover (gen-{next_gen}): {(mission or effective_source_id)[:40]}"
    eff_model = model.strip() or str(environ.get("ANTIGRAVITY_MODEL") or "pro").strip()
    eff_project_id = project_id or str(metadata.get("projectId") or "").strip()

    create_body: Dict[str, Any] = {
        "title": eff_title,
        "model": eff_model,
        "tags": ["handover", f"handover-gen-{next_gen}", f"from-{effective_source_id[:8]}"],
    }
    if eff_project_id:
        create_body["projectId"] = eff_project_id
    if auto_prompt:
        create_body["prompt"] = [{"text": brief}]

    if dry_run:
        return {
            "ok": True,
            "status": "dry_run",
            "create_body": create_body,
            "next_gen": next_gen,
            "git_dirty": bool(git_snap.get("is_dirty")),
            "handover_brief": brief,
        }

    try:
        created_resp = caller(
            "CreateConversation",
            create_body,
            ls_address=ls_address,
            csrf_token=csrf_token,
        )
    except ConversationAPIError as err:
        if err.fallback_eligible:
            return {
                "ok": True,
                "status": "fallback",
                "reason": f"api_error_{err.status_code or 'connect'}",
                "message": f"CreateConversation blocked ({err}); outputting ready-to-paste Handover Brief.",
                "handover_brief": brief,
            }
        return {
            "ok": False,
            "status": "error",
            "message": str(err),
            "handover_brief": brief,
        }

    new_conv = created_resp.get("conversation") if isinstance(created_resp.get("conversation"), dict) else created_resp
    successor_id = str(new_conv.get("id") or "").strip()

    # Tag source conversation with 'handed-over' (preserving existing annotations.tags)
    existing_ann_tags = [str(t) for t in (annotations.get("tags") or []) if t]
    if "handed-over" not in existing_ann_tags:
        existing_ann_tags.append("handed-over")
    update_annotations: Dict[str, Any] = {"tags": existing_ann_tags}
    if archive_source and (not git_snap.get("is_dirty") or snapshot_dirty):
        update_annotations["archived"] = True

    tagged_source = False
    try:
        caller(
            "UpdateConversation",
            {
                "conversationId": effective_source_id,
                "annotations": update_annotations,
            },
            ls_address=ls_address,
            csrf_token=csrf_token,
        )
        tagged_source = True
    except ConversationAPIError:
        tagged_source = False

    # Persist idempotent ledger entry
    record = {
        "source_conv_id": effective_source_id,
        "successor_conv_id": successor_id,
        "created_at": now,
        "gen": next_gen,
        "title": eff_title,
        "idle": not auto_prompt,
        "archived_source": bool(update_annotations.get("archived", False)),
    }
    splits[effective_source_id] = record
    history.append(record)
    ledger["splits"] = splits
    ledger["history"] = history[-100:]
    save_split_ledger(st_dir, ledger)

    return {
        "ok": True,
        "status": "created",
        "source_conv_id": effective_source_id,
        "successor_conv_id": successor_id,
        "gen": next_gen,
        "idle": not auto_prompt,
        "tagged_source": tagged_source,
        "archived_source": bool(update_annotations.get("archived", False)),
        "git_dirty": bool(git_snap.get("is_dirty")),
        "handover_brief": brief,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="OpenViking Antigravity Milestone Session Split CLI")
    parser.add_argument("--source-conv-id", default="", help="Source conversation ID (defaults to ANTIGRAVITY_CONVERSATION_ID)")
    parser.add_argument("--title", default="", help="Title for the new successor conversation")
    parser.add_argument("--mission", default="", help="1-2 sentence mission summary")
    parser.add_argument("--skill", action="append", default=[], dest="skills", help="Skill/memory URI to load (repeatable)")
    parser.add_argument("--fact", action="append", default=[], dest="facts", help="Verified fact (repeatable)")
    parser.add_argument("--gotcha", action="append", default=[], dest="gotchas", help="Gotcha/constraint (repeatable)")
    parser.add_argument("--pending", action="append", default=[], dest="pending", help="Pending task (repeatable)")
    parser.add_argument("--model", default="", help="Target model alias/ID (default: ANTIGRAVITY_MODEL or 'pro')")
    parser.add_argument("--cwd", default="", help="Working directory for git snapshot check")
    parser.add_argument("--transcript", default="", help="Explicit path to source transcript.jsonl")
    parser.add_argument("--steps", type=int, default=None, help="Override source step count")
    parser.add_argument("--auto-prompt", action="store_true", help="Send Handover Brief as auto-executing prompt (default: idle creation)")
    parser.add_argument("--archive-source", action="store_true", help="Archive source conversation after tagging (refused on dirty git unless --snapshot-dirty)")
    parser.add_argument("--snapshot-dirty", action="store_true", help="Allow dirty worktree snapshot embedded into Handover Brief Sections 3 & 4")
    parser.add_argument("--force", action="store_true", help="Bypass ledger/gen/cooldown/steps circuit breakers")
    parser.add_argument("--dry-run", action="store_true", help="Preview request and brief without calling API")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON result")

    args = parser.parse_args(argv)
    result = execute_session_split(
        source_conv_id=args.source_conv_id,
        title=args.title,
        mission=args.mission,
        skills=args.skills,
        facts=args.facts,
        gotchas=args.gotchas,
        pending=args.pending,
        model=args.model,
        cwd=args.cwd,
        transcript_path=args.transcript,
        steps_override=args.steps,
        auto_prompt=args.auto_prompt,
        archive_source=args.archive_source,
        snapshot_dirty=args.snapshot_dirty,
        force=args.force,
        dry_run=args.dry_run,
    )

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = result.get("status")
        if status == "created":
            print(f"[CREATED] successor={result['successor_conv_id']} gen={result['gen']} idle={result['idle']} tagged={result['tagged_source']}")
            print()
            print(result["handover_brief"])
        elif status == "fallback":
            print(f"[FALLBACK: {result.get('reason')}] {result.get('message')}")
            print()
            print(result["handover_brief"])
        elif status == "dry_run":
            print(f"[DRY_RUN] next_gen={result['next_gen']} create_body={json.dumps(result['create_body'], ensure_ascii=False)}")
            print()
            print(result["handover_brief"])
        else:
            print(f"[{str(status).upper()}: {result.get('breaker', 'error')}] {result.get('message')}", file=sys.stderr)

    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
