#!/usr/bin/env python3
"""Isolated live-HTTP smoke roundtrip for OpenViking FastAPI server (zero prod DB touch)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_get_json(url: str, timeout: float = 5.0) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main() -> int:
    repo = Path(__file__).resolve().parent.parent
    expected_version = json.loads((repo / "package.json").read_text(encoding="utf-8"))["version"]
    port = _pick_free_port()
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="ov_smoke_roundtrip_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        data_dir = tmp_path / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        cfg_file = tmp_path / "ov.conf"
        host_cfg_path = Path.home() / ".openviking" / "ov.conf"
        cfg_data = json.loads(host_cfg_path.read_text(encoding="utf-8")) if host_cfg_path.exists() else {}
        storage_cfg = cfg_data.setdefault("storage", {})
        storage_cfg["workspace"] = str(data_dir)
        agfs_cfg = storage_cfg.setdefault("agfs", {})
        agfs_cfg["path"] = str(data_dir)
        agfs_cfg["backend"] = "local"
        agfs_cfg.pop("queue_db_path", None)
        if isinstance(agfs_cfg.get("queuefs"), dict):
            agfs_cfg["queuefs"]["db_path"] = str(data_dir / "_system" / "queue" / "queue.db")
        server_cfg = cfg_data.setdefault("server", {})
        server_cfg["auth_mode"] = "dev"
        server_cfg["host"] = "127.0.0.1"
        server_cfg["port"] = port
        cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
        env = os.environ.copy()
        env["OPENVIKING_DATA_DIR"] = str(data_dir)
        env["OPENVIKING_CONFIG_FILE"] = str(cfg_file)
        env["OPENVIKING_AUTH_MODE"] = "dev"
        server_code = (
            "import uvicorn; from openviking.server.app import create_app; "
            f"uvicorn.run(create_app(), host='127.0.0.1', port={port}, log_level='warning')"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", server_code],
            cwd=str(repo),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            deadline = time.monotonic() + 25.0
            health_body: dict = {}
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    err = (proc.stdout.read() if proc.stdout else "")[-600:]
                    print(f"FAIL: server exited prematurely ({proc.returncode}): {err}", file=sys.stderr)
                    return 1
                try:
                    code, health_body = _http_get_json(f"{base}/health", timeout=2.0)
                    if code == 200:
                        break
                except Exception:
                    time.sleep(0.3)
            else:
                print("FAIL: /health did not respond 200 within 20s", file=sys.stderr)
                return 1

            if health_body.get("version") != expected_version:
                print(f"FAIL: version mismatch {health_body.get('version')} != {expected_version}", file=sys.stderr)
                return 1

            code_oa, oa = _http_get_json(f"{base}/openapi.json", timeout=5.0)
            if code_oa != 200 or not oa.get("paths"):
                print(f"FAIL: /openapi.json invalid status={code_oa}", file=sys.stderr)
                return 1

            print(f"SMOKE_OK port={port} version={expected_version} openapi_paths={len(oa['paths'])}")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
