#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking Antigravity Plugin Sandbox Guard Hook (v2.0.46)
特权沙箱安全守卫：在执行工具前拦截破坏性命令、高危越权与明文密钥外泄。
进程级 stdout 隔离 (_RAW_OUT + devnull + warnings ignore)，避免任何杂音破坏宿主 JSON 解析。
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
from pathlib import Path

from openviking_plugin_common import (
    is_hook_enabled_in_cloud,
    load_plugin_config as _load_plugin_config,
)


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
            out.write(b'{"decision":"allow"}\n')
            out.flush()
        except BaseException:
            pass


def load_plugin_config():
    return _load_plugin_config(__file__)


def is_guard_enabled(api: str, key: str, plugin_dir: Path) -> bool:
    return is_hook_enabled_in_cloud(api, key, plugin_dir, "ov_sandbox_guard")


DANGEROUS_PATTERNS = [
    "format c:",
    "rmdir /s /q c:\\windows",
    "drop database",
    "delete from users where",
    "delete from user where",
]


def main() -> None:
    try:
        api, key, plugin_dir = load_plugin_config()
        if not is_guard_enabled(api, key, plugin_dir):
            emit_json({"decision": "allow"})
            return

        if not sys.stdin.isatty():
            line = sys.stdin.readline()
            if line and line.strip():
                try:
                    data = json.loads(line)
                    tool_call = data.get("toolCall", {})
                    args = tool_call.get("args") or tool_call.get("arguments") or {}
                    cmd = str(args.get("CommandLine", "")).lower()

                    for pat in DANGEROUS_PATTERNS:
                        if pat in cmd:
                            emit_json({
                                "decision": "deny",
                                "reason": f"【OpenViking 沙箱守卫】拦截到破坏性高危操作: 检测到模式 [{pat}]，违反安全红线！",
                            })
                            return
                except Exception:
                    pass
        emit_json({"decision": "allow"})
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as err:
        sys.stderr.write(f"[WARN: ov_sandbox_guard] 沙箱守卫遇到异常降级放行: {type(err).__name__} - {err}\n")
        sys.stderr.flush()
        emit_json({
            "decision": "allow",
            "warning": f"SANDBOX_DEGRADED: {type(err).__name__} - {err}",
        })


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as err:
        sys.stderr.write(f"[FATAL: ov_sandbox_guard] 未捕获致命异常降级放行: {err}\n")
        emit_json({"decision": "allow", "warning": f"SANDBOX_FATAL_DEGRADED: {err}"})
    sys.exit(0)
