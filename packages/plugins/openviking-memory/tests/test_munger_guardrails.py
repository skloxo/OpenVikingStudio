import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
from pathlib import Path
from unittest import mock

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
HOOKS_DIR = PLUGIN_DIR / "hooks"
SCRIPTS_DIR = PLUGIN_DIR / "scripts"
SHARED_DIR = PLUGIN_DIR / "shared"

for p in (PLUGIN_DIR, HOOKS_DIR, SCRIPTS_DIR, SHARED_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import async_session_miner as miner
import ov_pre_invocation as pre_hook
import ov_sandbox_guard as sandbox_hook
import ov_session_archiver as stop_hook
import session_split

_setup_spec = importlib.util.spec_from_file_location("ov_plugin_setup", PLUGIN_DIR / "setup.py")
plugin_setup = importlib.util.module_from_spec(_setup_spec)
_setup_spec.loader.exec_module(plugin_setup)
from openviking_plugin_common import (
    acquire_pid_lock,
    atomic_write_json,
    prune_old_files,
    release_pid_lock,
)


def _mock_http_response(payload: dict):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    cm = mock.MagicMock()
    cm.__enter__.return_value = cm
    cm.__exit__.return_value = False
    cm.status = 200
    cm.read.return_value = raw
    return cm


def _run_pre_hook(
    plugin_dir: Path,
    stdin_payload: dict,
    *,
    search_items: list | None = None,
    ws_state: dict | None = None,
    local_cfg: dict | None = None,
):
    fake_stdout = io.BytesIO()
    fake_stdout_wrapper = mock.Mock()
    fake_stdout_wrapper.buffer = fake_stdout

    captured_requests = []

    def _fake_urlopen(req, timeout=None):
        captured_requests.append((req, timeout))
        return _mock_http_response({"status": "ok", "result": {"resources": search_items or []}})

    with mock.patch.object(pre_hook, "load_plugin_config", return_value=("https://vk.tide.red", "k", plugin_dir)), \
         mock.patch.object(pre_hook, "is_hook_enabled_in_cloud", return_value=True), \
         mock.patch.object(pre_hook, "_load_local_config", return_value=local_cfg or {}), \
         mock.patch.object(pre_hook, "_resolve_workspace_state", return_value=ws_state or {"recall_enabled": True, "peer_scope": "all"}), \
         mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen) as mock_urlopen, \
         mock.patch.object(sys, "stdin", io.StringIO(json.dumps(stdin_payload) + "\n")), \
         mock.patch.object(sys, "stdout", fake_stdout_wrapper):
        pre_hook.main()

    out_bytes = fake_stdout.getvalue()
    return json.loads(out_bytes.decode("utf-8")), captured_requests, mock_urlopen


# --- A1: Concurrent atomic writes, PermissionError retries, 7d GC ---

def test_a1_concurrent_state_atomic_writes_stress(tmp_path):
    state_dir = tmp_path / ".state"
    errors = []

    # 1. Per-session sharded concurrent stress (12 Swarm agents -> 12 sharded state files, 0 contention)
    def _sharded_worker(tid: int):
        try:
            target = state_dir / f"prefetch_shard_{tid:02d}.json"
            for i in range(15):
                ok = atomic_write_json(
                    target,
                    {"worker": tid, "iter": i, "uris": [f"viking://a/{tid}/{i}"]},
                    use_lock=False,
                    fail_open=False,
                )
                assert ok is True
                parsed = json.loads(target.read_text(encoding="utf-8"))
                assert parsed["worker"] == tid and parsed["iter"] == i
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_sharded_worker, args=(t,)) for t in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"Sharded concurrent write errors: {errors}"

    # 2. Extreme same-file contention (12 threads hammering 1 file with fail_open=True: 0 crashes, 0 torn JSON)
    shared_target = state_dir / "prefetch_same_conv.json"
    successes = {"count": 0}
    lock = threading.Lock()

    def _same_file_worker(tid: int):
        try:
            for i in range(10):
                if atomic_write_json(
                    shared_target,
                    {"worker": tid, "iter": i},
                    use_lock=False,
                    fail_open=True,
                ):
                    with lock:
                        successes["count"] += 1
                try:
                    raw = shared_target.read_text(encoding="utf-8")
                    parsed = json.loads(raw)
                    assert isinstance(parsed, dict)
                except (FileNotFoundError, PermissionError):
                    pass
        except Exception as exc:
            errors.append(exc)

    threads2 = [threading.Thread(target=_same_file_worker, args=(t,)) for t in range(12)]
    for t in threads2:
        t.start()
    for t in threads2:
        t.join()

    assert not errors, f"Same-file contention produced corrupt/unhandled error: {errors}"
    assert successes["count"] > 0
    assert isinstance(json.loads(shared_target.read_text(encoding="utf-8")), dict)
    assert list(state_dir.glob("*.tmp")) == []


