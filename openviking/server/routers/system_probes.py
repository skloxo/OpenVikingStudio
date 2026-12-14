# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""System hardware, filesystem, and embedding probes with memory snapshot caching."""

import asyncio
import os
import time
from typing import Any, Optional

import httpx

from openviking.core.defensive import defensive
from openviking.pyagfs.exceptions import AGFSInvalidOperationError, AGFSNotSupportedError
from openviking.storage.viking_fs import get_viking_fs
from openviking.utils.ttl_cache import TTLCache
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

_SYSTEM_TELEMETRY_CACHE_TTL = 5.0  # 5秒内存快照缓存，阻断高频重复的 /proc 读取
_GPU_TELEMETRY_CACHE_TTL = 20.0  # 20秒 GPU 显存低开销快照缓存（15-30s），杜绝高频进程分叉
_PROBE_CACHE: TTLCache[dict[str, Any]] = TTLCache(default_ttl=_SYSTEM_TELEMETRY_CACHE_TTL)
_GPU_PROBE_CACHE: TTLCache[dict[str, Any]] = TTLCache(default_ttl=_GPU_TELEMETRY_CACHE_TTL)
_LAST_CPU_TIMES: Optional[tuple[float, float]] = None


def _is_ready_check_ok(value) -> bool:
    """Return whether one readiness check value represents a healthy state."""
    if isinstance(value, dict):
        status = value.get("status")
        if status not in ("ok", "not_configured", "not_supported"):
            return False
        nested = value.get("checks")
        if nested is None:
            return True
        return all(_is_ready_check_ok(item) for item in nested.values())
    return value in ("ok", "not_configured", "not_supported")


async def _probe_agfs_readiness() -> dict[str, object]:
    """Return structured AGFS readiness, including multi-write sync health when available."""
    viking_fs = get_viking_fs()
    checks: dict[str, object] = {}

    await viking_fs.ls("viking://", ctx=None)
    checks["filesystem"] = "ok"

    try:
        await viking_fs.system_sync_status("viking://", ctx=None)
        checks["multiwrite_sync"] = "ok"
    except (AGFSInvalidOperationError, AGFSNotSupportedError, AttributeError):
        checks["multiwrite_sync"] = "not_supported"

    return {"status": "ok", "checks": checks}


async def _embedding_probe(embedder) -> str:
    """Quick embedding probe: embed a single token and check for errors."""
    from openviking.models.embedder.base import embed_compat

    try:
        await embed_compat(embedder, "ok", is_query=True)
        return "ok"
    except Exception as e:
        provider = getattr(embedder, "provider", "unknown")
        model = getattr(embedder, "model_name", "unknown")
        return f"error: provider={provider} model={model}: {e}"


async def _probe_gpu_via_model_health() -> Optional[dict[str, Any]]:
    """Zero-fork GPU VRAM probe via local unified_models_server /health JSON."""
    health_url = os.environ.get(
        "OPENVIKING_MODEL_HEALTH_URL", "http://127.0.0.1:11432/health"
    ).strip()
    if not health_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(health_url)
        if resp.status_code != 200:
            return None
        data = resp.json()
        total_gb = data.get("total_gpu_gb")
        used_gb = (
            data.get("nvidia_smi_approx_gb")
            if data.get("nvidia_smi_approx_gb") is not None
            else data.get("reserved_by_pytorch_gb")
            if data.get("reserved_by_pytorch_gb") is not None
            else data.get("allocated_gpu_gb")
        )
        if not isinstance(total_gb, (int, float)) or total_gb <= 0 or not isinstance(used_gb, (int, float)):
            return None
        vram_pct = round(min(100.0, max(0.0, (float(used_gb) / float(total_gb)) * 100.0)), 1)
        return {
            "available": True,
            "used_gb": round(float(used_gb), 2),
            "total_gb": round(float(total_gb), 2),
            "gpu_percent": vram_pct,
            "vram_percent": vram_pct,
            "device": data.get("device"),
            "source": "model_health",
            "error": None,
        }
    except Exception as e:
        logger.debug(f"Model health GPU probe unavailable: {e}")
        return None


