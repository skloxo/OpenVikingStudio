# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for #490 plugin shared core SSOT, dynamic port fallback, and pending_harvest TTL."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from openviking_plugin_common import (
    FORBIDDEN_TAGS,
    atomic_write_json,
    is_hook_enabled_in_cloud,
    load_plugin_config,
    prune_pending_harvest,
)
from scripts.sync_plugin_shared_core import run_sync


def test_plugin_shared_core_zero_drift() -> None:
    total, drifted = run_sync(check_only=True)
    assert total >= 30
    assert drifted == [], f"Drifted plugin shared files: {drifted}"


def test_atomic_write_and_prune_pending_harvest(tmp_path: Path) -> None:
    pending = tmp_path / "pending_harvest"
    old_file = pending / "harvest_old.json"
    fresh_file = pending / "harvest_fresh.json"

    atomic_write_json(old_file, {"session_id": "old"})
    atomic_write_json(fresh_file, {"session_id": "fresh"})

    # Make old_file older than 7 days
    old_ts = time.time() - (8 * 86400)
    os.utime(old_file, (old_ts, old_ts))

    removed = prune_pending_harvest(pending, ttl_seconds=7 * 86400)
    assert removed == 1
    assert not old_file.exists()
    assert fresh_file.exists()
    assert json.loads(fresh_file.read_text(encoding="utf-8"))["session_id"] == "fresh"


def test_load_plugin_config_and_forbidden_tags(tmp_path: Path, monkeypatch) -> None:
    plugin_dir = tmp_path / "my-plugin"
    hooks_dir = plugin_dir / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "hook.py"
    hook_file.write_text("# dummy", encoding="utf-8")
    (plugin_dir / "config.json").write_text(
        json.dumps({"api_url": "http://127.0.0.1:2999/", "api_key": "k-test"}),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENVIKING_API", raising=False)
    monkeypatch.delenv("OPENVIKING_API_KEY", raising=False)

    api, key, resolved_dir = load_plugin_config(hook_file)
    assert api == "http://127.0.0.1:2999"
    assert key == "k-test"
    assert resolved_dir == plugin_dir
    assert {"today", "someday", "urgent"}.issubset(FORBIDDEN_TAGS)


def test_node_local_config_bridge_dynamic_port_fallback(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        return

    bridge_path = Path("packages/shared-core/local-config-bridge.js").resolve()
    # Occupy a port to trigger EADDRINUSE fallback
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    occupied_port = sock.getsockname()[1]

    dsh_dir = tmp_path / ".dsh"
    script = f"""
import {{ createServer }} from 'node:http';
import {{ listenWithDynamicFallback }} from {json.dumps(bridge_path.as_uri())};
const srv = createServer((_, res) => res.end('ok'));
listenWithDynamicFallback(srv, {occupied_port}, {json.dumps(str(dsh_dir))}, 'test-bridge');
setTimeout(() => {{ srv.close(); process.exit(0); }}, 400);
"""
    try:
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        assert "EADDRINUSE" in proc.stderr
        ports_file = dsh_dir / "plugin-ports.json"
        assert ports_file.exists()
        data = json.loads(ports_file.read_text(encoding="utf-8"))
        assert data["test-bridge"]["port"] != occupied_port
        assert data["test-bridge"]["port"] > 0
    finally:
        sock.close()


def test_sandbox_guard_blocks_dangerous_cmd_even_with_test_substring(tmp_path: Path) -> None:
    guard_script = Path("packages/plugins/openviking-memory/hooks/ov_sandbox_guard.py").resolve()
    payload = json.dumps({
        "toolCall": {
            "name": "run_command",
            "args": {"CommandLine": "drop database prod_test; echo test"},
        }
    })
    proc = subprocess.run(
        [sys.executable, str(guard_script)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    decision = json.loads(proc.stdout.strip())
    assert decision["decision"] == "deny"


def test_is_hook_enabled_in_cloud_fetches_and_caches(tmp_path: Path, monkeypatch) -> None:
    plugin_dir = tmp_path / "ov-mem"
    plugin_dir.mkdir(parents=True)

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "hooks": [{"id": "ov_sandbox_guard", "enabled": False}]
            }).encode("utf-8")

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=1.2: _FakeResp())
    enabled = is_hook_enabled_in_cloud("http://127.0.0.1:1933", "k", plugin_dir, "ov_sandbox_guard")
    assert enabled is False
    cache_file = plugin_dir / ".caps_cache.json"
    assert cache_file.exists()
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    assert cached["hooks_state"]["ov_sandbox_guard"] is False


def test_file_lock_concurrent_atomic_writes(tmp_path: Path) -> None:
    import concurrent.futures

    target = tmp_path / "concurrent.json"

    def _worker(idx: int) -> None:
        atomic_write_json(target, {"worker": idx, "ok": True})

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(24)))

    final = json.loads(target.read_text(encoding="utf-8"))
    assert final["ok"] is True
    assert 0 <= final["worker"] < 24

