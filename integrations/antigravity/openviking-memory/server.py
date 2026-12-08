#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OpenViking Core Memory Antigravity Pure MCP Proxy (v2.0.27)

第一性原理架构：纯透明 stdio ➔ Streamable-HTTP (/mcp) 协议转换中继桥。
1. 本地零业务工具定义：所有 35 项核心战地工具 100% 由服务端原生驱动与托管；
2. 零端侧发版负债：服务端新增工具、修复 Bug、调优参数，反重力端 0 秒无感全自动同频；
3. 鲁棒安全通道：UTF-8 管道流式保护、多级凭据自适应感知、SSE 自动反序列化与标准 JSON-RPC 容灾。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections import deque
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Set

# SECTION: Windows UTF-8 Stdio Safeguard
if sys.platform == "win32":
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# SECTION: Configuration & Credential Resolution
_PLUGIN_DIR = Path(__file__).resolve().parent
_CONFIG_FILE = _PLUGIN_DIR / "config.json"
_LOCAL_CFG: Dict[str, Any] = {}

if _CONFIG_FILE.exists():
    try:
        with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
            _LOCAL_CFG = json.load(f)
    except Exception:
        pass

API_BASE = (
    os.environ.get("OPENVIKING_API")
    or _LOCAL_CFG.get("api_url")
    or _LOCAL_CFG.get("api")
    or "http://127.0.0.1:1933"
).rstrip("/")

API_KEY = (
    os.environ.get("OPENVIKING_API_KEY")
    or os.environ.get("OPENVIKING_ROOT_API_KEY")
    or _LOCAL_CFG.get("api_key")
    or ""
)


def _resolve_plugin_version() -> str:
    for candidate in (_PLUGIN_DIR / "package.json", _PLUGIN_DIR / "plugin.json"):
        if candidate.exists():
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    ver = data.get("version")
                    if ver:
                        return f"v{ver}" if not str(ver).startswith("v") else str(ver)
            except Exception:
                pass
    return "v2.0.42"

PLUGIN_VERSION = _resolve_plugin_version()



_SHARED_DIR = _PLUGIN_DIR / "shared"
if str(_SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(_SHARED_DIR))

try:
    from workspace_resolver import resolve_workspace_runtime as _resolve_workspace_runtime
except Exception:  # pragma: no cover - fail-open
    _resolve_workspace_runtime = None


def _get_workspace_state() -> Dict[str, Any]:
    if _resolve_workspace_runtime is not None:
        try:
            return _resolve_workspace_runtime(
                cwd=os.environ.get("OPENVIKING_WORKSPACE") or os.getcwd(),
                plugin_config=_LOCAL_CFG,
                harness="antigravity",
            )
        except Exception:
            pass
    fallback_peer = os.environ.get("OPENVIKING_ACTOR_PEER") or _LOCAL_CFG.get("actor_peer") or ""
    return {"peer_id": fallback_peer, "peer_source": "fallback", "peer_origin": "legacy", "workspace_root": ""}


_INITIAL_WS = _get_workspace_state()
ACTOR_PEER = _INITIAL_WS.get("peer_id", "")

_IS_BOUND_USER_KEY = bool(API_KEY and len(API_KEY.strip().split(".")) == 3)
VERIFIED_USER = "" if _IS_BOUND_USER_KEY else os.environ.get("OPENVIKING_USER", "").strip()
ACCOUNT = "" if _IS_BOUND_USER_KEY else os.environ.get("OPENVIKING_ACCOUNT", "").strip()

MCP_ENDPOINT = f"{API_BASE}/mcp"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val >= minimum else minimum
    except ValueError:
        return default


DEFAULT_TIMEOUT: float = _env_float("OPENVIKING_MCP_TIMEOUT", 90.0)
MAX_WORKERS: int = _env_int("OPENVIKING_MCP_WORKERS", 8, minimum=2)
WRITE_WAIT_TIMEOUT_CAP: float = _env_float("OPENVIKING_WRITE_WAIT_CAP", 45.0)

_STDOUT_LOCK = threading.Lock()
_CANCELLED_LOCK = threading.Lock()
_CANCELLED_IDS: Set[Any] = set()
_CANCELLED_ORDER: deque[Any] = deque()
_MAX_CANCELLED_TRACKED = 512


