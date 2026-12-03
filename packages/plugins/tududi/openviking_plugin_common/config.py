# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared plugin config loader (SSOT)."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Tuple

from .atomic import atomic_write_json


def load_plugin_config(
    anchor_file: str | Path,
    default_api: str = "http://127.0.0.1:1933",
) -> Tuple[str, str, Path]:
    """Load `(api_url, api_key, plugin_dir)` from env vars or `plugin_dir/config.json`."""
    plugin_dir = Path(anchor_file).resolve().parent.parent
    config_file = plugin_dir / "config.json"
    api = os.environ.get("OPENVIKING_API", "").strip()
    key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    if config_file.exists():
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if not api:
                    api = str(data.get("api_url", "")).strip()
                if not key:
                    key = str(data.get("api_key", "")).strip()
        except Exception:
            pass
    api = api or default_api
    return api.rstrip("/"), key, plugin_dir


def is_hook_enabled_in_cloud(
    api: str,
    key: str,
    plugin_dir: Path,
    hook_id: str,
    *,
    timeout: float = 1.2,
    ttl_seconds: float = 60.0,
) -> bool:
    """Check cloud user-cockpit hook switch with 60s TTL local atomic cache (fail-open)."""
    cache_file = Path(plugin_dir) / ".caps_cache.json"
    now = time.time()
    if cache_file.exists():
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
                if now - cached.get("timestamp", 0) < ttl_seconds:
                    hooks_state = cached.get("hooks_state")
                    if isinstance(hooks_state, dict) and hook_id in hooks_state:
                        return bool(hooks_state[hook_id])
                    if hook_id == "ov_pre_invocation" and "enabled" in cached:
                        return bool(cached["enabled"])
        except Exception:
            pass

    try:
        url = f"{api}/api/v1/system/client-capabilities?plugin_id=openviking-memory"
        headers = {
            "User-Agent": "Antigravity-OpenViking-Plugin/2.0.42",
            "X-OpenViking-Plugin": "openviking-memory",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            hooks = data.get("hooks", [])
            hooks_state = {
                h["id"]: bool(h.get("enabled", True))
                for h in hooks
                if isinstance(h, dict) and h.get("id")
            }
            is_enabled = hooks_state.get(hook_id, True)
            try:
                atomic_write_json(
                    cache_file,
                    {
                        "timestamp": now,
                        "enabled": hooks_state.get("ov_pre_invocation", True),
                        "hooks_state": hooks_state,
                    },
                )
            except Exception:
                pass
            return is_enabled
    except Exception:
        return True
