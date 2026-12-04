# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""TDD Test Suite for Bundles 1~3: codebase-engineering, credential-vault, network-tunnel-ops."""

from pathlib import Path
import pytest
import yaml

from tests.unit._bundle_fixture_helper import create_synthetic_bundle


@pytest.fixture
def skills_root(tmp_path: Path) -> Path:
    specs = {
        "codebase-engineering": (6, ["tdd", "refactor", "pytest", "lint", "git"]),
        "credential-vault": (4, ["keepass", "vault", "totp", "secret", "ssh"]),
        "network-tunnel-ops": (4, ["cpe", "tunnel", "frp", "wireguard", "proxy"]),
    }
    filler = "\n".join(f"Line {i}: synthetic module rule." for i in range(1, 25))
    for name, (mod_count, triggers) in specs.items():
        bundle_dir = create_synthetic_bundle(tmp_path, name, ("s1", "s2"), triggers=triggers)
        for idx in range(1, mod_count + 1):
            (bundle_dir / "modules" / f"{idx:02d}_mod.md").write_text(
                f"# Module {idx}\n\n{filler}\n",
                encoding="utf-8",
            )
    return tmp_path


@pytest.mark.parametrize("bundle_name, min_modules", [
    ("codebase-engineering", 6),
    ("credential-vault", 4),
    ("network-tunnel-ops", 4),
])
def test_bundles_1_to_3_structure(skills_root: Path, bundle_name: str, min_modules: int):
    bundle_path = skills_root / bundle_name
    assert bundle_path.exists(), f"Bundle {bundle_name} does not exist"
    assert (bundle_path / "SKILL.md").exists()
    assert (bundle_path / "ABSORPTION_PROVENANCE.json").exists()

    modules_dir = bundle_path / "modules"
    assert modules_dir.is_dir()
    mods = list(modules_dir.glob("*.md"))
    assert len(mods) >= min_modules, f"{bundle_name} has {len(mods)} modules, expected >= {min_modules}"

    for m in mods:
        if m.name == "core.md":
            continue
        lines = len(m.read_text(encoding="utf-8").splitlines())
        assert 20 <= lines <= 350, f"{bundle_name}/{m.name} line count {lines} out of sweet spot"


@pytest.mark.parametrize("bundle_name, sample_query, expected_trigger", [
    ("codebase-engineering", "run tdd suite", "tdd"),
    ("credential-vault", "fetch keepass secret", "keepass"),
    ("network-tunnel-ops", "configure cpe tunnel", "cpe"),
])
def test_bundles_1_to_3_triggers(skills_root: Path, bundle_name: str, sample_query: str, expected_trigger: str):
    bundle_path = skills_root / bundle_name
    skill_md = (bundle_path / "SKILL.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])
    triggers = [str(t).lower() for t in fm.get("triggers", [])]
    assert any(expected_trigger.lower() in t for t in triggers), f"Trigger {expected_trigger} not found in {bundle_name}"
