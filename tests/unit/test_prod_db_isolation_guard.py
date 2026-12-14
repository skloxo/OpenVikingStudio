"""Regression guard: ensure SQLite singletons never write into host ~/.openviking/data during pytest."""

from __future__ import annotations

import os
from pathlib import Path

from openviking.core.dreaming_gate import DreamingDefectMiner
from openviking.service.privacy_quarantine import PrivacyQuarantineEngine
from openviking.storage.queuefs.dlq_manager import DLQManager
from openviking.storage.sqlite_base import resolve_openviking_data_dir


def test_sqlite_singletons_are_sandboxed_to_tmp_data_dir():
    data_dir = Path(os.environ["OPENVIKING_DATA_DIR"]).resolve()
    assert resolve_openviking_data_dir().resolve() == data_dir

    quarantine = PrivacyQuarantineEngine.get_instance()
    dreaming = DreamingDefectMiner.get_instance()
    dlq = DLQManager.get_instance()

    for db_path in (quarantine._db_path, dreaming._db_path, dlq._db_path):
        resolved = Path(db_path).resolve()
        assert str(resolved).startswith(str(data_dir)), (
            f"SQLite store escaped test sandbox: {resolved} (expected under {data_dir})"
        )
