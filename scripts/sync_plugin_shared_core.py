#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Synchronize SSOT shared plugin cores (`packages/shared-core` & `packages/openviking_plugin_common`).

Usage:
  python scripts/sync_plugin_shared_core.py          # Sync all targets from SSOT
  python scripts/sync_plugin_shared_core.py --check  # Verify zero drift (exit 1 on mismatch)
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
SHARED_CORE_JS = ROOT / "packages" / "shared-core"
SHARED_CORE_PY = ROOT / "packages" / "openviking_plugin_common"

SCHEMA_TARGETS = [
    ROOT / "packages" / "plugins" / "keepass-vault" / "schema.js",
    ROOT / "packages" / "plugins" / "openviking-memory" / "schema.js",
    ROOT / "packages" / "plugins" / "tududi" / "schema.js",
    ROOT / "integrations" / "antigravity" / "keepass-vault" / "schema.js",
    ROOT / "integrations" / "antigravity" / "openviking-memory" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-keepass-vault" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-fleet" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-memory" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-ops" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking" / "schema.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-search-gateway" / "schema.js",
]

BRIDGE_TARGETS = [
    ROOT / "packages" / "plugins" / "keepass-vault" / "local-config-bridge.js",
    ROOT / "packages" / "plugins" / "openviking-memory" / "local-config-bridge.js",
    ROOT / "packages" / "plugins" / "tududi" / "local-config-bridge.js",
    ROOT / "integrations" / "antigravity" / "keepass-vault" / "local-config-bridge.js",
    ROOT / "integrations" / "antigravity" / "openviking-memory" / "local-config-bridge.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-keepass-vault" / "local-config-bridge.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-fleet" / "local-config-bridge.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-memory" / "local-config-bridge.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-ops" / "local-config-bridge.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking" / "local-config-bridge.js",
]

KEEPASS_INDEX_TARGETS = [
    ROOT / "integrations" / "antigravity" / "keepass-vault" / "index.js",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-keepass-vault" / "index.js",
]

SHARED_DIR_TARGETS = [
    ROOT / "packages" / "plugins" / "openviking-memory" / "shared",
    ROOT / "integrations" / "antigravity" / "openviking-memory" / "shared",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-fleet" / "shared",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-memory" / "shared",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-ops" / "shared",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking" / "shared",
]

PY_COMMON_TARGETS = [
    ROOT / "packages" / "plugins" / "openviking-memory" / "hooks" / "openviking_plugin_common",
    ROOT / "integrations" / "antigravity" / "openviking-memory" / "hooks" / "openviking_plugin_common",
    ROOT / "integrations" / "deepseek-harness" / "dsh-plugin-openviking-memory" / "hooks" / "openviking_plugin_common",
    ROOT / "packages" / "plugins" / "tududi" / "openviking_plugin_common",
]


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sync_file(src: Path, dst: Path, check_only: bool) -> bool:
    if dst.exists() and _file_hash(src) == _file_hash(dst):
        return True
    if check_only:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def _sync_dir(src_dir: Path, dst_dir: Path, check_only: bool) -> List[Path]:
    drifted: List[Path] = []
    for src_file in sorted(src_dir.rglob("*")):
        if src_file.is_dir() or "__pycache__" in src_file.parts or src_file.suffix == ".pyc":
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        if not _sync_file(src_file, dst_file, check_only=check_only):
            drifted.append(dst_file)
    return drifted


def run_sync(*, check_only: bool = False) -> Tuple[int, List[Path]]:
    drifted: List[Path] = []
    pairs: List[Tuple[Path, Path]] = []

    schema_src = SHARED_CORE_JS / "schema.js"
    for t in SCHEMA_TARGETS:
        pairs.append((schema_src, t))

    bridge_src = SHARED_CORE_JS / "local-config-bridge.js"
    for t in BRIDGE_TARGETS:
        pairs.append((bridge_src, t))

    kp_src = ROOT / "packages" / "plugins" / "keepass-vault" / "index.js"
    for t in KEEPASS_INDEX_TARGETS:
        pairs.append((kp_src, t))

    for src, dst in pairs:
        if not _sync_file(src, dst, check_only=check_only):
            drifted.append(dst)

    shared_src = SHARED_CORE_JS / "shared"
    for dst_dir in SHARED_DIR_TARGETS:
        drifted.extend(_sync_dir(shared_src, dst_dir, check_only=check_only))

    for dst_dir in PY_COMMON_TARGETS:
        drifted.extend(_sync_dir(SHARED_CORE_PY, dst_dir, check_only=check_only))

    return len(pairs) + len(SHARED_DIR_TARGETS) + len(PY_COMMON_TARGETS), drifted


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync/verify plugin shared core SSOT.")
    parser.add_argument("--check", action="store_true", help="Check only; exit 1 if drift found.")
    args = parser.parse_args()

    total, drifted = run_sync(check_only=args.check)
    if args.check and drifted:
        print(f"DRIFT DETECTED ({len(drifted)} file(s)):")
        for p in drifted[:20]:
            print(f"  - {p.relative_to(ROOT)}")
        return 1
    mode = "CHECK PASS" if args.check else "SYNC COMPLETE"
    print(f"[{mode}] targets={total}, drifted={len(drifted)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