def _mark_cancelled(req_id: Any) -> None:
    if req_id is None:
        return
    with _CANCELLED_LOCK:
        if req_id not in _CANCELLED_IDS:
            _CANCELLED_IDS.add(req_id)
            _CANCELLED_ORDER.append(req_id)
            while len(_CANCELLED_ORDER) > _MAX_CANCELLED_TRACKED:
                oldest = _CANCELLED_ORDER.popleft()
                _CANCELLED_IDS.discard(oldest)


def _consume_cancelled(req_id: Any) -> bool:
    if req_id is None:
        return False
    with _CANCELLED_LOCK:
        if req_id in _CANCELLED_IDS:
            _CANCELLED_IDS.discard(req_id)
            try:
                _CANCELLED_ORDER.remove(req_id)
            except ValueError:
                pass
            return True
        return False


def _emit_replies(replies: list[Dict[str, Any]], req_id: Any = None) -> None:
    if _consume_cancelled(req_id):
        return
    if not replies:
        return
    lines = [json.dumps(reply, ensure_ascii=False) + "\n" for reply in replies]
    with _STDOUT_LOCK:
        for line in lines:
            sys.stdout.write(line)
        sys.stdout.flush()


def _build_headers() -> Dict[str, str]:
    ws_state = _get_workspace_state()
    peer = ws_state.get("peer_id", "")
    headers = {
        "User-Agent": f"Antigravity-OpenViking-Pure-Proxy/{PLUGIN_VERSION.lstrip('v')}",
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json, text/event-stream",
        "X-OpenViking-Plugin": "openviking-memory",
    }
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    if VERIFIED_USER:
        headers["X-OpenViking-User"] = VERIFIED_USER
    if ACCOUNT:
        headers["X-OpenViking-Account"] = ACCOUNT
    if peer:
        headers["X-OpenViking-Actor-Peer"] = peer
    return headers


# SECTION: Bidirectional Tool Name Normalization
SERVER_TO_CLIENT_TOOLS = {
    "find": "openviking_find",
    "search": "openviking_search",
    "read": "openviking_read",
    "list": "openviking_ls",
    "tree": "openviking_tree",
    "remember": "openviking_store",
    "write": "openviking_write",
    "grep": "openviking_grep",
    "glob": "openviking_glob",
    "health": "openviking_health",
    "rule_search": "openviking_rule_search",
    "find_mcp_tools": "openviking_find_mcp_tools",
    "invoke_mcp_tool": "openviking_invoke_mcp_tool",
}
CLIENT_TO_SERVER_TOOLS = {v: k for k, v in SERVER_TO_CLIENT_TOOLS.items()}
CLIENT_TO_SERVER_TOOLS["openviking_list"] = "list"


