# -*- coding: utf-8 -*-
"""Regression tests for Card #486: AHE/HITL/Defensive/Hermes SQLite persistence & real probes."""

from __future__ import annotations

from types import SimpleNamespace


def test_ahe_cluster_catalog_sqlite_persistence(tmp_path) -> None:
    from openviking.core.ahe_cluster_catalog import ClusterCatalog, MechanismKind

    db_file = str(tmp_path / "ahe_clusters.db")
    prev_instance = ClusterCatalog._instance
    ClusterCatalog._instance = None
    try:
        cat1 = ClusterCatalog.get_instance(db_path=db_file)
        cat1.ingest(MechanismKind.STATE_RACE, "man_001", "state race test")
        cat1.mark_patched(MechanismKind.STATE_RACE, "abc1234")

        ClusterCatalog._instance = None
        cat2 = ClusterCatalog.get_instance(db_path=db_file)
        entries = cat2.get_all()
        assert len(entries) == 1
        assert entries[0].patched is True
        assert entries[0].patch_commit == "abc1234"
    finally:
        ClusterCatalog._instance = prev_instance


def test_hitl_offload_and_defensive_sqlite_persistence(tmp_path) -> None:
    from openviking.core.hitl_offload_telemetry import HITLOffloadTelemetry
    from openviking.core.defensive import DefensiveRegistry

    hitl_db = str(tmp_path / "hitl.db")
    prev_hitl = HITLOffloadTelemetry._instance
    HITLOffloadTelemetry._instance = None
    try:
        h1 = HITLOffloadTelemetry(db_path=hitl_db)
        rec = h1.record_read_offload("/tmp/big.log", total_lines=500, total_bytes=4000, content_hash="deadbeef1234")
        assert rec.estimated_raw_tokens == 1000
        h1.record_dangerous_intercept("rm_rf", "rm -rf /", "unsafe")

        HITLOffloadTelemetry._instance = None
        h2 = HITLOffloadTelemetry(db_path=hitl_db)
        snap = h2.get_metrics_snapshot()
        assert snap["read_offload"]["total_files_offloaded"] == 1
        assert snap["summary"]["pending_hitl_count"] == 1
    finally:
        HITLOffloadTelemetry._instance = prev_hitl

    def_db = str(tmp_path / "defensive.db")
    d1 = DefensiveRegistry(db_path=def_db)
    k = d1.register("test", "guard", lambda: None)
    d1.record_fallback(k, RuntimeError("boom"))

    d2 = DefensiveRegistry(db_path=def_db)
    tel = d2.get_telemetry()
    assert tel["total_fallbacks"] == 1


def test_probes_and_model_usage_error_preservation() -> None:
    from openviking.metrics.datasources.probes import ModelProviderProbeDataSource
    from openviking.metrics.datasources.model_usage import ModelUsageDataSource

    fake_cfg = SimpleNamespace(
        vlm=SimpleNamespace(provider="openai", get_vlm_instance=lambda: object(), is_available=lambda: False),
        embedding=SimpleNamespace(get_embedder=lambda: (_ for _ in ()).throw(RuntimeError("embed_down"))),
        rerank=None,
    )
    probe_ds = ModelProviderProbeDataSource(config_provider=lambda: fake_cfg)
    p_env = probe_ds.read_probe_state()
    assert p_env.ok is True
    assert p_env.value["provider"] == ("openai", False)

    usage_ds = ModelUsageDataSource(config_provider=lambda: fake_cfg)
    u_env = usage_ds.read_model_usage()
    assert u_env.ok is True
    assert u_env.error_type == "partial_probe_failure"
    assert "embed_down" in (u_env.error_message or "")
