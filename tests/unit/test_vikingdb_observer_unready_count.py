"""Regression tests for VikingDBObserver unready directory counter (#738)."""

from __future__ import annotations

from pathlib import Path

from openviking.storage.observers.vikingdb_observer import VikingDBObserver


def test_vikingdb_observer_default_unready_count_is_zero():
    assert VikingDBObserver._UNREADY_COUNT == 0


def test_vikingdb_observer_scans_resolved_data_dir(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OPENVIKING_DATA_DIR", str(tmp_path))

    dir_a = tmp_path / "viking" / "default" / "resources" / "a"
    dir_b = tmp_path / "viking" / "default" / "resources" / "b"
    dir_ok = tmp_path / "viking" / "default" / "resources" / "ok"
    for d in (dir_a, dir_b, dir_ok):
        d.mkdir(parents=True, exist_ok=True)

    (dir_a / ".overview.md").write_text("[Directory overview is not ready yet]", encoding="utf-8")
    (dir_b / ".overview.md").write_text("prefix\n[Directory overview is not available]", encoding="utf-8")
    (dir_ok / ".overview.md").write_text("# Ready Overview\nAll indexed.", encoding="utf-8")

    assert VikingDBObserver._scan_unready_directories() == 2
