from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def test_privacy_tab_dynamic_rules_and_persistence():
    src = _read("src/routes/settings/-components/privacy-tab.tsx")
    assert "PRIVACY_PREFS_STORAGE_KEY" in src
    assert "localStorage" in src
    assert "{activeRuleCount}" in src
    assert "{t('hub.privacy.activeRules')}: 5" not in src
    assert "Disabled" in src


def test_setup_identity_directory_uses_real_health_fields_and_account_effect():
    src = _read("src/components/setup-identity-directory.tsx")
    assert "health?.mode" not in src
    assert "health?.admin_user" not in src
    assert "health?.auth_mode" in src
    assert "[adminApiKey, baseUrl, accountId]" in src


def test_server_doctor_dialog_probes_ready_and_branches_auto_heal():
    src = _read("src/components/server-doctor-dialog.tsx")
    assert "/ready" in src
    assert "isReady" in src
    assert "if (!res.data?.ok)" in src
    assert "toast.error(" in src


def test_benchmark_gold_mode_reciprocal_rank_tiles_and_dynamic_count():
    drawer = _read("src/routes/retrieval/-components/benchmark-drawer.tsx")
    assert "reciprocalRank" in drawer
    assert "Gold-32" not in drawer
    assert "32 题物理门禁" not in drawer
    assert "Gold-${queries.length}" in drawer

    tiles = _read("src/routes/retrieval/-components/benchmark/metrics-tiles.tsx")
    assert "mode === 'gold'" in tiles
    assert "metrics.mrr" in tiles

    suite = _read("src/routes/retrieval/-components/benchmark/query-suite.tsx")
    assert "32标尺" not in suite
    assert "GOLD_BENCHMARK_QUERIES.length" in suite
