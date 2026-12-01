import io
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

HOOKS_DIR = Path(__file__).resolve().parent.parent / "hooks"
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import ov_pre_invocation as hook
import async_session_miner as miner


def test_clean_query_strips_wrappers():
    raw = (
        "【OpenViking 核心记忆预取 (http://127.0.0.1:1933)】\n"
        "- [viking://user/memories/a]: old memory\n"
        "<ADDITIONAL_METADATA>\nworkspace: demo\n</ADDITIONAL_METADATA>\n"
        "Comments on artifact URI: file:///tmp/plan.md\n"
        "<USER_REQUEST>\n@[Quote] @agent 如何排查 NVR 离线？\n</USER_REQUEST>"
    )
    assert hook.clean_query(raw) == "如何排查 NVR 离线？"


def test_clean_query_empty_when_only_wrappers():
    raw = (
        "<ADDITIONAL_METADATA>foo: bar</ADDITIONAL_METADATA>\n"
        "<USER_REQUEST>   </USER_REQUEST>\n"
        "Comments on artifact URI: file:///tmp/a.md\n"
        "【OpenViking 核心记忆预取 (https://vk.tide.red)】\n"
        "- [viking://x]: y"
    )
    assert hook.clean_query(raw) == ""


def test_main_skips_prefetch_when_cleaned_query_empty():
    with tempfile.TemporaryDirectory() as tmp:
        transcript = Path(tmp) / "transcript.jsonl"
        transcript.write_text(
            json.dumps({
                "type": "USER_INPUT",
                "content": "<USER_REQUEST><ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA></USER_REQUEST>",
            }) + "\n",
            encoding="utf-8",
        )
        stdin_payload = json.dumps({"transcriptPath": str(transcript), "cwd": tmp}) + "\n"
        fake_stdout = io.BytesIO()
        fake_stdout_wrapper = mock.Mock()
        fake_stdout_wrapper.buffer = fake_stdout

        with mock.patch.object(hook, "is_hook_enabled_in_cloud", return_value=True), \
             mock.patch.object(hook, "_resolve_workspace_state", return_value={"recall_enabled": True}), \
             mock.patch("urllib.request.urlopen") as mock_urlopen, \
             mock.patch.object(sys, "stdin", io.StringIO(stdin_payload)), \
             mock.patch.object(sys, "stdout", fake_stdout_wrapper):
            hook.main()
            mock_urlopen.assert_not_called()

        assert json.loads(fake_stdout.getvalue().decode("utf-8")) == {}


def test_main_skips_prefetch_on_tool_loop_and_reactive_wakeup():
    with tempfile.TemporaryDirectory() as tmp:
        transcript = Path(tmp) / "transcript.jsonl"
        full_transcript = Path(tmp) / "transcript_full.jsonl"
        full_transcript.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "排查 502 错误"}),
                json.dumps({"step_index": 1, "type": "TOOL", "source": "MODEL", "content": "running"}),
            ]) + "\n",
            encoding="utf-8",
        )
        transcript.write_text("", encoding="utf-8")

        for payload in (
            {"transcriptPath": str(transcript), "cwd": tmp, "invocationNum": 1, "lastUserInput": "排查 502 错误"},
            {"transcriptPath": str(transcript), "cwd": tmp, "invocationNum": 0, "initialNumSteps": 2, "lastUserInput": "排查 502 错误"},
        ):
            fake_stdout = io.BytesIO()
            fake_stdout_wrapper = mock.Mock()
            fake_stdout_wrapper.buffer = fake_stdout
            with mock.patch.object(hook, "is_hook_enabled_in_cloud", return_value=True), \
                 mock.patch.object(hook, "_resolve_workspace_state", return_value={"recall_enabled": True}), \
                 mock.patch("urllib.request.urlopen") as mock_urlopen, \
                 mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload) + "\n")), \
                 mock.patch.object(sys, "stdout", fake_stdout_wrapper):
                hook.main()
                mock_urlopen.assert_not_called()
            assert json.loads(fake_stdout.getvalue().decode("utf-8")) == {}


def test_main_allows_new_turn_when_last_user_input_changes():
    with tempfile.TemporaryDirectory() as tmp:
        transcript = Path(tmp) / "transcript.jsonl"
        transcript.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "旧问题"}),
                json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL", "content": "旧回答"}),
            ]) + "\n",
            encoding="utf-8",
        )
        from antigravity_transcript import should_skip_pre_invocation_wakeup
        assert not should_skip_pre_invocation_wakeup(
            {"invocationNum": 0, "initialNumSteps": 2},
            str(transcript),
            "新问题来了",
            clean_fn=hook.clean_query,
        )


def test_miner_cursor_skips_running_tool_and_error_steps():
    with tempfile.TemporaryDirectory() as tmp:
        transcript = Path(tmp) / "transcript.jsonl"
        full_transcript = Path(tmp) / "transcript_full.jsonl"
        full_transcript.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "修复报错"}),
                json.dumps({"step_index": 1, "type": "GENERIC", "source": "MODEL", "status": "RUNNING", "content": "background daemon"}),
                json.dumps({"step_index": 2, "type": "TOOL", "source": "MODEL", "status": "ERROR", "content": "Command exited with code 1"}),
                json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "content": "已解决"}),
            ]) + "\n",
            encoding="utf-8",
        )
        transcript.write_text("", encoding="utf-8")

        res = miner.analyze_transcript(transcript, after_step=-1)
        assert res["last_step_index"] == 3
        assert res["total_steps"] == 4


if __name__ == "__main__":
    test_clean_query_strips_wrappers()
    test_clean_query_empty_when_only_wrappers()
    test_main_skips_prefetch_when_cleaned_query_empty()
    print("DRY_RUN_OK: all 3 assertions passed")
