# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unified quarantine backup directory & pre-apply snapshot manager (SSOT)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Optional

from openviking.storage.sqlite_base import get_openviking_data_dir


class QuarantineBackupManager:
    """Manages quarantine backup directories and timestamped pre-apply snapshots."""

    def __init__(
        self,
        namespace: str,
        backup_root: Optional[Path | str] = None,
    ) -> None:
        self.namespace = namespace
        self.backup_root: Path = (
            Path(backup_root)
            if backup_root is not None
            else get_openviking_data_dir(Path("quarantine") / namespace)
        )
        self.backup_root.mkdir(parents=True, exist_ok=True)

    def snapshot_file(
        self,
        source_path: Path,
        slug: str,
        *,
        suffix: str = ".bak",
    ) -> Optional[Path]:
        """Copy `source_path` into `backup_root` if it exists, returning the snapshot path."""
        if not source_path.exists() or not source_path.is_file():
            return None
        self.backup_root.mkdir(parents=True, exist_ok=True)
        safe_slug = slug.replace("/", "_").replace("\\", "_")
        ts = time.strftime("%Y%m%d_%H%M%S")
        dest = self.backup_root / f"{ts}_{safe_slug}{suffix}"
        shutil.copy2(source_path, dest)
        return dest
