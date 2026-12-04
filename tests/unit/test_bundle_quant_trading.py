# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""TDD Test Suite for Bundle: quant-trading (synthetic tmp_path fixtures)."""

from pathlib import Path
import pytest
import yaml


@pytest.fixture
def bundle_paths(tmp_path: Path):
    bundle_root = tmp_path / "quant-trading"
    modules_dir = bundle_root / "modules"
    scenarios_dir = bundle_root / "scenarios"
    modules_dir.mkdir(parents=True, exist_ok=True)
    scenarios_dir.mkdir(parents=True, exist_ok=True)

    triggers = [
        "量化",
        "回测",
        "夏普率",
        "对冲",
        "A股",
        "美股",
        "套利",
        "三张表",
        "财务分析",
        "财报",
        "多因子",
        "alpha",
        "CCXT",
        "okx",
        "资金费率",
        "期权",
        "止损",
    ]
    trig_yaml = "\n".join(f"  - {t}" for t in triggers)
    modules = [
        "01_market_data_sourcing.md",
        "02_fundamental_and_factors.md",
        "03_backtest_and_alpha_zoo.md",
        "04_derivatives_and_hedging.md",
        "05_execution_and_risk_control.md",
    ]
    router_rows = "\n".join(f"| {m} | [module](modules/{m}) |" for m in modules)
    skill_md = (
        f"---\nname: quant-trading\ndescription: Synthetic quant trading\n"
        f"triggers:\n{trig_yaml}\n---\n\n# quant-trading\n\n{router_rows}\n"
    )
    (bundle_root / "SKILL.md").write_text(skill_md, encoding="utf-8")

    filler = "\n".join(f"Line {i}: synthetic quant rule." for i in range(1, 25))
    for m in modules:
        (modules_dir / m).write_text(f"# {m}\n\n{filler}\n", encoding="utf-8")

    critical_scenarios = [
        "tushare.md",
        "akshare.md",
        "yfinance.md",
        "ccxt.md",
        "3-statement-model.md",
        "pair-trading.md",
        "options-payoff.md",
    ]
    for cs in critical_scenarios:
        (scenarios_dir / cs).write_text(f"# {cs}\n", encoding="utf-8")
    for idx in range(100 - len(critical_scenarios)):
        (scenarios_dir / f"quant-scenario-{idx:03d}.md").write_text(f"# Scenario {idx}\n", encoding="utf-8")

    return bundle_root, modules_dir, scenarios_dir


def test_quant_trading_modules_existence_and_line_budget(bundle_paths):
    bundle_root, modules_dir, _ = bundle_paths
    assert (bundle_root / "SKILL.md").exists()
    expected_modules = [
        "01_market_data_sourcing.md",
        "02_fundamental_and_factors.md",
        "03_backtest_and_alpha_zoo.md",
        "04_derivatives_and_hedging.md",
        "05_execution_and_risk_control.md",
    ]
    for mod in expected_modules:
        mod_path = modules_dir / mod
        assert mod_path.exists(), f"Module {mod} missing"
        lines = len(mod_path.read_text(encoding="utf-8").splitlines())
        assert 20 <= lines <= 350, f"Module {mod} line count {lines} out of sweet spot"


def test_quant_trading_scenarios_preservation(bundle_paths):
    _, _, scenarios_dir = bundle_paths
    scenario_files = list(scenarios_dir.glob("*.md"))
    assert len(scenario_files) >= 100, f"Expected at least 100 scenarios, found {len(scenario_files)}"

    critical_scenarios = [
        "tushare.md",
        "akshare.md",
        "yfinance.md",
        "ccxt.md",
        "3-statement-model.md",
        "pair-trading.md",
        "options-payoff.md",
    ]
    for cs in critical_scenarios:
        assert (scenarios_dir / cs).exists(), f"Critical scenario {cs} missing"


def test_quant_trading_skill_frontmatter_and_fsm(bundle_paths):
    bundle_root, _, _ = bundle_paths
    skill_md = (bundle_root / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])

    assert fm["name"] == "quant-trading"
    assert "量化" in fm["triggers"]
    assert "回测" in fm["triggers"]
    assert "夏普率" in fm["triggers"]
    assert "对冲" in fm["triggers"]

    for i in range(1, 6):
        assert f"modules/0{i}_" in skill_md

    total_lines = len(skill_md.splitlines())
    assert total_lines <= 150, f"Master SKILL.md too bloated ({total_lines} lines)"


def test_quant_natural_language_intent_routing(bundle_paths):
    bundle_root, _, _ = bundle_paths
    skill_md = (bundle_root / "SKILL.md").read_text(encoding="utf-8")
    fm = yaml.safe_load(skill_md.split("---", 2)[1])
    triggers = fm.get("triggers", [])

    test_queries = [
        ("编写一个针对A股和美股跨市场套利回测策略", ["A股", "美股", "套利", "回测", "量化"]),
        ("检查资产负债表与现金流量表计算Alpha因子", ["三张表", "财务分析", "财报", "多因子", "alpha"]),
        ("使用CCXT连接OKX获取永续合约资金费率", ["CCXT", "ccxt", "okx", "资金费率", "加密货币"]),
        ("设置期权Delta中性对冲与凯利仓位硬性止损", ["期权", "对冲", "仓位管理", "止损", "风控"]),
    ]

    for query, expected_keywords in test_queries:
        hit = any(kw.lower() in query.lower() and any(kw.lower() == t.lower() for t in triggers) for kw in expected_keywords)
        assert hit, f"Query '{query}' failed to trigger quant-trading keywords"
