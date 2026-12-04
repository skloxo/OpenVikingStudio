#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check plugin version parity across packages/plugins, integrations/antigravity, and host config."""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CANONICAL_PLUGINS = REPO_ROOT / "packages" / "plugins"
LEGACY_PLUGINS = REPO_ROOT / "integrations" / "antigravity"
INSTALLED_PLUGINS = Path.home() / ".gemini" / "config" / "plugins"
CFG_PATH = Path.home() / ".gemini" / "config" / "config.json"


def _read_plugin_version(plugin_dir: Path) -> str:
    pj = plugin_dir / "plugin.json"
    if not pj.exists():
        return "N/A"
    try:
        return str(json.loads(pj.read_text(encoding="utf-8")).get("version", "N/A"))
    except Exception:
        return "N/A"


def _discover_plugins() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for root in (LEGACY_PLUGINS, CANONICAL_PLUGINS):
        if not root.is_dir():
            continue
        for p_dir in sorted(root.iterdir()):
            if p_dir.is_dir() and (p_dir / "plugin.json").exists():
                found[p_dir.name] = p_dir
    return found


def main() -> int:
    cfg_plugins: dict = {}
    if CFG_PATH.is_file():
        try:
            cfg_plugins = json.loads(CFG_PATH.read_text(encoding="utf-8")).get("plugins", {})
        except Exception:
            cfg_plugins = {}

    print("| 插件名称 | 母本 plugin.json | 已安装 plugin.json | 宿主 config.json | 状态 |")
    print("| :--- | :--- | :--- | :--- | :--- |")

    drift_count = 0
    for p_name, p_dir in sorted(_discover_plugins().items()):
        repo_ver = _read_plugin_version(p_dir)
        inst_ver = _read_plugin_version(INSTALLED_PLUGINS / p_name)
        cfg_ver = "N/A"
        if p_name in cfg_plugins and isinstance(cfg_plugins[p_name], dict):
            p_info = cfg_plugins[p_name]
            cfg_ver = str(p_info.get("installedFrom", {}).get("version", p_info.get("version", "N/A")))

        if inst_ver == "N/A" and cfg_ver == "N/A":
            ok = repo_ver != "N/A"
        else:
            ok = (repo_ver == inst_ver == cfg_ver) and repo_ver != "N/A"
        status = "PASS" if ok else "DRIFT"
        if not ok:
            drift_count += 1
        print(f"| {p_name} | {repo_ver} | {inst_ver} | {cfg_ver} | {status} |")

    return 0 if drift_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