async def probe_gpu_telemetry() -> dict[str, Any]:
    """Return GPU VRAM usage with 20s TTL cache; prefer local model /health over nvidia-smi."""
    cached = _GPU_PROBE_CACHE.get("gpu")
    if cached is not None:
        return cached

    via_http = await _probe_gpu_via_model_health()
    if via_http is not None:
        return _GPU_PROBE_CACHE.set("gpu", via_http)

    err_reason: Optional[str] = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "nvidia-smi",
            "--query-gpu=memory.used,memory.total,utilization.gpu",
            "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
        if proc.returncode == 0 and stdout:
            line = stdout.decode().strip().split("\n")[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                used_mb = float(parts[0])
                total_mb = float(parts[1])
                gpu_util = float(parts[2])
                used_gb = round(used_mb / 1024.0, 2)
                total_gb = round(total_mb / 1024.0, 2)
                vram_pct = round((used_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
                res = {
                    "available": True,
                    "used_gb": used_gb,
                    "total_gb": total_gb,
                    "gpu_percent": round(gpu_util, 1),
                    "vram_percent": vram_pct,
                    "source": "nvidia_smi",
                    "error": None,
                }
                return _GPU_PROBE_CACHE.set("gpu", res)
        else:
            err_reason = f"nvidia-smi exit code {proc.returncode}"
    except Exception as e:
        err_reason = str(e)
        logger.debug(f"GPU telemetry probe unavailable: {e}")

    unavailable = {
        "available": False,
        "used_gb": None,
        "total_gb": None,
        "gpu_percent": None,
        "vram_percent": None,
        "source": None,
        "error": err_reason or "gpu telemetry unavailable",
    }
    return _GPU_PROBE_CACHE.set("gpu", unavailable)


@defensive(
    domain="system",
    name="read_host_mem",
    fallback={"available": False, "total_gb": None, "used_gb": None, "memory_percent": None},
    log_level="debug",
)
def _read_host_mem() -> dict[str, Any]:
    try:
        with open("/proc/meminfo") as f:
            lines = f.readlines()
        mem = {}
        for line in lines:
            parts = line.split(":")
            if len(parts) == 2:
                mem[parts[0].strip()] = int(parts[1].strip().split()[0])
        total_kb = mem.get("MemTotal", 0)
        avail_kb = mem.get("MemAvailable", 0)
        used_kb = max(0, total_kb - avail_kb)
        mem_percent = round((used_kb / total_kb) * 100, 1) if total_kb > 0 else 0.0
        return {
            "available": True,
            "total_gb": round(total_kb / (1024 * 1024), 2),
            "used_gb": round(used_kb / (1024 * 1024), 2),
            "memory_percent": mem_percent,
        }
    except Exception as e:
        logger.debug(f"Host meminfo probe unavailable: {e}")
        return {"available": False, "total_gb": None, "used_gb": None, "memory_percent": None}


@defensive(
    domain="system",
    name="read_host_cpu",
    fallback=0.0,
    log_level="debug",
)
def _read_host_cpu() -> float:
    global _LAST_CPU_TIMES
    try:
        with open("/proc/stat") as f:
            cpu_line = f.readline()
        fields = [float(x) for x in cpu_line.split()[1:8]]
        if len(fields) >= 4:
            idle = fields[3]
            total = sum(fields)
            if _LAST_CPU_TIMES:
                prev_idle, prev_total = _LAST_CPU_TIMES
                diff_idle = idle - prev_idle
                diff_total = total - prev_total
                _LAST_CPU_TIMES = (idle, total)
                if diff_total > 0:
                    cpu_percent = round((1.0 - (diff_idle / diff_total)) * 100, 1)
                    return max(0.0, min(100.0, cpu_percent))
            _LAST_CPU_TIMES = (idle, total)
            return round((1.0 - (idle / total)) * 100, 1) if total > 0 else 0.0
    except Exception as e:
        logger.debug(f"Host cpu stat probe unavailable: {e}")
    return 0.0


def probe_system_host_resources() -> dict[str, Any]:
    """Return real host CPU, memory, and cached GPU VRAM metrics with snapshot caching."""
    def _compute() -> dict[str, Any]:
        mem_info = _read_host_mem()
        cpu_percent = _read_host_cpu()
        mem_ok = mem_info.get("available", True)
        gpu_snap = _GPU_PROBE_CACHE.get("gpu")
        return {
            "status": "ok" if mem_ok else "degraded",
            "cpu_percent": cpu_percent,
            "memory_available": mem_ok,
            "memory_percent": mem_info.get("memory_percent"),
            "memory_used_gb": mem_info.get("used_gb"),
            "memory_total_gb": mem_info.get("total_gb"),
            "gpu_vram_percent": gpu_snap.get("vram_percent") if gpu_snap and gpu_snap.get("available") else None,
            "gpu_used_gb": gpu_snap.get("used_gb") if gpu_snap and gpu_snap.get("available") else None,
            "gpu_total_gb": gpu_snap.get("total_gb") if gpu_snap and gpu_snap.get("available") else None,
        }

    return _PROBE_CACHE.get_or_compute("host_resources", _compute)


async def run_system_doctor(service: Any, ctx: Any) -> dict[str, Any]:
    """Run read-only holistic diagnostics across AGFS, observers, host resources, and GPU."""
    try:
        from openviking._version import version as __version__
    except Exception:
        __version__ = "unknown"

    initialized = bool(getattr(service, "_initialized", False))
    errors: list[str] = []

    try:
        agfs = await _probe_agfs_readiness()
    except Exception as e:
        agfs = {"status": "error", "checks": {"filesystem": f"error: {e}"}}
        errors.append(f"agfs: {e}")

    components: dict[str, Any] = {}
    observer_healthy = True
    try:
        sys_status = service.debug.observer.system(ctx=ctx)
        observer_healthy = bool(getattr(sys_status, "is_healthy", True))
        obs_errors = getattr(sys_status, "errors", None) or []
        errors.extend(str(err) for err in obs_errors)
        raw_components = getattr(sys_status, "components", None) or {}
        for name, comp in raw_components.items():
            components[name] = {
                "name": getattr(comp, "name", name),
                "is_healthy": bool(getattr(comp, "is_healthy", False)),
                "has_errors": bool(getattr(comp, "has_errors", False)),
                "status": str(getattr(comp, "status", "")),
            }
    except Exception as e:
        observer_healthy = False
        errors.append(f"observer: {e}")

    host = probe_system_host_resources()
    gpu = await probe_gpu_telemetry()

    overall_healthy = initialized and _is_ready_check_ok(agfs) and observer_healthy
    return {
        "overall_healthy": overall_healthy,
        "status": "healthy" if overall_healthy else "degraded",
        "version": __version__,
        "initialized": initialized,
        "agfs": agfs,
        "components": components,
        "host": host,
        "gpu": gpu,
        "errors": errors,
        "checked_at": round(time.time(), 3),
    }
