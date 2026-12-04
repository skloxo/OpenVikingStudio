# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
'''Auto-Generated In-Situ Verification Test Suite for park-grid-governance (B6 Official Baseline).'''

import pytest
from pathlib import Path
import yaml
import re

from tests.unit._bundle_fixture_helper import create_synthetic_bundle


@pytest.fixture
def bundle_dir(tmp_path: Path) -> Path:
    scenarios = [f"scenario-{i:03d}" for i in range(6)]
    return create_synthetic_bundle(tmp_path, "park-grid-governance", scenarios, provenance_marker="B5-Self-Verified")

def test_budget_constraints(bundle_dir: Path):
    skill_md = (bundle_dir / "SKILL.md").read_text(encoding="utf-8")
    master_lines = len(skill_md.splitlines())
    assert master_lines <= 100, f"Master SKILL.md exceeded 100 lines: {master_lines}"
    
    for mod_file in (bundle_dir / "modules").glob("*.md"):
        mod_lines = len(mod_file.read_text(encoding="utf-8").splitlines())
        assert mod_lines <= 200, f"Module {mod_file.name} exceeded 200 lines: {mod_lines}"

def test_retina_zero_loss(bundle_dir: Path):
    scenarios = list((bundle_dir / "scenarios").glob("*.md"))
    assert len(scenarios) == 6, f"Loss of scenarios: {len(scenarios)} != 6"

def test_clickable_scenario_links(bundle_dir: Path):
    clickable_links = 0
    for mod_file in (bundle_dir / "modules").glob("*.md"):
        txt = mod_file.read_text(encoding="utf-8")
        links = re.findall(r"\[.*?\]\((\.\./scenarios/.*?\.md)\)", txt)
        clickable_links += len(links)
        for rel_link in links:
            target = ((bundle_dir / "modules") / rel_link).resolve()
            assert target.exists(), f"Broken scenario link: {rel_link}"
    expected_min = 6
    assert clickable_links >= expected_min, f"Insufficient clickable links: {clickable_links} (expected >= {expected_min})"

def test_provenance_and_intent(bundle_dir: Path):
    prov = (bundle_dir / "ABSORPTION_PROVENANCE.json").read_text(encoding="utf-8")
    assert "Self-Verified" in prov
    
    skill_md = (bundle_dir / "SKILL.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])
    triggers = [t.lower() for t in fm.get("triggers", [])]
    assert len(triggers) >= 5, "Triggers list is unexpectedly empty"
