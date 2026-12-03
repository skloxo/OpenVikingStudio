"""Unit tests for #497: configurable service endpoints and dynamic skill/peer catalogs."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def test_omni_search_client_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENVIKING_SEARXNG_URL", "http://search.internal:9999/search")
    monkeypatch.setenv("OPENVIKING_CRAWL4AI_URL", "http://crawl.internal:11235/crawl")

    from openviking.service.omni_search_client import OmniSearchClient

    osc = OmniSearchClient.__new__(OmniSearchClient)
    osc.rotator = MagicMock()

    get_urls: list[str] = []
    post_urls: list[str] = []

    class _FakeResp:
        status_code = 200

        def json(self) -> dict:
            return {"results": [{"title": "ok"}]}

    async def _fake_get(url: str, **kwargs):
        get_urls.append(url)
        return _FakeResp()

    async def _fake_post(url: str, **kwargs):
        post_urls.append(url)
        return _FakeResp()

    osc.client = MagicMock()
    osc.client.get = _fake_get
    osc.client.post = _fake_post
    osc._execute_with_retry = AsyncMock(return_value={})

    asyncio.run(osc.web_search("test query", max_results=1))
    asyncio.run(osc.crawl_local("https://example.com"))

    assert get_urls == ["http://search.internal:9999/search"]
    assert post_urls == ["http://crawl.internal:11235/crawl"]


def test_plugin_probes_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENVIKING_SEARXNG_URL", "http://searx-probe.local:19001")
    monkeypatch.setenv("OPENVIKING_CPA_URL", "http://cpa-probe.local:19002")

    from openviking.service.plugin_probes import PluginProbeRunner

    probed: list[tuple[str, int]] = []

    class _FakeSock:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def settimeout(self, t):
            pass

        def connect_ex(self, addr):
            probed.append(addr)
            return 0

    loop = asyncio.new_event_loop()
    try:
        with patch("socket.socket", return_value=_FakeSock()):
            s_res = loop.run_until_complete(PluginProbeRunner.probe_search())
            c_res = loop.run_until_complete(PluginProbeRunner.probe_cpa())
    finally:
        loop.close()

    assert s_res.status == "healthy"
    assert c_res.status == "healthy"
    assert ("searx-probe.local", 19001) in probed
    assert ("cpa-probe.local", 19002) in probed


def test_plugin_registry_public_url_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENVIKING_PUBLIC_URL", "https://custom-vk.example.com")
    monkeypatch.setenv("OPENVIKING_MCP_URL", "https://custom-vk.example.com/mcp-custom")

    from openviking.service.plugin_registry import PluginRegistry

    info = PluginRegistry.get_client_bridge_info("openviking-memory")
    assert info["package_url"].startswith("https://custom-vk.example.com/studio/")
    assert info["channels"]["universal_mcp"]["endpoint_url"] == "https://custom-vk.example.com/mcp-custom"


def test_entropy_watchdog_gold_queries_externalized(monkeypatch: pytest.MonkeyPatch) -> None:
    from openviking.service import entropy_watchdog as ew

    monkeypatch.delenv("OPENVIKING_GOLD_QUERIES", raising=False)
    assert isinstance(ew._load_gold_queries(), list)

    monkeypatch.setenv("OPENVIKING_GOLD_QUERIES", json.dumps(["q1", "q2"]))
    assert ew._load_gold_queries() == ["q1", "q2"]


def test_client_caps_constants_no_hardcoded_skill_count() -> None:
    from openviking.server.routers import client_caps_constants as ccc

    assert hasattr(ccc, "OFFICIAL_HOOKS")
    assert ccc.OFFICIAL_7_HOOKS == ccc.OFFICIAL_HOOKS
    constants_src = (_ROOT / "openviking" / "server" / "routers" / "client_caps_constants.py").read_text(encoding="utf-8")
    router_src = (_ROOT / "openviking" / "server" / "routers" / "client_caps.py").read_text(encoding="utf-8")
    assert "1214" not in constants_src
    assert "1214" not in router_src


def test_harness_catalog_dynamic_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from openviking.service import harness_catalog as hc

    assert hc.CORE_SKILLS_CATALOG == []

    skill_dir = tmp_path / "my-custom-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("# My Custom Skill\n", encoding="utf-8")

    monkeypatch.setenv("OPENVIKING_SKILLS_DIR", str(tmp_path))
    with patch("pathlib.Path.home", return_value=tmp_path / "empty_home"):
        catalog = hc._get_active_skills_catalog()

    names = [name for name, _desc, _path in catalog]
    assert "my-custom-skill" in names


def test_agent_peer_registry_policies_from_env_and_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openviking.service.agent_peer_registry import AgentPeerRegistry
    from openviking.storage.sqlite_base import SQLiteManager

    monkeypatch.setenv("OPENVIKING_BASELINE_FLEET", "peer-alpha@host1")
    monkeypatch.setenv("OPENVIKING_BLACKLISTED_PEERS", "ghost@host1")

    registry_file = tmp_path / "registry.json"
    reg = AgentPeerRegistry(registry_file=registry_file)
    reg.staging_base = tmp_path / "staging"
    reg.staging_base.mkdir()

    with SQLiteManager.open(reg._db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO agent_peer_policies (peer_id, policy) VALUES (?, ?)",
            ("peer-beta@host2", "baseline"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO agent_peer_policies (peer_id, policy) VALUES (?, ?)",
            ("peer-alpha@host1", "blacklisted"),
        )

    peers = reg.get_active_peers(account_id="test_acc")
    peer_ids = {p["id"] for p in peers}
    assert "peer-beta@host2" in peer_ids
    assert "peer-alpha@host1" not in peer_ids
    assert "ghost@host1" not in peer_ids
