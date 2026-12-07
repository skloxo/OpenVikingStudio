from pathlib import Path

from openviking.server.routers.agents import _generate_bootstrap_payload

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def test_native_bridge_resolver_uses_studio_base_and_no_hardcoded_domains():
    src = _read("src/routes/plugins/-lib/native-bridge-resolver.ts")
    for forbidden in (
        "https://vk.tide.red",
        "https://todo.tide.red",
        "10.128.226.5",
        "https://cpa.example.com",
    ):
        assert forbidden not in src
    assert "${studioBase}/studio/tududi-${version}.tgz" in src


def test_server_doctor_dialog_uses_window_origin_fallback():
    src = _read("src/components/server-doctor-dialog.tsx")
    assert "window.location.origin" in src


def test_agents_and_plugin_scanner_use_endpoint_resolver(monkeypatch):
    monkeypatch.setenv("OPENVIKING_ENDPOINT", "https://custom-ov.internal:2933")
    payload = _generate_bootstrap_payload("agent-1", "TestAgent", "user-1", connection_mode="apiClient")
    assert payload["target_server"] == "https://custom-ov.internal:2933/mcp"
    local_payload = _generate_bootstrap_payload("agent-1", "TestAgent", "user-1", connection_mode="realtimeApi")
    assert local_payload["target_server"] == "https://custom-ov.internal:2933/mcp"

    scanner_src = _read("openviking/service/plugin_scanner.py")
    assert "get_openviking_endpoint()" in scanner_src


def test_omni_search_client_has_no_hardcoded_personal_env_path():
    src = _read("openviking/service/omni_search_client.py")
    assert "/home/skloxo/" not in src
    assert "CRAWL4AI_ENV_FILE" in src
