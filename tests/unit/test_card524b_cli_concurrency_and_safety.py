import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openviking_cli import doctor, setup_wizard
from openviking_cli.utils import async_utils, llm, ollama
from openviking_cli.utils.config.open_viking_config_singleton import OpenVikingConfigSingleton
from openviking_cli.utils.config.vlm_config import VLMConfig


def test_config_singleton_concurrent_wait_and_same_thread_reentrancy(tmp_path):
    """Cross-thread callers wait on RLock; same-thread re-entrant calls raise RuntimeError."""
    OpenVikingConfigSingleton.reset_instance()
    dummy_cfg = SimpleNamespace(tag="singleton-ok")
    entered = threading.Event()
    release = threading.Event()
    reentrant_errors = []

    def fake_load(cls, config_file: str):
        entered.set()
        try:
            OpenVikingConfigSingleton.get_instance()
        except RuntimeError as exc:
            reentrant_errors.append(str(exc))
        assert release.wait(timeout=3.0)
        return dummy_cfg

    results = []
    errors = []

    def worker():
        try:
            results.append(OpenVikingConfigSingleton.get_instance())
        except Exception as exc:
            errors.append(exc)

    fake_path = tmp_path / "ov.conf"
    fake_path.write_text("{}", encoding="utf-8")

    try:
        with (
            patch(
                "openviking_cli.utils.config.open_viking_config_singleton.resolve_config_path",
                return_value=fake_path,
            ),
            patch.object(OpenVikingConfigSingleton, "_load_from_file", classmethod(fake_load)),
            patch("openviking_cli.utils.logger.reconfigure_logging"),
        ):
            t1 = threading.Thread(target=worker)
            t1.start()
            assert entered.wait(timeout=3.0)

            t2 = threading.Thread(target=worker)
            t2.start()
            time.sleep(0.05)
            release.set()

            t1.join(timeout=3.0)
            t2.join(timeout=3.0)
    finally:
        OpenVikingConfigSingleton.reset_instance()

    assert not errors
    assert len(reentrant_errors) == 1
    assert "still initializing" in reentrant_errors[0]
    assert len(results) == 2
    assert results[0] is dummy_cfg and results[1] is dummy_cfg


def test_vlm_config_get_vlm_instance_thread_safe():
    """Concurrent get_vlm_instance() creates only one underlying client."""
    vlm_cfg = VLMConfig.model_construct(
        provider="openai",
        model="gpt-4o-mini",
        api_key="test-key",
        credentials=[],
        backup=None,
        providers={},
    )
    created = []
    barrier = threading.Barrier(4)

    def fake_create(_cfg):
        time.sleep(0.05)
        inst = MagicMock()
        created.append(inst)
        return inst

    results = []

    def worker():
        barrier.wait(timeout=3.0)
        results.append(vlm_cfg.get_vlm_instance())

    with patch("openviking.models.vlm.VLMFactory.create", side_effect=fake_create):
        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=3.0)

    assert len(created) == 1
    assert len(results) == 4
    assert all(r is created[0] for r in results)

    vlm_cfg.close()
    created[0].close.assert_called_once()


def test_async_utils_shutdown_respects_thread_liveness():
    """_shutdown_loop must not close a loop whose thread is still alive after join."""
    fake_loop = MagicMock()
    fake_loop.is_closed.return_value = False
    stuck_thread = MagicMock()
    stuck_thread.is_alive.return_value = True

    orig_loop = async_utils._loop
    orig_thread = async_utils._loop_thread
    try:
        async_utils._loop = fake_loop
        async_utils._loop_thread = stuck_thread
        async_utils._shutdown_loop()

        fake_loop.call_soon_threadsafe.assert_called_once_with(fake_loop.stop)
        stuck_thread.join.assert_called_once_with(timeout=5)
        fake_loop.close.assert_not_called()

        # When thread exits cleanly, loop.close() IS called.
        clean_loop = MagicMock()
        clean_loop.is_closed.return_value = False
        clean_thread = MagicMock()
        clean_thread.is_alive.side_effect = [True, False]

        async_utils._loop = clean_loop
        async_utils._loop_thread = clean_thread
        async_utils._shutdown_loop()

        clean_thread.join.assert_called_once_with(timeout=5)
        clean_loop.close.assert_called_once()
    finally:
        async_utils._loop = orig_loop
        async_utils._loop_thread = orig_thread


def test_doctor_null_sections_and_embedder_close(tmp_path):
    """doctor checks handle null JSON sections without crashing and close embedders."""
    cfg_file = tmp_path / "ov.conf"
    cfg_file.write_text(
        json.dumps(
            {
                "embedding": None,
                "vlm": None,
                "query_planner": None,
                "storage": None,
            }
        ),
        encoding="utf-8",
    )

    with patch.object(doctor, "_find_config", return_value=cfg_file):
        vlm_ok, _, _ = doctor.check_vlm()
        ollama_ok, ollama_detail, _ = doctor.check_ollama()
        disk_ok, _, _ = doctor.check_disk()

    assert vlm_ok is False
    assert ollama_ok is True
    assert ollama_detail == "not configured"
    assert isinstance(disk_ok, bool)

    fake_embedder = MagicMock()
    fake_embedder.get_dimension.return_value = 4

    async def failing_probe(*_args, **_kwargs):
        raise RuntimeError("boom")

    with (
        patch(
            "openviking_cli.utils.config.embedding_config.EmbeddingConfig.get_embedder",
            return_value=fake_embedder,
        ),
        patch("openviking.models.embedder.base.embed_compat", side_effect=failing_probe),
    ):
        ok, detail, _ = doctor._probe_embedding_provider(
            {},
            {"provider": "openai", "model": "text-embedding-3-small", "api_key": "k", "dimension": 4},
        )

    assert ok is False
    assert "probe failed" in detail
    fake_embedder.close.assert_called_once()


def test_llm_fix_json_quotes_linear_time_and_correctness():
    """_fix_json_quotes fixes interior quotes and stays O(n) on adversarial input."""
    raw = '{"title":"Use "codex" tool","count":1}'
    parsed = llm.parse_json_from_response(raw)
    assert parsed == {"title": 'Use "codex" tool', "count": 1}

    adversarial = '{"k":"' + ('"' * 20000) + "x"
    t0 = time.perf_counter()
    fixed = llm._fix_json_quotes(adversarial)
    elapsed = time.perf_counter() - t0
    assert isinstance(fixed, str)
    assert elapsed < 0.5


def test_ollama_and_setup_wizard_subprocess_timeout():
    """ollama and setup_wizard pass timeout to subprocess.run and return False on TimeoutExpired."""
    seen_timeouts = []

    def timeout_run(*args, **kwargs):
        seen_timeouts.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs.get("timeout", 1))

    with patch("subprocess.run", side_effect=timeout_run):
        assert ollama.ollama_pull_model("nomic-embed-text", timeout=15) is False
        assert setup_wizard._install_llamacpp(timeout=20) is False

    with (
        patch("platform.system", return_value="Linux"),
        patch("subprocess.run", side_effect=timeout_run),
    ):
        assert ollama.install_ollama(timeout=25) is False

    assert seen_timeouts == [15, 20, 20, 25]
