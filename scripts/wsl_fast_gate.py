#!/usr/bin/env python3
"""Run heavy WSL2 gates on native ext4 staging dirs to bypass 9P/DrvFs IO latency."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

EXT4_NODE_MODULES = Path("/home/skloxo/services/openviking/node_modules")
PYTEST_BIN = "/home/skloxo/.local/bin/pytest"


def _ensure_symlink(link_path: Path, target: Path) -> None:
    if link_path.is_symlink():
        if os.readlink(link_path) == str(target):
            return
        link_path.unlink()
    elif link_path.exists():
        shutil.rmtree(link_path) if link_path.is_dir() else link_path.unlink()
    link_path.symlink_to(target)


def _sync_copy_if_changed(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    if dst.exists():
        s_stat, d_stat = src.stat(), dst.stat()
        if s_stat.st_size == d_stat.st_size and int(s_stat.st_mtime) == int(d_stat.st_mtime):
            return
    shutil.copy2(src, dst)


def _run_rsync(args: list[str]) -> None:
    subprocess.run(["rsync", *args], check=True)


def run_vitest(repo: Path, extra_args: list[str]) -> int:
    stage = Path("/tmp/ov_gate_vitest")
    stage.mkdir(parents=True, exist_ok=True)
    _run_rsync(["-a", "--delete", f"{repo / 'src'}/", f"{stage / 'src'}/"])
    for fname in ("package.json", "tsconfig.json", "vite.config.ts"):
        _sync_copy_if_changed(repo / fname, stage / fname)
    if (repo / "docs").exists():
        _ensure_symlink(stage / "docs", repo / "docs")
    nm_target = EXT4_NODE_MODULES if (EXT4_NODE_MODULES / ".bin" / "vitest").exists() else (repo / "node_modules")
    _ensure_symlink(stage / "node_modules", nm_target)
    cmd = [str(stage / "node_modules" / ".bin" / "vitest"), *(extra_args or ["run", "src", "--reporter=dot"])]
    return subprocess.run(cmd, cwd=stage).returncode


def run_pytest(repo: Path, extra_args: list[str]) -> int:
    stage = Path("/tmp/ov_gate_pytest")
    stage.mkdir(parents=True, exist_ok=True)
    sources = [
        str(repo / item)
        for item in ("openviking", "openviking_cli", "openviking_gateway", "scripts", "tests", "pyproject.toml")
        if (repo / item).exists()
    ]
    _run_rsync(["-a", "--delete", "--exclude=__pycache__", "--exclude=.pytest_cache", *sources, f"{stage}/"])
    for link_dir in ("examples", "packages", "build_support", "docs", "mcp-openviking"):
        if (repo / link_dir).exists():
            _ensure_symlink(stage / link_dir, repo / link_dir)
    pytest_exe = PYTEST_BIN if Path(PYTEST_BIN).exists() else "pytest"
    return subprocess.run([pytest_exe, *extra_args], cwd=stage).returncode


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in ("vitest", "pytest"):
        print("Usage: wsl_fast_gate.py <vitest|pytest> [args...]", file=sys.stderr)
        return 2
    repo = Path.cwd().resolve()
    mode, extra = argv[1], argv[2:]
    return run_vitest(repo, extra) if mode == "vitest" else run_pytest(repo, extra)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
