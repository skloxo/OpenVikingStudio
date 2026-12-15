"""Unit tests for automated memory cold-archive sweep in EntropyWatchdog (#790)."""

from __future__ import annotations

import time
from types import SimpleNamespace

from openviking.service.memory_auto_archive import (
    maybe_run_auto_cold_archive,
    run_auto_cold_archive_sweep,
)
from openviking.service.memory_cold_archive_service import MemoryColdArchiveService
from openviking.service.memory_lifecycle_fsm import MemoryLifecycleRecord, MemoryStatus


def test_auto_archive_sweeps_missing_superseded_and_preserves_on_disk_lineage(tmp_path):
    db_path = str(tmp_path / "memory_lifecycle.db")
    service = MemoryColdArchiveService(db_path=db_path)

    # Create one physical file on disk (crystallized lineage -> must be preserved)
    on_disk_file = tmp_path / "viking" / "default" / "resources" / "evolution_lessons" / "kept.md"
    on_disk_file.parent.mkdir(parents=True, exist_ok=True)
    on_disk_file.write_text("# Kept lesson", encoding="utf-8")

    kept_uri = "viking://resources/evolution_lessons/kept.md"
    missing_uri = "viking://resources/evolution_lessons/deleted_orphan.md"

    service.lifecycle_store.save_record(
        MemoryLifecycleRecord(
            uri=kept_uri,
            status=MemoryStatus.SUPERSEDED,
            superseded_by="viking://resources/crystals/axiom_01.md",
        )
    )
    service.lifecycle_store.save_record(
        MemoryLifecycleRecord(
            uri=missing_uri,
            status=MemoryStatus.SUPERSEDED,
            superseded_by=None,
        )
    )

    summary = run_auto_cold_archive_sweep(archive_service=service, data_dir=tmp_path)

    assert summary["archived_missing_count"] == 1
    assert summary["archived_missing"] == [missing_uri]
    assert summary["protected_skipped"] >= 1

    # Missing orphan is removed from active lifecycle table and preserved in cold archive
    assert service.lifecycle_store.get_record(missing_uri) is None
    cold_records, total_cold = service.list_cold_records(limit=20)
    assert total_cold == 1
    assert cold_records[0].uri == missing_uri

    # On-disk crystallized lineage remains intact
    kept_after = service.lifecycle_store.get_record(kept_uri)
    assert kept_after is not None
    assert kept_after.superseded_by == "viking://resources/crystals/axiom_01.md"


def test_auto_archive_sweeps_decayed_fragments_but_protects_canonical(tmp_path):
    db_path = str(tmp_path / "memory_lifecycle.db")
    service = MemoryColdArchiveService(db_path=db_path)

    very_old_ts = time.time() - (400 * 86400)
    frag_uri = "viking://resources/experience/old_fragment.md"
    canonical_uri = "viking://resources/canonical/core_rule.md"

    for uri in (frag_uri, canonical_uri):
        service.lifecycle_store.save_record(
            MemoryLifecycleRecord(
                uri=uri,
                status=MemoryStatus.ACTIVE,
                updated_at=very_old_ts,
            )
        )

    summary = run_auto_cold_archive_sweep(
        archive_service=service,
        data_dir=tmp_path,
        decay_threshold=0.80,
    )

    assert frag_uri in summary["archived_decayed"]
    assert canonical_uri not in summary["archived_decayed"]

    cold_uris = {r.uri for r in service.list_cold_records(limit=20)[0]}
    assert frag_uri in cold_uris
    assert canonical_uri not in cold_uris


def test_maybe_run_auto_cold_archive_respects_cooldown(tmp_path):
    db_path = str(tmp_path / "memory_lifecycle.db")
    service = MemoryColdArchiveService(db_path=db_path)
    watchdog = SimpleNamespace()

    first = maybe_run_auto_cold_archive(
        watchdog,
        interval_seconds=3600.0,
        now_ts=10000.0,
        archive_service=service,
        data_dir=tmp_path,
    )
    assert first is not None
    assert watchdog._last_cold_archive_time == 10000.0

    # Within cooldown window -> skipped
    second = maybe_run_auto_cold_archive(
        watchdog,
        interval_seconds=3600.0,
        now_ts=11000.0,
        archive_service=service,
        data_dir=tmp_path,
    )
    assert second is None

    # After cooldown window -> runs again
    third = maybe_run_auto_cold_archive(
        watchdog,
        interval_seconds=3600.0,
        now_ts=14000.0,
        archive_service=service,
        data_dir=tmp_path,
    )
    assert third is not None
    assert watchdog._last_cold_archive_time == 14000.0
