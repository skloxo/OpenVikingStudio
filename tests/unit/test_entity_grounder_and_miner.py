"""Unit tests for EntityGrounder and async_session_miner entity grounding (#625)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SHARED_DIR = REPO_ROOT / "packages" / "shared-core" / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from entity_grounder import EntityGrounder, load_glossary  # noqa: E402


def test_ground_entities_aliases_and_word_boundaries() -> None:
    grounder = EntityGrounder()

    text = "在本地GPU机上同步 todo.tide.red 任务并检查 网格化管理平台 的 cpa-squad 节点"
    entities = grounder.ground_entities(text)
    assert set(entities) >= {"2080Ti", "Tududi", "GridPlatform", "CPA"}

    # Word-boundary guard: 'cpath' must NOT match 'CPA', 'vk_x' must NOT match 'VK'
    noise_text = "Traceback in /tmp/cpath/vk_x/file.py without known entities"
    assert grounder.ground_entities(noise_text) == []


def test_canonicalize_name() -> None:
    grounder = EntityGrounder()
    assert grounder.canonicalize_name("vk") == "OpenViking"
    assert grounder.canonicalize_name("本地2080Ti") == "2080Ti"
    assert grounder.canonicalize_name("unknown-skill") == "unknown-skill"


def test_custom_glossary_merge(tmp_path: Path) -> None:
    custom = tmp_path / "entity_glossary.json"
    custom.write_text(
        json.dumps({"CustomSvc": ["my-custom-svc", "自研服务"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    merged = load_glossary(custom)
    grounder = EntityGrounder(glossary=merged)
    assert "CustomSvc" in grounder.ground_entities("重启了自研服务并检查 2080ti 状态")
    assert "2080Ti" in grounder.ground_entities("重启了自研服务并检查 2080ti 状态")


def test_async_session_miner_ground_entities_helper() -> None:
    plugin_shared = REPO_ROOT / "packages" / "plugins" / "openviking-memory" / "shared"
    plugin_hooks = REPO_ROOT / "packages" / "plugins" / "openviking-memory" / "hooks"
    plugin_common = REPO_ROOT / "packages" / "openviking_plugin_common"
    for p in (str(plugin_shared), str(plugin_hooks), str(plugin_common.parent)):
        if p not in sys.path:
            sys.path.insert(0, p)

    miner_path = plugin_hooks / "async_session_miner.py"
    spec = importlib.util.spec_from_file_location("ov_async_session_miner_test", miner_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    grounded = mod._ground_entities("修复了 fsk.tide.red 在 wsl2 上的 keepass-vault 读取报错")
    assert set(grounded) >= {"GridPlatform", "WSL2", "KeePass"}
