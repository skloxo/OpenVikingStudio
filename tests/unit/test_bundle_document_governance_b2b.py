# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
'''TDD Test Suite for document-governance Capability Bundle (B2B Anti-Overengineering).'''

import pytest
from pathlib import Path
import yaml
import re

from tests.unit._bundle_fixture_helper import create_synthetic_bundle


@pytest.fixture
def bundle_dir(tmp_path: Path) -> Path:
    scenarios = [f"scenario-{i:03d}" for i in range(100)]
    return create_synthetic_bundle(
        tmp_path,
        "document-governance",
        scenarios,
        triggers=("公文规范", "工作周报", "pdca", "excel", "知识提炼"),
        provenance_marker="B2B-Pragmatic",
    )

def test_doc_gov_budget_constraints(bundle_dir: Path):
    skill_md = (bundle_dir / "SKILL.md").read_text(encoding="utf-8")
    master_lines = len(skill_md.splitlines())
    assert master_lines <= 100, f"Master SKILL.md exceeded 100 lines: {master_lines}"
    
    for mod_file in (bundle_dir / "modules").glob("*.md"):
        mod_lines = len(mod_file.read_text(encoding="utf-8").splitlines())
        assert mod_lines <= 200, f"Module {mod_file.name} exceeded 200 lines: {mod_lines}"

def test_doc_gov_retina_zero_loss(bundle_dir: Path):
    scenarios = list((bundle_dir / "scenarios").glob("*.md"))
    assert len(scenarios) == 100, f"Loss of scenarios: {len(scenarios)} != 100"

def test_doc_gov_clickable_scenario_links(bundle_dir: Path):
    clickable_links = 0
    for mod_file in (bundle_dir / "modules").glob("*.md"):
        txt = mod_file.read_text(encoding="utf-8")
        links = re.findall(r"\[.*?\]\((\.\./scenarios/.*?\.md)\)", txt)
        clickable_links += len(links)
        for rel_link in links:
            target = ((bundle_dir / "modules") / rel_link).resolve()
            assert target.exists(), f"Broken scenario link: {rel_link}"
    assert clickable_links >= 20, f"Insufficient clickable links: {clickable_links}"

def test_doc_gov_provenance_and_intent(bundle_dir: Path):
    prov = (bundle_dir / "ABSORPTION_PROVENANCE.json").read_text(encoding="utf-8")
    assert "B2B-Pragmatic" in prov
    
    skill_md = (bundle_dir / "SKILL.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])
    triggers = [t.lower() for t in fm.get("triggers", [])]
    
    # Must hit core domain keywords
    assert any("公文规范" in t or "公文" in t for t in triggers)
    assert any("工作周报" in t or "周报" in t for t in triggers)
    assert any("pdca" in t for t in triggers)
    assert any("excel" in t for t in triggers)
    assert any("知识提炼" in t or "研报" in t for t in triggers)
