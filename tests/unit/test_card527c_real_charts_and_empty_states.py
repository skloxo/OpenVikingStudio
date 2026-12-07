from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def test_latency_charts_share_component_and_have_no_fake_multipliers():
    shared = _read("src/routes/monitoring/-components/latency-percentile-chart.tsx")
    assert "export function LatencyPercentileChart" in shared
    for bad in ("0.38", "1.15", "2.87", "0.12", "0.45"):
        assert bad not in shared

    emb = _read("src/routes/monitoring/-components/embedding-latency-chart.tsx")
    rerank = _read("src/routes/monitoring/-components/rerank-latency-chart.tsx")
    assert "LatencyPercentileChart" in emb
    assert "LatencyPercentileChart" in rerank
    assert "0.12" not in emb and "0.45" not in emb
    assert "0.38" not in rerank and "1.15" not in rerank and "2.87" not in rerank


def test_skills_cockpits_have_no_fake_empty_state_percentages():
    b6 = _read("src/routes/skills/-components/b6-retina-regression-cockpit.tsx")
    assert "'98.5%'" not in b6
    assert "'96.2%'" not in b6
    assert "'95.0%'" not in b6

    evo = _read("src/routes/skills/-components/skill-evolution-cockpit.tsx")
    assert "total_homogenous_skills: 28" not in evo
    assert "attempt_pass_rate: 0.88" not in evo
    assert "statusData?.metrics ?? null" in evo

    cards = _read("src/routes/skills/-components/skills-metrics-cards.tsx")
    assert ": '100%'" not in cards
    assert "activeUtilizationRatio !== null ? `${activeUtilizationRatio}%` : '--'" in cards
