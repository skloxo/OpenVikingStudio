#!/usr/bin/env python3
# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
OpenViking Antigravity Plugin PreInvocation Hook (v2.0.11)
自包含钩子：从插件本地 config.json 读取凭据，
具备云端用户中心 (User Cockpit) 动态权限与 Hook 开关智能感知：
若在用户中心关闭了本 Hook 或对应插件，本地毫秒级短路，严格尊重云端管控。
"""

import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path


def load_plugin_config():
    plugin_dir = Path(__file__).resolve().parent.parent
    config_file = plugin_dir / "config.json"
    api = os.environ.get("OPENVIKING_API", "").strip()
    key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    if config_file.exists():
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if not api:
                    api = data.get("api_url", "").strip()
                if not key:
                    key = data.get("api_key", "").strip()
        except Exception:
            pass
    api = api or "http://127.0.0.1:1933"
    return api.rstrip("/"), key, plugin_dir


def is_hook_enabled_in_cloud(api: str, key: str, plugin_dir: Path) -> bool:
    """带 60s TTL 单调时钟缓存，动态感知云端用户中心是否开启了 ov_pre_invocation"""
    cache_file = plugin_dir / ".caps_cache.json"
    now = time.time()
    
    # 1. 尝试读本地快照缓存 (TTL 60s)
    if cache_file.exists():
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
                if now - cached.get("timestamp", 0) < 60:
                    return cached.get("enabled", True)
        except Exception:
            pass

    # 2. 缓存过期时向云端快速拉取 (限时 1.2s，失败降级默认 True)
    try:
        url = f"{api}/api/v1/system/client-capabilities?plugin_id=openviking-memory"
        headers = {
            "User-Agent": "Antigravity-OpenViking-Plugin/2.0.40",
            "X-OpenViking-Plugin": "openviking-memory",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            hooks = data.get("hooks", [])
            is_enabled = True
            hooks_state = {}
            for h in hooks:
                hid = h.get("id")
                if hid:
                    hooks_state[hid] = bool(h.get("enabled", True))
                if hid == "ov_pre_invocation":
                    is_enabled = bool(h.get("enabled", True))
            
            # 写入轻量快照
            try:
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump({"timestamp": now, "enabled": is_enabled, "hooks_state": hooks_state}, f)
            except Exception:
                pass
            return is_enabled
    except Exception:
        # 网络抖动平滑降级，不阻断
        return True


def extract_hook_context():
    query = ""
    hook_cwd = ""
    stdin_payload = {}
    try:
        if not sys.stdin.isatty():
            line = sys.stdin.readline()
            if line and line.strip():
                data = json.loads(line.strip())
                if isinstance(data, dict):
                    stdin_payload = data
                hook_cwd = str(
                    data.get("cwd") or data.get("workspacePath") or data.get("workspace_path") or ""
                ).strip()
                raw_tp = data.get("transcriptPath") or data.get("transcript_path")
                if raw_tp:
                    shared_dir = Path(__file__).resolve().parent.parent / "shared"
                    if str(shared_dir) not in sys.path:
                        sys.path.insert(0, str(shared_dir))
                    try:
                        from antigravity_transcript import resolve_transcript_path
                        transcript_path = str(resolve_transcript_path(raw_tp))
                    except Exception:
                        transcript_path = raw_tp
                else:
                    transcript_path = ""
                if transcript_path and os.path.exists(transcript_path):
                    with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
                        lines = f.readlines()
                        for line_item in reversed(lines[-40:]):
                            try:
                                entry = json.loads(line_item)
                                if not hook_cwd and isinstance(entry.get("cwd"), str):
                                    hook_cwd = entry["cwd"].strip()
                                if entry.get("type") == "USER_INPUT" and entry.get("content"):
                                    query = entry["content"].strip()
                                    break
                            except Exception:
                                pass
    except Exception:
        pass
    if not query and isinstance(stdin_payload.get("lastUserInput"), str):
        query = stdin_payload["lastUserInput"].strip()
    return query, hook_cwd or os.environ.get("OPENVIKING_WORKSPACE", "") or os.getcwd(), stdin_payload


def extract_query_from_stdin():
    query, _, _ = extract_hook_context()
    return query


def emit_json(payload: dict):
    try:
        data = json.dumps(payload, ensure_ascii=False)
        sys.stdout.buffer.write(data.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    except BaseException:
        sys.stdout.buffer.write(b"{}\n")
        sys.stdout.buffer.flush()


def _resolve_workspace_state(plugin_dir: Path, hook_cwd: str) -> dict:
    shared_dir = plugin_dir / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    local_cfg = {}
    cfg_file = plugin_dir / "config.json"
    if cfg_file.exists():
        try:
            local_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        from workspace_resolver import resolve_workspace_runtime
        return resolve_workspace_runtime(cwd=hook_cwd, plugin_config=local_cfg, harness="antigravity")
    except Exception:
        return {"peer_id": "", "peer_scope": "all", "recall_enabled": True}


def clean_query(query: str) -> str:
    """Strip Antigravity/OpenViking XML, metadata, prefetch, and mention wrappers."""
    if not query:
        return ""
    text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", " ", query, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</?USER_REQUEST\b[^>]*>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"【OpenViking 核心记忆预取[^】]*】(?:\s*\n\s*-\s*\[[^\]]+\]:[^\n]*)*", " ", text)
    text = re.sub(r"Comments on artifact URI:[^\n]*", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"@\[[^\]]*\]", " ", text)
    text = re.sub(r"^\s*@[a-zA-Z0-9_-]+\s*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def main():
    api, key, plugin_dir = load_plugin_config()
    
    # 核心：云端用户中心 Hook 开关动态适配
    if not is_hook_enabled_in_cloud(api, key, plugin_dir):
        # 云端管理员关闭了该用户的预取 Hook，本地直接静默退出
        emit_json({})
        return

    query, hook_cwd, stdin_payload = extract_hook_context()
    ws_state = _resolve_workspace_state(plugin_dir, hook_cwd)
    if not ws_state.get("recall_enabled", True):
        emit_json({})
        return
    # 核心：剥离 XML 元数据、预取回显、artifact 注释与 @[Quote] 引用，提取真实提问文本
    target_query = clean_query(query)

    if not target_query or len(target_query) < 2:
        emit_json({})
        return

    try:
        from antigravity_transcript import should_skip_pre_invocation_wakeup
        tp = stdin_payload.get("transcriptPath") or stdin_payload.get("transcript_path")
        if should_skip_pre_invocation_wakeup(stdin_payload, tp, target_query, clean_fn=clean_query):
            emit_json({})
            return
    except Exception:
        pass

    lowered = target_query.lower()
    if lowered in {"ok", "yes", "好", "好的", "收到", "继续", "同意"}:
        emit_json({})
        return

    # 旁路：自检探测与明确的 Slash 快捷指令静默，但绝对不误杀 Linux 绝对路径提问 (如 /var/log)
    bypass_keywords = ("自检", "health", "whoami", "selfcheck", "自查", "ping", "体检")
    known_slash_commands = {
        "/learn", "/goal", "/schedule", "/browser", "/plan", "/compact",
        "/boost", "/teamwork", "/automation", "/clear", "/reset", "/help", "/grill-me"
    }
    first_token = target_query.split()[0].lower() if target_query.split() else ""
    if any(k in lowered for k in bypass_keywords) or first_token in known_slash_commands:
        emit_json({})
        return

    url = f"{api}/api/v1/search/find"
    find_body = {"query": target_query[:300], "limit": 2}
    if ws_state.get("peer_scope") == "actor":
        find_body["peer_scope"] = "actor"
    payload = json.dumps(find_body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Antigravity-OpenViking-Plugin/2.0.45"
    }
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if ws_state.get("peer_id"):
        headers["X-OpenViking-Actor-Peer"] = str(ws_state["peer_id"])

    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1.8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("result", {}).get("resources", [])
            if not items:
                emit_json({})
                return

            lines = [f"【OpenViking 核心记忆预取 ({api})】"]
            for r in items[:2]:
                uri = r.get("uri", "")
                abstract = (r.get("abstract") or "").replace("\n", " ").strip()
                if len(abstract) > 180:
                    abstract = abstract[:180] + "..."
                lines.append(f"- [{uri}]: {abstract}")

            hint = "\n".join(lines)
            # 严格对齐 Antigravity 官方 PreInvocation 注入契约 (injectSteps)
            output = {
                "injectSteps": [
                    {
                        "ephemeralMessage": hint
                    }
                ]
            }
            emit_json(output)
            return
    except Exception:
        pass

    emit_json({})


if __name__ == "__main__":
    # 最高级别物理屏障：任何异常直写 {} 并返回 0，严禁抛出非零退出码或阻塞宿主
    try:
        main()
    except BaseException:
        sys.stdout.buffer.write(b"{}\n")
        sys.stdout.buffer.flush()
    sys.exit(0)