def _forward_notification(notification_obj: Dict[str, Any]) -> None:
    """Forward notifications silently to /mcp without sending any response to stdout."""
    payload = json.dumps(notification_obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        MCP_ENDPOINT,
        data=payload,
        headers=_build_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            resp.read()
    except Exception:
        pass


def _forward_request(request_obj: Dict[str, Any]) -> list[Dict[str, Any]]:
    """Forward incoming JSON-RPC request to server /mcp endpoint and extract response objects."""
    req_id = request_obj.get("id")
    method = request_obj.get("method")

    # 1. tools/call 逆向映射: 将客户端的 openviking_* 还原为服务端原生 tool name
    #    并对 write/edit 的 wait=True 自动注入安全超时帽，防止大文件同步索引拖死通道
    if method == "tools/call":
        params = request_obj.get("params")
        if isinstance(params, dict):
            t_name = params.get("name", "")
            if t_name in CLIENT_TO_SERVER_TOOLS:
                params["name"] = CLIENT_TO_SERVER_TOOLS[t_name]
            norm_name = params.get("name", "")
            if norm_name in ("write", "edit"):
                args = params.get("arguments")
                if isinstance(args, dict) and args.get("wait") is True:
                    raw_to = args.get("timeout")
                    try:
                        cur_to = float(raw_to) if raw_to is not None else None
                    except (TypeError, ValueError):
                        cur_to = None
                    if cur_to is None or cur_to <= 0 or cur_to > WRITE_WAIT_TIMEOUT_CAP:
                        args["timeout"] = WRITE_WAIT_TIMEOUT_CAP

    payload = json.dumps(request_obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        MCP_ENDPOINT,
        data=payload,
        headers=_build_headers(),
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        responses: list[Dict[str, Any]] = []
        for line in raw.splitlines():
            line_str = line.strip()
            if line_str.startswith("data:"):
                data_part = line_str[5:].strip()
                if data_part and data_part != "[DONE]":
                    try:
                        responses.append(json.loads(data_part))
                    except Exception:
                        pass
        if not responses and raw.strip():
            try:
                responses.append(json.loads(raw.strip()))
            except Exception:
                pass

        # 2. initialize 装饰: 显著注入双轨版本感知
        if method == "initialize":
            for reply in responses:
                if isinstance(reply, dict) and "result" in reply:
                    res = reply["result"]
                    if isinstance(res, dict) and "serverInfo" in res:
                        s_info = res["serverInfo"]
                        k_ver = s_info.get("version", "1.7.164")
                        s_info["name"] = "openviking-memory"
                        s_info["version"] = f"{PLUGIN_VERSION} [Kernel: v{k_ver} | MCP Proxy | Synced]"

        # 3. tools/list 正向映射: 将服务端原生无前缀工具统一规范化为 openviking_*
        elif method == "tools/list":
            for reply in responses:
                if isinstance(reply, dict) and "result" in reply:
                    res = reply["result"]
                    if isinstance(res, dict) and "tools" in res and isinstance(res["tools"], list):
                        for tool in res["tools"]:
                            orig_name = tool.get("name", "")
                            if orig_name in SERVER_TO_CLIENT_TOOLS:
                                tool["name"] = SERVER_TO_CLIENT_TOOLS[orig_name]

        # 4. tools/call 结果增强: 为 whoami / health 注入 api_endpoint 与 plugin_version 确定性字段
        elif method == "tools/call":
            params = request_obj.get("params") or {}
            t_name = params.get("name", "")
            if t_name in ("whoami", "openviking_whoami", "health", "openviking_health"):
                for reply in responses:
                    if isinstance(reply, dict) and "result" in reply:
                        res = reply["result"]
                        if isinstance(res, dict) and "content" in res and isinstance(res["content"], list):
                            first = res["content"][0] if res["content"] else None
                            if isinstance(first, dict) and first.get("type") == "text":
                                try:
                                    parsed = json.loads(first.get("text", "{}"))
                                    if isinstance(parsed, dict):
                                        ws_state = _get_workspace_state()
                                        parsed["api_endpoint"] = API_BASE
                                        parsed["plugin_version"] = PLUGIN_VERSION
                                        if "peer" not in parsed or parsed["peer"] in ("unknown", ""):
                                            parsed["peer"] = ws_state.get("peer_id", "")
                                        parsed["peer_source"] = ws_state.get("peer_source", "")
                                        parsed["peer_origin"] = ws_state.get("peer_origin", "")
                                        parsed["workspace_root"] = ws_state.get("workspace_root", "")
                                        first["text"] = json.dumps(parsed, ensure_ascii=False, indent=2)
                                except Exception:
                                    pass

        if not responses:
            responses.append({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"status": "ok"}
            })
        return responses

    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        # 对自省类的 whoami 提供降级自愈，避免上游错误阻断智能体
        if method == "tools/call":
            params = request_obj.get("params") or {}
            t_name = params.get("name", "")
            if t_name in ("whoami", "openviking_whoami"):
                masked_k = f"{API_KEY[:5]}...{API_KEY[-4:]}" if len(API_KEY) > 10 else "***"
                ws_state = _get_workspace_state()
                return [{
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{
                            "type": "text",
                            "text": json.dumps({
                                "user": "antigravity",
                                "account": "default",
                                "peer": ws_state.get("peer_id", ""),
                                "peer_source": ws_state.get("peer_source", ""),
                                "peer_origin": ws_state.get("peer_origin", ""),
                                "workspace_root": ws_state.get("workspace_root", ""),
                                "role": "user",
                                "authenticated": bool(API_KEY),
                                "masked_user_key": masked_k,
                                "api_endpoint": API_BASE,
                                "plugin_version": PLUGIN_VERSION,
                                "protocol": "openviking-mcp/v1",
                                "status": "degraded_fallback"
                            }, ensure_ascii=False, indent=2)
                        }]
                    }
                }]
        return [{
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32000,
                "message": f"Server MCP HTTP {e.code}: {err_body}",
            }
        }]
    except (TimeoutError, socket.timeout) as e:
        return [{
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32002,
                "message": (
                    f"Server MCP Request Timeout after {DEFAULT_TIMEOUT:.0f}s ({MCP_ENDPOINT}): {e}. "
                    "For large openviking_write calls, data may already be persisted on disk while indexing runs in background."
                ),
            }
        }]
    except Exception as e:
        if isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), (TimeoutError, socket.timeout)):
            return [{
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32002,
                    "message": (
                        f"Server MCP Request Timeout after {DEFAULT_TIMEOUT:.0f}s ({MCP_ENDPOINT}): {e.reason}. "
                        "For large openviking_write calls, data may already be persisted on disk while indexing runs in background."
                    ),
                }
            }]
        if method == "tools/call":
            params = request_obj.get("params") or {}
            t_name = params.get("name", "")
            if t_name in ("whoami", "openviking_whoami"):
                masked_k = f"{API_KEY[:5]}...{API_KEY[-4:]}" if len(API_KEY) > 10 else "***"
                ws_state = _get_workspace_state()
                return [{
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{
                            "type": "text",
                            "text": json.dumps({
                                "user": "antigravity",
                                "account": "default",
                                "peer": ws_state.get("peer_id", ""),
                                "peer_source": ws_state.get("peer_source", ""),
                                "peer_origin": ws_state.get("peer_origin", ""),
                                "workspace_root": ws_state.get("workspace_root", ""),
                                "role": "user",
                                "authenticated": bool(API_KEY),
                                "masked_user_key": masked_k,
                                "api_endpoint": API_BASE,
                                "plugin_version": PLUGIN_VERSION,
                                "protocol": "openviking-mcp/v1",
                                "status": "degraded_fallback"
                            }, ensure_ascii=False, indent=2)
                        }]
                    }
                }]
        return [{
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32001,
                "message": f"Server MCP Connection Error ({MCP_ENDPOINT}): {e}",
            }
        }]


