# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Automated non-destructive cold-archive sweep for EntropyWatchdog (#790)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from openviking.service.memory_cold_archive_service import MemoryColdArchiveService
from openviking.service.memory_lifecycle_fsm import MemoryStatus
from openviking.storage.sqlite_base import resolve_openviking_data_dir
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_SWEEP_INTERVAL_SECONDS = 6.0 * 3600.0
_PROTECTED_URI_MARKERS = ("/canonical/", "/crystals/", "/master_memory/recipes/")


def _uri_exists_on_disk(uri: str, data_dir: Path) -> bool:
    rel = uri.strip()
    if rel.startswith("viking://"):
        rel = rel[len("viking://") :]
    rel = rel.lstrip("/")
    if not rel:
        return False
    candidates = (
        data_dir / "viking" / "default" / rel,
        data_dir / "local" / "default" / rel,
        data_dir / "default" / rel,
    )
    return any(p.exists() for p in candidates)


def _is_protected_uri(uri: str) -> bool:
    low = uri.lower()
    return any(marker in low for marker in _PROTECTED_URI_MARKERS)


def run_auto_cold_archive_sweep(
    *,
    archive_service: Optional[MemoryColdArchiveService] = None,
    data_dir: Optional[Path] = None,
    decay_threshold: float = 0.35,
    max_batch: int = 50,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Sweep missing-on-disk superseded orphans and decayed fragments into cold archive."""
    service = archive_service or MemoryColdArchiveService.get_instance()
    root_dir = data_dir or resolve_openviking_data_dir()

    archived_missing: List[str] = []
    archived_decayed: List[str] = []
    protected_skipped = 0

    # 1. Sweep superseded records whose physical file no longer exists on disk.
    superseded_recs, _, _ = service.lifecycle_store.list_records(
        status=MemoryStatus.SUPERSEDED.value,
        limit=1000,
    )
    for rec in superseded_recs:
        if len(archived_missing) >= max_batch:
            break
        if _uri_exists_on_disk(rec.uri, root_dir):
            if (getattr(rec, "superseded_by", None) or "").strip():
                protected_skipped += 1
            continue
        if not dry_run:
            service.archive_to_cold(
                uri=rec.uri,
                reason="Auto-archived: superseded file missing on disk",
                decay_score=0.0,
                metadata={
                    "source": "auto_sweep",
                    "kind": "missing_on_disk",
                    "superseded_by": rec.superseded_by,
                },
            )
            service.lifecycle_store.delete_record(rec.uri)
        archived_missing.append(rec.uri)

    # 2. Sweep active fragments that crossed the Ebbinghaus temporal decay threshold.
    audit = service.audit_storage_lifecycle(decay_threshold=decay_threshold, limit=200)
    for item in audit.get("candidates", []):
        if len(archived_decayed) >= max_batch:
            break
        uri = str(item.get("uri") or "").strip()
        if not uri or _is_protected_uri(uri):
            protected_skipped += 1
            continue
        if not dry_run:
            service.archive_to_cold(
                uri=uri,
                reason="Auto-archived: Ebbinghaus temporal decay threshold reached",
                decay_score=float(item.get("adjusted_score", 0.25)),
                metadata={
                    "source": "auto_sweep",
                    "kind": "temporal_decay",
                    "delta_days": item.get("delta_days"),
                },
            )
        archived_decayed.append(uri)

    summary = {
        "dry_run": dry_run,
        "archived_missing_count": len(archived_missing),
        "archived_decayed_count": len(archived_decayed),
        "protected_skipped": protected_skipped,
        "archived_missing": archived_missing,
        "archived_decayed": archived_decayed,
    }
    if archived_missing or archived_decayed:
        logger.info(
            "[MemoryAutoArchive] Sweep completed (missing=%d, decayed=%d, protected=%d, dry_run=%s)",
            len(archived_missing),
            len(archived_decayed),
            protected_skipped,
            dry_run,
        )
    return summary


def maybe_run_auto_cold_archive(
    watchdog: Any,
    *,
    interval_seconds: float = _DEFAULT_SWEEP_INTERVAL_SECONDS,
    now_ts: Optional[float] = None,
    archive_service: Optional[MemoryColdArchiveService] = None,
    data_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Run automated cold-archive sweep when the watchdog cooldown interval has elapsed."""
    now = time.time() if now_ts is None else now_ts
    last_ts = float(getattr(watchdog, "_last_cold_archive_time", 0.0))
    if last_ts > 0.0 and (now - last_ts) < interval_seconds:
        return None
    result = run_auto_cold_archive_sweep(
        archive_service=archive_service,
        data_dir=data_dir,
    )
    setattr(watchdog, "_last_cold_archive_time", now)
    return result
