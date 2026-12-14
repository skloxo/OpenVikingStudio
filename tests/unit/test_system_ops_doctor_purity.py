"""Unit tests for /api/v1/system/doctor, /api/v1/system/purity-report, and openviking-ops proxy."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from openviking.server.auth import get_request_context
from openviking.server.identity import RequestContext, Role
from openviking.server.routers.system import router as system_router
from openviking_cli.exceptions import PermissionDeniedError
from openviking_cli.session.user_id import UserIdentifier


def _make_ctx(role: Role) -> RequestContext:
    return RequestContext(user=UserIdentifier("default", "tester"), role=role)


def _build_client(role: Role) -> TestClient:
    app = FastAPI()
    app.include_router(system_router)
    app.dependency_overrides[get_request_context] = lambda: _make_ctx(role)
    return TestClient(app)


def test_system_doctor_requires_admin_role():
    client = _build_client(Role.USER)
    with pytest.raises(PermissionDeniedError):
        client.get("/api/v1/system/doctor")


def test_system_doctor_returns_structured_diagnostics():
    comp = SimpleNamespace(name="queue", is_healthy=True, has_errors=False, status="0 pending")
    sys_status = SimpleNamespace(is_healthy=True, errors=[], components={"queue": comp})
    mock_service = SimpleNamespace(
        _initialized=True,
        debug=SimpleNamespace(observer=SimpleNamespace(system=MagicMock(return_value=sys_status))),
    )

    with (
        patch("openviking.server.routers.system.get_service", return_value=mock_service),
        patch(
            "openviking.server.routers.system_probes._probe_agfs_readiness",
            new=AsyncMock(return_value={"status": "ok", "checks": {"filesystem": "ok"}}),
        ),
        patch(
            "openviking.server.routers.system_probes.probe_system_host_resources",
            return_value={"status": "ok", "cpu_percent": 12.5, "memory_percent": 40.0},
        ),
        patch(
            "openviking.server.routers.system_probes.probe_gpu_telemetry",
            new=AsyncMock(return_value={"available": True, "vram_percent": 35.0}),
        ),
    ):
        client = _build_client(Role.ADMIN)
        resp = client.get("/api/v1/system/doctor")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    result = body["result"]
    assert result["overall_healthy"] is True
    assert result["status"] == "healthy"
    assert result["initialized"] is True
    assert result["components"]["queue"]["is_healthy"] is True
    assert result["host"]["cpu_percent"] == 12.5
    assert result["gpu"]["vram_percent"] == 35.0
    assert result["errors"] == []


def test_system_purity_report_alias_returns_200():
    fake_report = SimpleNamespace(
        model_dump=lambda: {"health_score": 92.5, "snr_ratio": 0.94, "total_memories": 100}
    )
    fake_bench = SimpleNamespace(compute_purity_report=MagicMock(return_value=fake_report))

    with patch(
        "openviking.service.memory_purity.MemoryPurityBenchmark.get_instance",
        return_value=fake_bench,
    ):
        client = _build_client(Role.ADMIN)
        resp = client.get("/api/v1/system/purity-report?sample_size=100")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["result"]["health_score"] == 92.5
    assert body["result"]["snr_ratio"] == 0.94


def test_openviking_ops_plugin_routes_aligned():
    plugin_path = (
        Path(__file__).resolve().parents[2]
        / "integrations"
        / "antigravity"
        / "openviking-ops"
        / "server.py"
    )
    spec = importlib.util.spec_from_file_location("ov_ops_server_test", plugin_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    captured: list[tuple[str, str, dict | None]] = []

    def fake_api_request(method: str, endpoint: str, params=None, body=None, timeout=None) -> str:
        captured.append((method, endpoint, params))
        return '{"status": "ok"}'

    with patch.object(mod, "_api_request", side_effect=fake_api_request):
        mod.openviking_memory_purity_report(sample_size=50)
        mod.openviking_server_doctor()

    assert captured == [
        ("GET", "/api/v1/memory/purity/report", {"sample_size": 50}),
        ("GET", "/api/v1/system/doctor", None),
    ]


def test_probe_agfs_readiness_handles_missing_system_sync_status():
    import asyncio
    from openviking.server.routers.system_probes import _probe_agfs_readiness

    class FakeLocalFS:
        async def ls(self, uri, ctx=None):
            return []

        async def system_sync_status(self, uri, ctx=None):
            raise AttributeError("'RAGFSBindingClient' object has no attribute 'system_sync_status'")

    with patch("openviking.server.routers.system_probes.get_viking_fs", return_value=FakeLocalFS()):
        res = asyncio.run(_probe_agfs_readiness())

    assert res == {"status": "ok", "checks": {"filesystem": "ok", "multiwrite_sync": "not_supported"}}


def test_system_control_and_init_rbac_and_actions():
    user_client = _build_client(Role.USER)
    with pytest.raises(PermissionDeniedError):
        user_client.post("/api/v1/system/control", json={"action": "status"})
    with pytest.raises(PermissionDeniedError):
        user_client.post("/api/v1/system/init", json={"force": False})

    mock_service = SimpleNamespace(
        _initialized=True,
        initialize=AsyncMock(),
        resources=SimpleNamespace(wait_processed=AsyncMock(return_value={"processed": 0})),
    )
    admin_client = _build_client(Role.ADMIN)
    with patch("openviking.server.routers.system.get_service", return_value=mock_service):
        r_status = admin_client.post("/api/v1/system/control", json={"action": "status"})
        r_reload = admin_client.post("/api/v1/system/control", json={"action": "reload"})
        r_drain = admin_client.post("/api/v1/system/control", json={"action": "drain"})
        r_restart = admin_client.post("/api/v1/system/control", json={"action": "restart"})
        r_init = admin_client.post("/api/v1/system/init", json={"force": True})

    assert r_status.status_code == 200 and r_status.json()["result"]["initialized"] is True
    assert r_reload.status_code == 200 and r_reload.json()["result"]["reloaded"] is True
    assert r_drain.status_code == 200 and r_drain.json()["result"]["action"] == "drain"
    assert r_restart.status_code == 200 and r_restart.json()["result"]["accepted"] is False
    assert r_init.status_code == 200 and r_init.json()["result"]["already_initialized"] is True
    assert r_init.json()["result"]["force_ignored"] is True


def test_openviking_ops_all_aligned_routes():
    plugin_path = (
        Path(__file__).resolve().parents[2]
        / "integrations"
        / "antigravity"
        / "openviking-ops"
        / "server.py"
    )
    spec = importlib.util.spec_from_file_location("ov_ops_server_all_test", plugin_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    captured: list[tuple[str, str, dict | None]] = []

    def fake_api_request(method: str, endpoint: str, params=None, body=None, timeout=None) -> str:
        captured.append((method, endpoint, body))
        return '{"status": "ok"}'

    with patch.object(mod, "_api_request", side_effect=fake_api_request):
        mod.openviking_reindex(target_uri="viking://resources/a", wait=True)
        mod.openviking_commit(reason="ops snapshot")
        mod.openviking_mv(source="viking://resources/a", target="viking://resources/b")
        mod.openviking_rename(target_uri="viking://resources/dir/old.md", new_name="new.md")
        mod.openviking_retry_dead_letter(max_count=5)
        mod.openviking_server_control(action="status")
        mod.openviking_server_init(force=False)

    assert captured == [
        ("POST", "/api/v1/content/reindex", {"uri": "viking://resources/a", "wait": True}),
        ("POST", "/api/v1/snapshot/commit", {"message": "ops snapshot"}),
        ("POST", "/api/v1/fs/mv", {"from_uri": "viking://resources/a", "to_uri": "viking://resources/b"}),
        ("POST", "/api/v1/fs/mv", {"from_uri": "viking://resources/dir/old.md", "to_uri": "viking://resources/dir/new.md"}),
        ("POST", "/api/v1/queue/retry_failed", {"max_items": 5}),
        ("POST", "/api/v1/system/control", {"action": "status"}),
        ("POST", "/api/v1/system/init", {"force": False}),
    ]