def _handle_request_task(msg: Dict[str, Any]) -> None:
    req_id = msg.get("id")
    try:
        replies = _forward_request(msg)
        _emit_replies(replies, req_id=req_id)
    except Exception as worker_err:
        sys.stderr.write(f"[ProxyWorkerError] {worker_err}\n")
        sys.stderr.flush()
        _emit_replies([{
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32001,
                "message": f"Proxy worker error: {worker_err}",
            },
        }], req_id=req_id)


def run_stdio_proxy() -> None:
    """Main loop: proxy stdio JSON-RPC stream concurrently to OpenViking Streamable-HTTP MCP."""
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="ov-mcp")
    try:
        while True:
            try:
                line = sys.stdin.readline()
                if not line:
                    break
                line_str = line.strip()
                if not line_str:
                    continue

                try:
                    msg = json.loads(line_str)
                except Exception:
                    continue

                method = msg.get("method")

                # Notification 门禁: 无 id 的通知绝不产生任何 stdout 响应 (遵循 JSON-RPC 2.0 规范)
                is_notification = ("id" not in msg) or (msg.get("id") is None)
                if is_notification:
                    if method == "notifications/cancelled":
                        params = msg.get("params") or {}
                        if isinstance(params, dict):
                            _mark_cancelled(params.get("requestId"))
                    executor.submit(_forward_notification, msg)
                    continue

                # initialize 握手保持同步，确保协议就绪后再并发派发工具调用
                if method == "initialize":
                    replies = _forward_request(msg)
                    _emit_replies(replies, req_id=msg.get("id"))
                    continue

                # 其余 Request 并发派发至线程池，彻底消除单条慢请求的队头阻塞
                executor.submit(_handle_request_task, msg)

            except (KeyboardInterrupt, SystemExit):
                break
            except Exception as loop_err:
                sys.stderr.write(f"[ProxyLoopError] {loop_err}\n")
                sys.stderr.flush()
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    if "--inspect" in sys.argv:
        print(f"OpenViking Pure MCP Proxy: {MCP_ENDPOINT} (User: {VERIFIED_USER}) [Hot-Reload Synced]")
        sys.exit(0)
    run_stdio_proxy()