def test_a1_atomic_write_retries_permission_error(tmp_path):
    target = tmp_path / ".state" / "prefetch_retry.json"
    real_replace = os.replace
    calls = {"n": 0}

    def _flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError("WinError 32 simulated")
        return real_replace(src, dst)

    with mock.patch("os.replace", side_effect=_flaky_replace):
        ok = atomic_write_json(target, {"ok": True}, use_lock=False, fail_open=False)

    assert ok is True
    assert calls["n"] == 3
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}


def test_a1_prune_old_files_caps_at_50(tmp_path):
    old_ts = time.time() - (8 * 86400)
    for i in range(60):
        f = tmp_path / f"prefetch_old_{i:02d}.json"
        f.write_text("{}", encoding="utf-8")
        os.utime(f, (old_ts, old_ts))
    for i in range(5):
        f = tmp_path / f"prefetch_new_{i:02d}.json"
        f.write_text("{}", encoding="utf-8")

    removed = prune_old_files(tmp_path, "prefetch_*.json", ttl_seconds=7 * 86400, max_delete=50)
    assert removed == 50
    remaining_old = list(tmp_path.glob("prefetch_old_*.json"))
    remaining_new = list(tmp_path.glob("prefetch_new_*.json"))
    assert len(remaining_old) == 10
    assert len(remaining_new) == 5


# --- A2: Process-level stdout isolation, O(1) tail read, monotonic deadline ---

def test_a2_subprocess_stdout_isolation_and_purity(tmp_path):
    script = HOOKS_DIR / "ov_pre_invocation.py"
    res = subprocess.run(
        [sys.executable, "-X", "utf8", "-E", "-s", "-S", str(script)],
        input=json.dumps({"cwd": str(tmp_path), "lastUserInput": "ok"}) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=4.0,
    )
    assert res.returncode == 0
    lines = res.stdout.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {}


def test_a2_emit_json_replaces_surrogates():
    buf = io.BytesIO()
    pre_hook.emit_json({"msg": "bad\ud800surrogate"}, raw_out=buf)
    raw = buf.getvalue()
    assert raw.endswith(b"\n")
    parsed = json.loads(raw.decode("utf-8"))
    assert "surrogate" in parsed["msg"]


def test_a2_o1_tail_read_large_transcript(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    with open(transcript, "w", encoding="utf-8") as f:
        f.write(json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "远古提问"}) + "\n")
        filler = json.dumps({"step_index": 1, "type": "TOOL", "content": "x" * 2048}) + "\n"
        for _ in range(100):  # ~200KB > 64KB
            f.write(filler)
        f.write(json.dumps({"step_index": 102, "type": "USER_INPUT", "content": "最新核心问题"}) + "\n")

    with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"transcriptPath": str(transcript)}) + "\n")):
        ctx = pre_hook.extract_hook_context_v2()

    assert ctx["query"] == "最新核心问题"
    assert ctx["max_step_idx"] == 102


def test_a2_monotonic_deadline_exhaustion_skips_network():
    now = time.monotonic()
    assert pre_hook._remaining_timeout(now - 0.1) is None
    t = pre_hook._remaining_timeout(now + 2.8, cap=1.5)
    assert t is not None and 0.3 <= t <= 1.5


def test_a2_sandbox_guard_stdout_purity():
    script = HOOKS_DIR / "ov_sandbox_guard.py"
    res = subprocess.run(
        [sys.executable, "-X", "utf8", "-E", "-s", "-S", str(script)],
        input=json.dumps({"toolCall": {"args": {"CommandLine": "DROP DATABASE prod;"}}}) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=4.0,
    )
    assert res.returncode == 0
    lines = res.stdout.splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["decision"] == "deny"


# --- A3: Layer-1 cursor short-circuit, Layer-2 URI dedup & compaction reset ---

