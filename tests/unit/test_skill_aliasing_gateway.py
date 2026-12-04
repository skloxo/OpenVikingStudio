# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Test suite for Skill Aliasing & Virtual Projection Gateway."""

from pathlib import Path
import pytest

from openviking.service.skill_aliasing_router import SkillAliasingRouter
from tests.unit._bundle_fixture_helper import create_synthetic_bundle


@pytest.fixture
def skills_root(tmp_path: Path) -> Path:
    root = tmp_path / "skills"
    create_synthetic_bundle(root, "quant-trading", scenarios=("tide-trading-dev",))
    create_synthetic_bundle(root, "cpa-squad", scenarios=("cpa-probe",))
    return root


def test_alias_discovery_from_scenarios(skills_root: Path):
    router = SkillAliasingRouter(skills_root=skills_root)
    mapping = router.get_alias_map()

    assert "tide-trading-dev" in mapping, "Failed to discover tide-trading-dev scenario"
    bundle_name, rel_path = mapping["tide-trading-dev"]
    assert bundle_name in ["quant-trading", "antigravity-host-ops"]
    assert rel_path.name == "tide-trading-dev.md"


def test_explicit_alias_resolution(skills_root: Path):
    router = SkillAliasingRouter(skills_root=skills_root)

    res = router.resolve("cpa_squad")
    assert res is not None
    assert res["target_name"] in ["cpa_squad", "cpa-squad", "quant-trading"]


def test_virtual_skill_detail_assembly(skills_root: Path):
    router = SkillAliasingRouter(skills_root=skills_root)
    detail = router.get_virtual_skill("tide-trading-dev")

    assert detail is not None
    assert detail["name"] == "tide-trading-dev"
    assert detail["parent_bundle"] in ["quant-trading", "antigravity-host-ops"]
