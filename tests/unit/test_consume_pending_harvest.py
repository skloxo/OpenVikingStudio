"""Unit tests for three-stage pending_harvest consumer (#645)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = REPO_ROOT / "packages" / "plugins" / "openviking-memory"
SCRIPT_PATH = PLUGIN_DIR / "scripts" / "consume_pending_harvest.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("ov_consume_pending_harvest", SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_consume_pending_harvest_dry_run_and_apply(tmp_path: Path) -> None:
    mod = _load_mod()
    pending = tmp_path / "pending_harvest"
    pending.mkdir()

    # 1. Empty summary -> DROP_EMPTY
    (pending / "harvest_empty.json").write_text(
        json.dumps({"session_id": "s1", "error_summary": [""]}),
        encoding="utf-8",
    )
    # 2. Duplicate summary -> DEDUP_SKIP
    (pending / "harvest_dup.json").write_text(
        json.dumps(
            {
                "session_id": "s2",
                "error_summary": ["在本地GPU机上修复了 WSL2 端口占用问题并重启服务验证通过，确认不再出现抢绑端口"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # 3. Novel valuable summary -> PROMOTE
    (pending / "harvest_novel.json").write_text(
        json.dumps(
            {
                "session_id": "s3",
                "error_summary": ["在 todo.tide.red 修复了 fsk.tide.red 的特定校验边界异常并验证通过"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    def fake_search(q: str) -> float:
        return 0.92 if "WSL2" in q else 0.40

    written = []

    def fake_write(uri: str, content: str) -> bool:
        written.append((uri, content))
        return True

    # Dry-run must perform zero writes and zero file moves
    dry = mod.consume_pending_harvest(
        pending,
        plugin_dir=PLUGIN_DIR,
        apply=False,
        search_fn=fake_search,
        write_fn=fake_write,
    )
    assert dry["mode"] == "dry_run"
    assert dry["counts"] == {"DROP_EMPTY": 1, "DEDUP_SKIP": 1, "PROMOTE": 1, "DEFERRED_OFFLINE": 0}
    assert written == []
    assert len(list(pending.glob("harvest_*.json"))) == 3

    # Apply moves all 3 into .archived/ and promotes only the novel one
    applied = mod.consume_pending_harvest(
        pending,
        plugin_dir=PLUGIN_DIR,
        apply=True,
        search_fn=fake_search,
        write_fn=fake_write,
    )
    assert applied["mode"] == "apply"
    assert applied["counts"] == {"DROP_EMPTY": 1, "DEDUP_SKIP": 1, "PROMOTE": 1, "DEFERRED_OFFLINE": 0}
    assert len(written) == 1
    assert written[0][0].endswith("/harvest_novel.md")
    assert "Tududi" in written[0][1]
    assert "GridPlatform" in written[0][1]
    assert list(pending.glob("harvest_*.json")) == []
    assert len(list((pending / ".archived").glob("harvest_*.json"))) == 3
