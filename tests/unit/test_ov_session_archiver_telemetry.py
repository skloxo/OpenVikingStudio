import io
import json
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parents[2] / "packages" / "plugins" / "openviking-memory" / "hooks"
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import async_session_miner  # noqa: E402
import ov_session_archiver  # noqa: E402


def test_extract_hook_context_reads_stdin_json(monkeypatch):
    """Verify ov_session_archiver.extract_hook_context parses transcriptPath and cwd."""
    payload = json.dumps({"transcriptPath": "/tmp/t.jsonl", "cwd": "/tmp/ws"}) + "\n"
    fake_stdin = io.StringIO(payload)
    fake_stdin.isatty = lambda: False  # type: ignore[method-assign]
    monkeypatch.setattr(sys, "stdin", fake_stdin)

    tp, cwd = ov_session_archiver.extract_hook_context()
    assert tp == "/tmp/t.jsonl"
    assert cwd == "/tmp/ws"


def test_analyze_transcript_extracts_ledger_errors_and_cursor(tmp_path):
    """Verify async_session_miner.analyze_transcript extracts ledger, error recovery, and cursor."""
    transcript_file = tmp_path / "transcript.jsonl"
    events = [
        {
            "step_index": 0,
            "type": "USER_INPUT",
            "source": "USER_EXPLICIT",
            "status": "DONE",
            "cwd": str(tmp_path),
            "content": "Fix the bug",
        },
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "status": "ERROR",
            "content": "Command exited with code 1 while running pytest",
        },
        {
            "step_index": 2,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "content": "Master Memory Ledger: saved recipe. Avoid #4ade80.",
        },
    ]
    transcript_file.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    result = async_session_miner.analyze_transcript(transcript_file)
    assert result["total_steps"] == 3
    assert result["has_ledger"] is True
    assert result["had_error"] is True
    assert result["resolved_in_turn"] is True
    assert result["green_violations_count"] == 1
    assert result["last_step_index"] == 2
