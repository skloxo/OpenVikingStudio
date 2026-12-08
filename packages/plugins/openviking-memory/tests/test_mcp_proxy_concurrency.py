#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Concurrency, anti-HoL-blocking, timeout cap, and cancellation tests for server.py MCP proxy."""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest


SERVER_PATH = Path(__file__).resolve().parent.parent / "server.py"


def _load_server_module():
    spec = importlib.util.spec_from_file_location("ov_memory_server_test", SERVER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeHTTPResponse:
    def __init__(self, payload: Dict[str, Any]):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _BlockingStdin:
    """Line-by-line controllable stdin so worker threads finish before EOF."""

    def __init__(self, lines: List[str], eof_delay: float = 0.0):
        self._lines = list(lines)
        self._eof_delay = eof_delay

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        if self._eof_delay > 0:
            time.sleep(self._eof_delay)
            self._eof_delay = 0.0
        return ""


class _ThreadSafeCaptureStdout:
    def __init__(self):
        self.lines: List[tuple[float, str]] = []
        self._lock = threading.Lock()
        self._buf = ""

    def write(self, s: str) -> int:
        with self._lock:
            self._buf += s
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    self.lines.append((time.monotonic(), line))
        return len(s)

    def flush(self) -> None:
        pass


def test_no_head_of_line_blocking(monkeypatch):
    mod = _load_server_module()

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        req_id = body.get("id")
        if req_id == 1:
            time.sleep(1.2)
        return _FakeHTTPResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": f"ok-{req_id}"}]},
        })

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    req1 = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "openviking_write", "arguments": {"uri": "viking://resources/a.md", "content": "x"}}}) + "\n"
    req2 = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "openviking_health", "arguments": {}}}) + "\n"

    cap = _ThreadSafeCaptureStdout()
    monkeypatch.setattr(sys, "stdin", _BlockingStdin([req1, req2], eof_delay=1.6))
    monkeypatch.setattr(sys, "stdout", cap)

    t0 = time.monotonic()
    mod.run_stdio_proxy()

    assert len(cap.lines) == 2
    parsed = [(ts - t0, json.loads(line)) for ts, line in cap.lines]
    # Fast request (id=2) MUST complete well before slow request (id=1)
    assert parsed[0][1]["id"] == 2
    assert parsed[0][0] < 0.6
    assert parsed[1][1]["id"] == 1
    assert parsed[1][0] >= 1.1


def test_concurrent_stdout_json_atomicity(monkeypatch):
    mod = _load_server_module()

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        req_id = body.get("id")
        # Stagger reverse delays so threads collide on stdout writes
        time.sleep((16 - int(req_id)) * 0.01)
        return _FakeHTTPResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"ok": req_id, "pad": "x" * 2048},
        })

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    lines = [
        json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "openviking_grep", "arguments": {"pattern": str(i)}}}) + "\n"
        for i in range(1, 17)
    ]
    cap = _ThreadSafeCaptureStdout()
    monkeypatch.setattr(sys, "stdin", _BlockingStdin(lines, eof_delay=0.6))
    monkeypatch.setattr(sys, "stdout", cap)

    mod.run_stdio_proxy()

    assert len(cap.lines) == 16
    ids = {json.loads(line)["id"] for _, line in cap.lines}
    assert ids == set(range(1, 17))


def test_write_wait_timeout_cap_injected(monkeypatch):
    mod = _load_server_module()
    captured_payloads: List[Dict[str, Any]] = []

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        captured_payloads.append(body)
        return _FakeHTTPResponse({"jsonrpc": "2.0", "id": body["id"], "result": {"status": "ok"}})

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    # 1) wait=True without timeout -> auto-capped to WRITE_WAIT_TIMEOUT_CAP
    mod._forward_request({
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "openviking_write",
            "arguments": {"uri": "viking://resources/x.md", "content": "hi", "wait": True},
        },
    })
    assert captured_payloads[-1]["params"]["name"] == "write"
    assert captured_payloads[-1]["params"]["arguments"]["timeout"] == mod.WRITE_WAIT_TIMEOUT_CAP

    # 2) wait=True with timeout=999 -> capped down
    mod._forward_request({
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": "openviking_write",
            "arguments": {"uri": "viking://resources/x.md", "content": "hi", "wait": True, "timeout": 999},
        },
    })
    assert captured_payloads[-1]["params"]["arguments"]["timeout"] == mod.WRITE_WAIT_TIMEOUT_CAP

    # 3) wait=True with smaller explicit timeout=12 -> preserved
    mod._forward_request({
        "jsonrpc": "2.0",
        "id": 12,
        "method": "tools/call",
        "params": {
            "name": "openviking_write",
            "arguments": {"uri": "viking://resources/x.md", "content": "hi", "wait": True, "timeout": 12},
        },
    })
    assert captured_payloads[-1]["params"]["arguments"]["timeout"] == 12


def test_cancelled_notification_suppresses_reply(monkeypatch):
    mod = _load_server_module()

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        if body.get("id") == 99:
            time.sleep(0.3)
        return _FakeHTTPResponse({"jsonrpc": "2.0", "id": body.get("id"), "result": {"ok": True}})

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    req = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "openviking_health", "arguments": {}}}) + "\n"
    cancel = json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 99}}) + "\n"

    cap = _ThreadSafeCaptureStdout()
    monkeypatch.setattr(sys, "stdin", _BlockingStdin([req, cancel], eof_delay=0.5))
    monkeypatch.setattr(sys, "stdout", cap)

    mod.run_stdio_proxy()

    # Cancelled request 99 must not emit any stdout reply
    assert cap.lines == []


def test_socket_timeout_returns_structured_rpc_error(monkeypatch):
    mod = _load_server_module()

    def fake_urlopen(req, timeout=None):
        raise socket.timeout("timed out")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    replies = mod._forward_request({
        "jsonrpc": "2.0",
        "id": 77,
        "method": "tools/call",
        "params": {"name": "openviking_write", "arguments": {"uri": "viking://resources/a.md", "content": "abc"}},
    })
    assert len(replies) == 1
    assert replies[0]["id"] == 77
    assert replies[0]["error"]["code"] == -32002
    assert "Timeout" in replies[0]["error"]["message"]
