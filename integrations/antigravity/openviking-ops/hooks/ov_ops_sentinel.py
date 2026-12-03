#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OpenViking Ops Sentinel Hook (SessionStart / Heartbeat).
概念漂移与死信自愈巡检心跳钩子：会话启动时探测 /api/v1/system/status 与死信队列状态。
"""

import json
import os
from pathlib import Path
import sys
import urllib.request


def _resolve_ops_endpoint() -> tuple[str, str]:
    endpoint = os.environ.get("OPENVIKING_ENDPOINT", "").strip()
    api_key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    cfg_file = Path(__file__).resolve().parent.parent / "config.json"
    if cfg_file.is_file():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
            if not endpoint:
                endpoint = str(cfg.get("endpoint") or cfg.get("apiBase") or "").strip()
            if not api_key:
                api_key = str(cfg.get("apiKey") or cfg.get("api_key") or "").strip()
        except Exception:
            pass
    return (endpoint or "http://127.0.0.1:1933").rstrip("/"), api_key


def _probe_json(url: str, api_key: str, timeout: float = 2.0) -> dict | None:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def main():
    try:
        raw = sys.stdin.read()
        _ = json.loads(raw) if raw.strip() else {}
        base_url, api_key = _resolve_ops_endpoint()
        status_data = _probe_json(f"{base_url}/api/v1/system/status", api_key)
        dlq_pending = None
        try:
            dlq_data = _probe_json(f"{base_url}/api/v1/system/dead-letters", api_key)
            if isinstance(dlq_data, dict):
                dlq_pending = dlq_data.get("pending_count", dlq_data.get("total"))
        except Exception:
            pass

        if isinstance(status_data, dict):
            sys.stderr.write(
                f"[OpenViking-Ops Sentinel] 运维探活正常 ({base_url}), dead_letters={dlq_pending}.\n"
            )
    except Exception as exc:
        sys.stderr.write(f"[OpenViking-Ops Sentinel] Fail-Open 探活降级: {exc}\n")
    sys.exit(0)


if __name__ == "__main__":
    main()