def test_a3_layer1_cursor_short_circuit_zero_network(tmp_path):
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    conv_dir = tmp_path / "brain" / "conv-a3-layer1" / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    transcript = conv_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "干部公寓网络开通流程"}) + "\n",
        encoding="utf-8",
    )

    items = [
        {"uri": "viking://resources/cadre_112.md", "score": 0.82, "abstract": "112 宽带开通 SOP"},
    ]
    out1, reqs1, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript), "cwd": str(tmp_path)}, search_items=items)
    assert "injectSteps" in out1
    assert len(reqs1) == 1

    # Second invocation with identical USER_INPUT -> Layer-1 short-circuits with 0 network IO
    t0 = time.perf_counter()
    out2, reqs2, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript), "cwd": str(tmp_path)}, search_items=items)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert out2 == {}
    assert len(reqs2) == 0
    assert elapsed_ms < 50.0


def test_a3_layer2_uri_dedup_and_compaction_reset(tmp_path):
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    conv_dir = tmp_path / "brain" / "conv-a3-layer2" / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    transcript = conv_dir / "transcript.jsonl"

    # Turn 1: injects URI A
    transcript.write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "排查 112 故障"}) + "\n",
        encoding="utf-8",
    )
    items_t1 = [{"uri": "viking://resources/a.md", "score": 0.85, "abstract": "Doc A"}]
    out1, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_t1)
    assert "viking://resources/a.md" in out1["injectSteps"][0]["ephemeralMessage"]

    # Turn 2: new USER_INPUT returning A and B -> A deduped, only B injected
    with open(transcript, "a", encoding="utf-8") as f:
        f.write(json.dumps({"step_index": 3, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "继续排查宽带"}) + "\n")
    items_t2 = [
        {"uri": "viking://resources/a.md", "score": 0.85, "abstract": "Doc A"},
        {"uri": "viking://resources/b.md", "score": 0.80, "abstract": "Doc B"},
    ]
    out2, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_t2)
    msg2 = out2["injectSteps"][0]["ephemeralMessage"]
    assert "viking://resources/a.md" not in msg2
    assert "viking://resources/b.md" in msg2

    # Turn 3: COMPACT event appears -> resets injected_uris so A can be injected again
    with open(transcript, "a", encoding="utf-8") as f:
        f.write(json.dumps({"step_index": 5, "type": "CONTEXT_SUMMARY", "content": "compacted"}) + "\n")
        f.write(json.dumps({"step_index": 6, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "压缩后重新排查"}) + "\n")
    out3, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_t1)
    assert "viking://resources/a.md" in out3["injectSteps"][0]["ephemeralMessage"]

    # Turn 4: step_index rollback (transcript truncated/rewound to step 1) -> resets injected_uris again
    transcript.write_text(
        json.dumps({"step_index": 1, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "回退后排查"}) + "\n",
        encoding="utf-8",
    )
    out4, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_t1)
    assert "viking://resources/a.md" in out4["injectSteps"][0]["ephemeralMessage"]


# --- A4: Layer-3 score_threshold, explicit recall override, Fail-Open, Rank-2 ratio ---

def test_a4_score_threshold_default_override_failopen_and_rank2(tmp_path):
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    conv_dir = tmp_path / "brain" / "conv-a4" / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    transcript = conv_dir / "transcript.jsonl"

    # 1. Default threshold 0.45 + Rank-2 relative drop (0.60 < 0.80 * 0.85 = 0.68)
    transcript.write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "部署网格化后端"}) + "\n",
        encoding="utf-8",
    )
    items = [
        {"uri": "viking://resources/top1.md", "score": 0.80, "abstract": "Top 1"},
        {"uri": "viking://resources/weak2.md", "score": 0.60, "abstract": "Weak Rank 2"},
        {"uri": "viking://resources/good2.md", "score": 0.72, "abstract": "Good Rank 2"},
    ]
    out1, reqs1, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items)
    sent_body1 = json.loads(reqs1[0][0].data.decode("utf-8"))
    assert sent_body1["score_threshold"] == 0.45
    msg1 = out1["injectSteps"][0]["ephemeralMessage"]
    assert "top1.md" in msg1
    assert "weak2.md" not in msg1
    assert "good2.md" in msg1

    # 2. Explicit recall keyword ('SOP') overrides threshold to 0.25
    with open(transcript, "a", encoding="utf-8") as f:
        f.write(json.dumps({"step_index": 2, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "查一下部署 SOP"}) + "\n")
    items_low = [{"uri": "viking://resources/sop_doc.md", "score": 0.30, "abstract": "SOP Doc"}]
    out2, reqs2, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_low)
    sent_body2 = json.loads(reqs2[0][0].data.decode("utf-8"))
    assert sent_body2["score_threshold"] == 0.25
    assert "sop_doc.md" in out2["injectSteps"][0]["ephemeralMessage"]

    # 3. Client-side Fail-Open when score is None
    with open(transcript, "a", encoding="utf-8") as f:
        f.write(json.dumps({"step_index": 4, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "查询未知分数文档"}) + "\n")
    items_none = [{"uri": "viking://resources/no_score.md", "score": None, "abstract": "No Score"}]
    out3, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=items_none)
    assert "no_score.md" in out3["injectSteps"][0]["ephemeralMessage"]


