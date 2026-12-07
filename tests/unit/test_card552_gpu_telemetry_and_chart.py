import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from openviking.server.routers import system_probes

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_probe_gpu_telemetry_prefers_model_health_without_nvidia_smi():
    system_probes._GPU_PROBE_CACHE = system_probes.TTLCache(default_ttl=20.0)

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "status": "ok",
        "device": "NVIDIA GeForce RTX 2080 Ti",
        "nvidia_smi_approx_gb": 15.4,
        "total_gpu_gb": 22.0,
    }
    fake_client = AsyncMock()
    fake_client.get = AsyncMock(return_value=fake_resp)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)

    with (
        patch("openviking.server.routers.system_probes.httpx.AsyncClient", return_value=fake_client),
        patch("openviking.server.routers.system_probes.asyncio.create_subprocess_exec") as mock_smi,
    ):
        res1 = asyncio.run(system_probes.probe_gpu_telemetry())
        res2 = asyncio.run(system_probes.probe_gpu_telemetry())

    assert res1["available"] is True
    assert res1["source"] == "model_health"
    assert res1["used_gb"] == 15.4
    assert res1["total_gb"] == 22.0
    assert res1["vram_percent"] == 70.0
    assert res2 is res1
    mock_smi.assert_not_called()
    assert fake_client.get.await_count == 1  # 20s TTL cache hit on 2nd call


def test_system_resource_chart_has_no_fake_backfill_and_includes_gpu_vram():
    chart_src = (
        REPO_ROOT / "src/routes/monitoring/-components/system-resource-chart.tsx"
    ).read_text(encoding="utf-8")
    assert "Array.from({ length: 8 })" not in chart_src
    assert 'dataKey="gpuVram"' in chart_src
    assert "gpuVramUsage" in chart_src

    section_src = (
        REPO_ROOT / "src/routes/monitoring/-components/monitoring-analytics-section.tsx"
    ).read_text(encoding="utf-8")
    assert "gpuVramUsage={deepMetrics.gpuVramUsage}" in section_src
