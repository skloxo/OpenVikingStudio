# -*- coding: utf-8 -*-
"""Regression tests for Card #489: Ops sentinel/audit hooks & zero personal path / version drift."""

from __future__ import annotations

import importlib.util
import io
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ops_audit_hook_parses_toolcall_args_and_persists_sqlite(tmp_path, monkeypatch) -> None:
    audit_mod = _load_module(
        "ov_ops_audit",
        REPO_ROOT / "integrations/antigravity/openviking-ops/hooks/ov_ops_audit.py",
    )
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))
    payload = {"toolCall": {"name": "openviking_server_control", "args": {"action": "stop"}}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))

    try:
        audit_mod.main()
    except SystemExit as exc:
        assert exc.code == 0

    db_file = tmp_path / "ops_audit.db"
    assert db_file.exists()
    conn = sqlite3.connect(str(db_file))
    rows = conn.execute("SELECT tool_name, action FROM ops_privilege_audit").fetchall()
    conn.close()
    assert rows == [("openviking_server_control", "stop")]


def test_ops_sentinel_probes_status_and_dlq(tmp_path, monkeypatch, capsys) -> None:
    sentinel_mod = _load_module(
        "ov_ops_sentinel",
        REPO_ROOT / "integrations/antigravity/openviking-ops/hooks/ov_ops_sentinel.py",
    )
    monkeypatch.setenv("OPENVIKING_ENDPOINT", "http://127.0.0.1:19999")
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))

    def fake_probe(url: str, api_key: str, timeout: float = 2.0):
        if url.endswith("/api/v1/system/status"):
            return {"status": "ok"}
        if url.endswith("/api/v1/system/dead-letters"):
            return {"pending_count": 3}
        return None

    with patch.object(sentinel_mod, "_probe_json", side_effect=fake_probe):
        try:
            sentinel_mod.main()
        except SystemExit as exc:
            assert exc.code == 0

    err = capsys.readouterr().err
    assert "dead_letters=3" in err


def test_plugin_configs_free_of_personal_paths_and_version_aligned() -> None:
    for root in (
        REPO_ROOT / "packages/plugins",
        REPO_ROOT / "integrations/antigravity",
    ):
        for cfg_name in ("mcp_config.json", "hooks.json"):
            for cfg_path in root.rglob(cfg_name):
                txt = cfg_path.read_text(encoding="utf-8")
                assert "C:/Users/Skl" not in txt, f"Personal path leaked in {cfg_path}"
                assert "C:/Python" not in txt, f"Hardcoded Python path leaked in {cfg_path}"
                assert "AppData/Local/Programs/Python" not in txt, f"Hardcoded Python path leaked in {cfg_path}"
                assert "python.exe" not in txt, f"Windows-only python.exe leaked in {cfg_path}"

    dsh_pkg = json.loads((REPO_ROOT / "integrations/deepseek-harness/dsh-plugin-openviking/package.json").read_text(encoding="utf-8"))
    dsh_cfg = (REPO_ROOT / "integrations/deepseek-harness/dsh-plugin-openviking/config.mjs").read_text(encoding="utf-8")
    assert 'PLUGIN_VERSION = "0.2.1"' not in dsh_cfg
    assert "package.json" in dsh_cfg
    assert dsh_pkg["version"]
