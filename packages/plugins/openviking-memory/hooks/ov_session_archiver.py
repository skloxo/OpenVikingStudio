#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking Antigravity Plugin Session Archiver Hook (v2.0.46 - Zero-IO Detached Worker)
生命周期事件: Stop
职责契约：
1. 本钩子实现 0 网络 IO、0 git 子进程，仅脱钩唤醒后台独立 Miner 进程（耗时 <= 50ms）；
2. 严禁在 Stop 阶段发起阻塞式调用（绝对满足 3s 超时门禁）；
3. 后台探活 (/api/v1/system/status)、会话脱水与里程碑分裂建议由 async_session_miner.py 异步完成。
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

import json
import subprocess
from pathlib import Path


def emit_json(payload: dict) -> None:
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


def extract_hook_context() -> tuple[str, str]:
    try:
        if not sys.stdin.isatty():
            raw = sys.stdin.readline()
            if raw and raw.strip():
                data = json.loads(raw.strip())
                if isinstance(data, dict):
                    tp = str(data.get("transcriptPath") or data.get("transcript_path") or "").strip()
                    cwd = str(
                        data.get("cwd") or data.get("workspacePath") or data.get("workspace_path") or ""
                    ).strip()
                    return tp, cwd
    except Exception:
        pass
    return "", ""


def spawn_async_miner(transcript_path: str, cwd: str = "") -> None:
    miner_script = Path(__file__).resolve().parent / "async_session_miner.py"
    if not miner_script.exists() or not transcript_path or not os.path.exists(transcript_path):
        return

    cmd = [sys.executable, "-X", "utf8", "-E", "-s", "-S", str(miner_script), "--transcript", str(transcript_path)]
    if cwd:
        cmd.extend(["--cwd", cwd])

    popen_kwargs: dict = {
        "close_fds": True,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP
            | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        popen_kwargs["start_new_session"] = True

    try:
        subprocess.Popen(cmd, **popen_kwargs)
    except Exception:
        pass


def main() -> None:
    transcript_path, hook_cwd = extract_hook_context()
    if transcript_path:
        spawn_async_miner(transcript_path, hook_cwd)
    emit_json({})


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        emit_json({})
    sys.exit(0)
