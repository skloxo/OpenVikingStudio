#!/usr/bin/env python3
"""Standard idempotent sync from Windows workspace to WSL2 OpenViking service directory."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_SRC = Path("/mnt/c/Users/Skl/Desktop/Workspace/coding/OpenVikingStudio")
DEFAULT_DST = Path("/home/skloxo/services/openviking")
SYNC_DIRS = ("openviking", "openviking_cli", "openviking_gateway", "mcp-openviking")


def check_drift(src: Path, dst: Path) -> int:
    total = 0
    for rel in SYNC_DIRS:
        s_dir, d_dir = src / rel, dst / rel
        if not s_dir.exists() or not d_dir.exists():
            continue
        p = subprocess.run(
            ["diff", "-rq", "--exclude=__pycache__", "--exclude=*.pyc", str(s_dir), str(d_dir)],
            capture_output=True,
            text=True,
        )
        lines = [line for line in p.stdout.splitlines() if line.strip()]
        total += len(lines)
        print(f"[{rel}] drift={len(lines)}")
        for line in lines[:20]:
            print(f"  {line}")
    return total


def sync_all(src: Path, dst: Path, restart: bool) -> int:
    for rel in SYNC_DIRS:
        s_dir, d_dir = src / rel, dst / rel
        if not s_dir.exists():
            continue
        d_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["rsync", "-a", "--delete", "--exclude=__pycache__", "--exclude=*.pyc", f"{s_dir}/", f"{d_dir}/"],
            check=True,
        )
    if restart:
        subprocess.run(["systemctl", "--user", "restart", "openviking.service"], check=True)
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen("http://127.0.0.1:1933/health", timeout=2) as resp:
                    if resp.status == 200:
                        print("SERVICE: active & /health 200 OK")
                        return 0
            except Exception:
                time.sleep(0.5)
        print("ERROR: /health did not return 200 within 25s", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Sync OpenVikingStudio backend code to WSL2 service dir")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--dst", type=Path, default=DEFAULT_DST)
    parser.add_argument("--check", action="store_true", help="Only report drift count without writing")
    parser.add_argument("--no-restart", action="store_true", help="Sync files without restarting service")
    args = parser.parse_args(argv)
    if args.check:
        return 1 if check_drift(args.src, args.dst) > 0 else 0
    return sync_all(args.src, args.dst, restart=not args.no_restart)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