# --- A5: setup.py orphan pruning, key-level config merge, --inspect --json ---

def test_a5_setup_install_prunes_orphans_merges_config_and_inspect_json(tmp_path):
    target_dir = tmp_path / "installed-plugin"
    target_dir.mkdir()

    # Seed legacy root orphans
    for orphan in plugin_setup.STALE_ROOT_FILES:
        (target_dir / orphan).write_text("# legacy orphan", encoding="utf-8")

    # Seed existing machine-local config.json (must NOT be clobbered!)
    secret_key = "dummy-local-preserve-value-999999"
    existing_cfg = {
        "api_url": "https://custom.vk.example",
        "api_key": secret_key,
        "verified_user": "antigravity@custom3070",
        "actor_peer": "antigravity@RTX3070",
        "custom_local_opt": True,
    }
    (target_dir / "config.json").write_text(json.dumps(existing_cfg), encoding="utf-8")

    # Even when backend /health returns generic 'default', existing verified_user must NEVER be clobbered
    with mock.patch.object(plugin_setup, "verify_connection", return_value=(True, "default", 12.0, "")):
        plugin_setup.install_plugin(
            target_dir,
            api="http://127.0.0.1:1933",
            key="",
            actor_peer="",
        )

    # 1. Orphans pruned
    for orphan in plugin_setup.STALE_ROOT_FILES:
        assert not (target_dir / orphan).exists()

    # 2. Key-level merge preserved all existing fields and added score_threshold=0.45
    merged_cfg = json.loads((target_dir / "config.json").read_text(encoding="utf-8"))
    assert merged_cfg["api_url"] == "https://custom.vk.example"
    assert merged_cfg["api_key"] == secret_key
    assert merged_cfg["actor_peer"] == "antigravity@RTX3070"
    assert merged_cfg["verified_user"] == "antigravity@custom3070"
    assert merged_cfg["custom_local_opt"] is True
    assert merged_cfg["score_threshold"] == 0.45

    # 3. --inspect --json outputs required keys and NEVER leaks api_key
    res = subprocess.run(
        [sys.executable, str(PLUGIN_DIR / "setup.py"), "--inspect", "--json", "--target", str(target_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=5.0,
    )
    assert res.returncode == 0
    assert secret_key not in res.stdout
    assert "api_key" not in res.stdout
    report = json.loads(res.stdout)
    expected_version = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))["version"]
    assert report["plugin_version"] == expected_version
    assert report["root_orphans"] == []
    assert "hooks/ov_pre_invocation.py" in report["hooks_sha256"]
    assert "scripts/session_split.py" in report["hooks_sha256"]
    assert "score_threshold" in report["config_keys"]


# --- D1 & D2: Stop hook <=50ms, PID lock, split_advisory write & consume ---

def test_d2_stop_hook_under_50ms_and_zero_network(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text('{"step_index": 0}\n', encoding="utf-8")
    fake_stdout = io.BytesIO()
    fake_stdout_wrapper = mock.Mock()
    fake_stdout_wrapper.buffer = fake_stdout

    with mock.patch.object(subprocess, "Popen") as mock_popen, \
         mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"transcriptPath": str(transcript), "cwd": str(tmp_path)}) + "\n")), \
         mock.patch.object(sys, "stdout", fake_stdout_wrapper):
        t0 = time.perf_counter()
        stop_hook.main()
        elapsed_ms = (time.perf_counter() - t0) * 1000

    assert elapsed_ms <= 50.0
    assert mock_popen.call_count == 1
    assert json.loads(fake_stdout.getvalue().decode("utf-8")) == {}
    # Verify stop hook module does not even import urllib
    assert "urllib" not in vars(stop_hook)


