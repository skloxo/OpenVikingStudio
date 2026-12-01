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


if __name__ == "__main__":
    test_clean_query_strips_wrappers()
    test_clean_query_empty_when_only_wrappers()
    test_main_skips_prefetch_when_cleaned_query_empty()
    print("DRY_RUN_OK: all 3 assertions passed")
