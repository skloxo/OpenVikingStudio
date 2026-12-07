import importlib.util
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from openviking.service.auto_crystallizer_b5 import SeamDecisionGateB6
from openviking.utils.archive_utils import extract_zip_safe
from openviking.utils.resource_processor import _record_stage_safe


def test_extract_zip_safe_returns_single_top_dir_and_blocks_zip_slip(tmp_path):
    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("repo-main/README.md", "# Hello")
        zf.writestr("repo-main/src/app.py", "print(1)")

    content_dir = extract_zip_safe(good_zip, tmp_path / "out_good")
    assert content_dir.name == "repo-main"
    assert (content_dir / "README.md").read_text(encoding="utf-8") == "# Hello"

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")

    with pytest.raises(ValueError, match="Zip Slip"):
        extract_zip_safe(evil_zip, tmp_path / "out_evil")


def test_load_bundle_text_and_triggers(tmp_path):
    bundle = tmp_path / "demo-bundle"
    (bundle / "modules").mkdir(parents=True)
    (bundle / "SKILL.md").write_text(
        "---\ntriggers:\n  - Docker\n  - Kubernetes\n---\nMain Skill Body",
        encoding="utf-8",
    )
    (bundle / "modules" / "extra.md").write_text("Module Extra Content", encoding="utf-8")

    triggers, full_text = SeamDecisionGateB6._load_bundle_text_and_triggers(bundle)
    assert "docker" in triggers
    assert "kubernetes" in triggers
    assert "main skill body" in full_text
    assert "module extra content" in full_text


def test_record_stage_safe_swallows_telemetry_errors():
    with patch(
        "openviking.metrics.datasources.resource.ResourceIngestionEventDataSource.record_stage",
        side_effect=RuntimeError("db locked"),
    ) as mock_rec:
        _record_stage_safe("parse", "ok", 0.0, None)
        mock_rec.assert_called_once()


def test_scripts_auth_helper_prefers_env_then_conf_then_file(tmp_path, monkeypatch):
    helper_path = Path(__file__).resolve().parents[2] / "scripts" / "_auth_helper.py"
    spec = importlib.util.spec_from_file_location("_auth_helper_test", helper_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("OPENVIKING_ROOT_API_KEY", raising=False)
    monkeypatch.delenv("OPENVIKING_API_KEY", raising=False)

    (tmp_path / ".openviking" / "data").mkdir(parents=True)
    (tmp_path / ".openviking" / "data" / "root_key.txt").write_text("file-key\n", encoding="utf-8")
    assert mod.load_root_api_key() == "file-key"

    (tmp_path / ".openviking" / "ov.conf").write_text(
        '{"server": {"root_api_key": "conf-key"}}', encoding="utf-8"
    )
    assert mod.load_root_api_key() == "conf-key"

    monkeypatch.setenv("OPENVIKING_ROOT_API_KEY", "env-key")
    assert mod.load_root_api_key() == "env-key"