def test_d2_miner_pid_lock_exclusion_and_stale_reclaim(tmp_path):
    lock_file = tmp_path / ".state" / "miner_abc.lock"
    assert acquire_pid_lock(lock_file, stale_seconds=60.0) is True
    # Active lock blocks second acquirer
    assert acquire_pid_lock(lock_file, stale_seconds=60.0) is False

    # Backdate mtime to >60s -> stale lock reclaimed
    stale_ts = time.time() - 120.0
    os.utime(lock_file, (stale_ts, stale_ts))
    assert acquire_pid_lock(lock_file, stale_seconds=60.0) is True
    release_pid_lock(lock_file)
    assert not lock_file.exists()


def test_d1_d2_split_advisory_written_by_miner_and_consumed_once_by_pre_hook(tmp_path):
    plugin_dir = tmp_path / "plugin"
    state_dir = plugin_dir / ".state"
    state_dir.mkdir(parents=True)
    conv_id = "conv-d1-advisory"
    conv_dir = tmp_path / "brain" / conv_id / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    transcript = conv_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "继续推进项目"}) + "\n",
        encoding="utf-8",
    )

    # Normal 305-step session should NOT trigger advisory under 1500-step default
    assert miner.maybe_write_split_advisory(state_dir, conv_id, transcript, step_count=305) is None

    advisory_path = miner.maybe_write_split_advisory(state_dir, conv_id, transcript, step_count=1505)
    assert advisory_path is not None and advisory_path.exists()
    advisory_data = json.loads(advisory_path.read_text(encoding="utf-8"))
    assert advisory_data["shown"] is False

    # PreInvocation consumes advisory once and marks shown=True
    out1, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=[])
    assert "会话体积预警" in out1["injectSteps"][0]["ephemeralMessage"]
    assert json.loads(advisory_path.read_text(encoding="utf-8"))["shown"] is True

    # Miner re-run does NOT reset shown=True back to False
    assert miner.maybe_write_split_advisory(state_dir, conv_id, transcript, step_count=1510) is None
    assert json.loads(advisory_path.read_text(encoding="utf-8"))["shown"] is True

    # Next PreInvocation does NOT re-show advisory
    out2, _, _ = _run_pre_hook(plugin_dir, {"transcriptPath": str(transcript)}, search_items=[])
    assert out2 == {}

    # Explicit env switch disables advisory even above threshold
    with mock.patch.dict(os.environ, {"OPENVIKING_SPLIT_ADVISORY_ENABLED": "0"}):
        assert miner.maybe_write_split_advisory(state_dir, "conv-disabled", transcript, step_count=5000) is None


# --- D3 & D4: session_split.py 4-way circuit breakers & graceful fallback ---

def test_d3_session_split_blocks_subagent_parent_conversation(tmp_path):
    def _fake_api(method, body, **kwargs):
        assert method == "GetConversation"
        return {"metadata": {"parentConversationId": "root-conv-1", "tags": []}}

    res = session_split.execute_session_split(
        source_conv_id="child-conv-1",
        cwd=str(tmp_path),
        steps_override=120,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok"},
        state_dir=tmp_path / ".state",
        api_caller=_fake_api,
    )
    assert res["ok"] is False
    assert res["breaker"] == "parent_conversation_blocked"


