# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared plugin config loader (SSOT)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Tuple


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
