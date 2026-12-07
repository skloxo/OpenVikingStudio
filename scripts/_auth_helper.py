# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared API credential helper for OpenViking operational scripts."""

from __future__ import annotations

import json
import os
from pathlib import Path


def load_root_api_key() -> str:
    """Resolve OpenViking API key from env, ~/.openviking/ov.conf, or root_key.txt."""
    for env_name in ("OPENVIKING_ROOT_API_KEY", "OPENVIKING_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val

    home_ov = Path.home() / ".openviking"
    conf_file = home_ov / "ov.conf"
    if conf_file.exists():
        try:
            data = json.loads(conf_file.read_text(encoding="utf-8-sig"))
            key = str((data.get("server") or {}).get("root_api_key") or "").strip()
            if key:
                return key
        except Exception:
            pass

    key_file = home_ov / "data" / "root_key.txt"
    if key_file.exists():
        try:
            key = key_file.read_text(encoding="utf-8").strip()
            if key:
                return key
        except Exception:
            pass

    return ""


def get_api_base_url() -> str:
    """Resolve OpenViking server base URL from env or localhost default."""
    return os.environ.get("OPENVIKING_SERVER_URL", "http://127.0.0.1:1933").rstrip("/")