def test_d3_session_split_idle_create_ledger_idempotency_and_caps(tmp_path):
    state_dir = tmp_path / ".state"
    api_calls = []

    def _fake_api(method, body, **kwargs):
        api_calls.append((method, body))
        if method == "GetConversation":
            return {"metadata": {"parentConversationId": "", "projectId": "proj-1", "tags": []}, "annotations": {"tags": ["work"]}}
        if method == "CreateConversation":
            return {"conversation": {"id": "succ-conv-1"}}
        if method == "UpdateConversation":
            return {"conversation": {"id": body["conversationId"]}}
        raise AssertionError(method)

    # 1. Steps < 50 blocked
    res_low = session_split.execute_session_split(
        source_conv_id="src-1",
        cwd=str(tmp_path),
        steps_override=20,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok", "ANTIGRAVITY_PROJECT_ID": "proj-1"},
        state_dir=state_dir,
        now_ts=10000.0,
        api_caller=_fake_api,
    )
    assert res_low["ok"] is False and res_low["breaker"] == "insufficient_steps"

    # 2. Valid top-level split -> idle creation (NO prompt), tags source 'handed-over'
    api_calls.clear()
    res_ok = session_split.execute_session_split(
        source_conv_id="src-1",
        mission="Complete Kit 1",
        cwd=str(tmp_path),
        steps_override=120,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok", "ANTIGRAVITY_PROJECT_ID": "proj-1"},
        state_dir=state_dir,
        now_ts=10000.0,
        api_caller=_fake_api,
    )
    assert res_ok["ok"] is True
    assert res_ok["status"] == "created"
    assert res_ok["idle"] is True
    assert res_ok["tagged_source"] is True

    create_payload = [b for m, b in api_calls if m == "CreateConversation"][0]
    assert "prompt" not in create_payload
    assert create_payload["projectId"] == "proj-1"
    assert "handover-gen-1" in create_payload["tags"]

    update_payload = [b for m, b in api_calls if m == "UpdateConversation"][0]
    assert "handed-over" in update_payload["annotations"]["tags"]
    assert "work" in update_payload["annotations"]["tags"]

    # 3. Second split on same source_conv_id -> blocked by idempotent ledger
    res_dup = session_split.execute_session_split(
        source_conv_id="src-1",
        cwd=str(tmp_path),
        steps_override=120,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok"},
        state_dir=state_dir,
        now_ts=10500.0,
        api_caller=_fake_api,
    )
    assert res_dup["ok"] is False and res_dup["breaker"] == "already_split"

    # 4. Different source within 300s cooldown -> blocked
    res_cool = session_split.execute_session_split(
        source_conv_id="src-2",
        cwd=str(tmp_path),
        steps_override=120,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok"},
        state_dir=state_dir,
        now_ts=10100.0,
        api_caller=_fake_api,
    )
    assert res_cool["ok"] is False and res_cool["breaker"] == "cooldown_active"

    # 5. Generation cap N>=5 blocked
    def _gen4_api(method, body, **kwargs):
        return {"metadata": {"parentConversationId": "", "tags": ["handover-gen-4"]}, "annotations": {"tags": []}}

    res_gen = session_split.execute_session_split(
        source_conv_id="src-gen4",
        cwd=str(tmp_path),
        steps_override=120,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok"},
        state_dir=state_dir,
        now_ts=11000.0,
        api_caller=_gen4_api,
    )
    assert res_gen["ok"] is False and res_gen["breaker"] == "generation_cap_exceeded"


def test_d4_dirty_git_blocks_archive_unless_snapshot_dirty(tmp_path):
    dirty_snap = {
        "is_git_repo": True,
        "is_dirty": True,
        "branch": "main",
        "head": "abc1234",
        "status_lines": [" M hooks/ov_pre_invocation.py"],
        "diff_stat": " hooks/ov_pre_invocation.py | 12 ++++++",
    }

    with mock.patch.object(session_split, "collect_git_snapshot", return_value=dirty_snap):
        res_blocked = session_split.execute_session_split(
            source_conv_id="src-dirty",
            cwd=str(tmp_path),
            archive_source=True,
            snapshot_dirty=False,
            env={},
            state_dir=tmp_path / ".state",
        )
        assert res_blocked["ok"] is False
        assert res_blocked["breaker"] == "dirty_tree_blocks_archive"

        # With --snapshot-dirty and missing env vars -> graceful fallback with dirty snapshot embedded
        res_snap = session_split.execute_session_split(
            source_conv_id="src-dirty",
            cwd=str(tmp_path),
            archive_source=True,
            snapshot_dirty=True,
            env={},
            state_dir=tmp_path / ".state",
        )
        assert res_snap["ok"] is True
        assert res_snap["status"] == "fallback"
        assert "hooks/ov_pre_invocation.py" in res_snap["handover_brief"]


def test_d1_session_split_graceful_fallback_on_403(tmp_path):
    def _api_403(method, body, **kwargs):
        raise session_split.ConversationAPIError("HTTP 403 Forbidden", status_code=403, fallback_eligible=True)

    res = session_split.execute_session_split(
        source_conv_id="src-403",
        mission="Test 403 fallback",
        cwd=str(tmp_path),
        steps_override=100,
        env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999", "ANTIGRAVITY_CSRF_TOKEN": "tok"},
        state_dir=tmp_path / ".state",
        api_caller=_api_403,
    )
    assert res["ok"] is True
    assert res["status"] == "fallback"
    assert res["reason"] == "api_error_403"
    assert "Handover Brief" in res["handover_brief"]
