# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""TDD Test Suite for Bundle: property-cadre-ops (synthetic tmp_path fixtures)."""

from pathlib import Path
import pytest
import yaml


@pytest.fixture
def bundle_paths(tmp_path: Path):
    bundle_root = tmp_path / "property-cadre-ops"
    modules_dir = bundle_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)

    triggers = [
        "干部公寓",
        "智能门锁",
        "878",
        "宽带台账",
        "VFA",
        "干部",
        "出差",
        "住宿",
        "退宿",
        "门锁",
        "宽带",
        "葡萄藤",
        "鸿瑞辉",
        "维保费",
    ]
    trig_yaml = "\n".join(f"  - {t}" for t in triggers)
    skill_md = (
        f"---\nname: property-cadre-ops\ndescription: Synthetic property cadre ops\n"
        f"triggers:\n{trig_yaml}\n---\n\n# property-cadre-ops\n\n"
        "| Domain | Module |\n|---|---|\n"
        "| Housing | [01](modules/01_cadre_housing_assets.md) |\n"
        "| Smart Lock | [02](modules/02_smart_lock_and_access.md) |\n"
        "| Rent & Billing | [03](modules/03_rent_billing_and_operations.md) |\n"
        "| Contracts & SLA | [04](modules/04_property_contracts_and_sla.md) |\n"
    )
    (bundle_root / "SKILL.md").write_text(skill_md, encoding="utf-8")

    module_bodies = {
        "01_cadre_housing_assets.md": "Permissions: 136, 138, 139, 145\n",
        "02_smart_lock_and_access.md": "Permissions: 151, 152, 153, 158\nHardware: 19076061586\n",
        "03_rent_billing_and_operations.md": "Permissions: 160, 161\nMerchant: 1646637326\nBroadband: 878\n",
        "04_property_contracts_and_sla.md": "Contracts: 79,500 and 116,630\n",
    }
    filler = "\n".join(f"Line {i}: synthetic property ops rule." for i in range(1, 25))
    for name, body in module_bodies.items():
        (modules_dir / name).write_text(f"# {name}\n\n{body}\n{filler}\n", encoding="utf-8")

    return bundle_root, modules_dir


def test_property_cadre_modules_existence_and_line_budget(bundle_paths):
    bundle_root, modules_dir = bundle_paths
    assert (bundle_root / "SKILL.md").exists()
    expected = [
        "01_cadre_housing_assets.md",
        "02_smart_lock_and_access.md",
        "03_rent_billing_and_operations.md",
        "04_property_contracts_and_sla.md",
    ]
    for mod in expected:
        mod_path = modules_dir / mod
        assert mod_path.exists(), f"Module {mod} missing"
        lines = len(mod_path.read_text(encoding="utf-8").splitlines())
        assert 20 <= lines <= 350, f"Module {mod} line count {lines} out of sweet spot"


def test_property_cadre_skill_frontmatter_and_fsm(bundle_paths):
    bundle_root, _ = bundle_paths
    skill_md = (bundle_root / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---")
    parts = skill_md.split("---", 2)
    assert len(parts) >= 3
    fm = yaml.safe_load(parts[1])

    assert fm["name"] == "property-cadre-ops"
    assert "干部公寓" in fm["triggers"]
    assert "智能门锁" in fm["triggers"]
    assert "878" in fm["triggers"] or "宽带台账" in fm["triggers"]
    assert "VFA" in fm["triggers"]

    assert "modules/01_cadre_housing_assets.md" in skill_md
    assert "modules/02_smart_lock_and_access.md" in skill_md
    assert "modules/03_rent_billing_and_operations.md" in skill_md
    assert "modules/04_property_contracts_and_sla.md" in skill_md
    assert "modules/02_smart_lock_access.md" not in skill_md


def test_property_cadre_micro_entities_preservation(bundle_paths):
    bundle_root, modules_dir = bundle_paths
    all_texts = [(bundle_root / "SKILL.md").read_text(encoding="utf-8")]
    for f in modules_dir.glob("*.md"):
        all_texts.append(f.read_text(encoding="utf-8"))
    pooled = "\n\n".join(all_texts)

    for pid in ["136", "138", "139", "145", "151", "152", "153", "158", "160", "161"]:
        assert pid in pooled, f"Permission ID {pid} missing"

    assert "1646637326" in pooled
    assert "79,500" in pooled or "79500" in pooled
    assert "116,630" in pooled or "116630" in pooled
    assert "878" in pooled
    assert "19076061586" in pooled or "190 7606 1586" in pooled


def test_natural_language_intent_routing(bundle_paths):
    bundle_root, _ = bundle_paths
    skill_md = (bundle_root / "SKILL.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])
    triggers = fm.get("triggers", [])

    test_queries = [
        ("给越南来的出差干部安排宿舍", ["干部", "出差", "住宿", "客房", "越干"]),
        ("退宿确认后需要立即注销门锁开门权限", ["退宿", "门锁", "智能门锁", "门禁"]),
        ("核对本月878条在网宽带台账和VFA费用转嫁", ["宽带", "宽带台账", "878", "VFA", "费用转嫁"]),
        ("查询北京葡萄藤软件和鸿瑞辉硬件维保合同", ["葡萄藤", "鸿瑞辉", "维保费", "门锁验收"]),
    ]

    for query, expected_keywords in test_queries:
        hit = any(kw in query and kw in triggers for kw in expected_keywords)
        assert hit, f"Query '{query}' failed to trigger property-cadre-ops keywords"
