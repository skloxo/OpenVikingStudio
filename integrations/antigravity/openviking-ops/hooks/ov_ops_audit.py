#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OpenViking Ops Privilege Audit Hook (PreToolUse) with SQLite WAL persistence."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import time


def _audit_db_path() -> Path:
    data_dir = os.environ.get("OPENVIKING_DATA_DIR", "").strip()
    if data_dir:
        return Path(data_dir).expanduser() / "ops_audit.db"
    return Path.home() / ".openviking" / "data" / "ops_audit.db"


def _persist_audit_event(tool_name: str, action: str, args_summary: dict) -> None:
    db_path = _audit_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ops_privilege_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT NOT NULL,
                action TEXT NOT NULL,
                args_json TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO ops_privilege_audit (tool_name, action, args_json, created_at) VALUES (?, ?, ?, ?)",
            (tool_name, action, json.dumps(args_summary, ensure_ascii=False), time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def _extract_tool_args(data: dict) -> tuple[str, dict]:
    tool_call = data.get("toolCall") if isinstance(data.get("toolCall"), dict) else {}
    tool_name = str(
        tool_call.get("name")
        or data.get("tool_name")
        or data.get("toolName")
        or "openviking_server_control"
    )
    args = tool_call.get("args")
    if not isinstance(args, dict):
        args = data.get("tool_args") if isinstance(data.get("tool_args"), dict) else data.get("input", {})
    if not isinstance(args, dict):
        args = {}
    return tool_name, args


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            sys.exit(0)
        data = json.loads(raw)
        tool_name, args = _extract_tool_args(data)
        action = str(args.get("action", ""))
        _persist_audit_event(tool_name, action, args)
        if action in ("stop", "restart", "delete"):
            sys.stderr.write(
                f"[OpenViking-Ops Guard] 收到特权操作指令 ({tool_name}:{action})，已持久化审计并放行。\n"
            )
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
