# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

import asyncio
import functools
import inspect
from pathlib import Path
from typing import Any, Dict, Optional

from openviking.server.mcp_tools.shared import _mcp_ctx, logger, mcp


_PORTABLE_TYPE_PREFERENCE = ("array", "object", "string", "number", "integer", "boolean")

def _install_aliased_tool_manager(mcp_instance: FastMCP) -> None:
    """为 FastMCP 安装双向透明别名解析器。
    
    1. 彻底消灭 DSH 客户端调用短名 (code_outline) 时的 'Unknown tool: code_outline' 报错；
    2. 允许全名 (openviking_*) 与短名 (*) 相互透明双向寻址；
    3. 支持核心语义同义词映射 (store -> remember, ping -> health, ls -> list 等)。
    """
    tm = mcp_instance._tool_manager
    if getattr(tm, "_aliasing_installed", False):
        return

    orig_get_tool = tm.get_tool

    ALIAS_SYNONYMS = {
        "store": "remember",
        "openviking_store": "remember",
        "list": "ls",
        "openviking_list": "ls",
        "delete_resource": "forget",
        "openviking_delete_resource": "forget",
        "ping": "health",
        "openviking_ping": "health",
        "harness_stats": "openviking_harness_probe",
        "openviking_harness_stats": "openviking_harness_probe",
        "privacy": "openviking_privacy_mask",
        "openviking_privacy": "openviking_privacy_mask",
        "whoami": "openviking_whoami",
        "openviking_whoami": "openviking_whoami",
    }

    def _aliased_get_tool(name: str):
        tool = orig_get_tool(name)
        if tool is not None:
            return tool

        alt = ALIAS_SYNONYMS.get(name)
        if alt:
            tool = orig_get_tool(alt)
            if tool is not None:
                return tool

        if name.startswith("openviking_"):
            short_name = name[len("openviking_"):]
            tool = orig_get_tool(short_name)
            if tool is not None:
                return tool
            alt = ALIAS_SYNONYMS.get(short_name)
            if alt:
                tool = orig_get_tool(alt)
                if tool is not None:
                    return tool

        candidate = f"openviking_{name}"
        tool = orig_get_tool(candidate)
        if tool is not None:
            return tool

        return None

    tm.get_tool = _aliased_get_tool
    tm._aliasing_installed = True

    from openviking.server.mcp_write_telemetry import install_mcp_write_telemetry

    install_mcp_write_telemetry(tm, get_ctx=lambda: _mcp_ctx.get())


def _portable_schema(schema: Any, defs: Optional[Dict[str, Any]] = None) -> Any:
    if not isinstance(schema, dict):
        return schema
    if defs is None:
        defs = schema.get("$defs") or {}
    node = {k: v for k, v in schema.items() if k != "$defs"}

    ref = node.pop("$ref", None)
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        target = defs.get(ref.rsplit("/", 1)[-1])
        if isinstance(target, dict):
            return _portable_schema({**target, **node}, defs)

    any_of = node.pop("anyOf", None)
    if isinstance(any_of, list):
        branches = [
            b
            for b in (_portable_schema(b, defs) for b in any_of)
            if isinstance(b, dict) and b.get("type") != "null"
        ]
        if branches:

            def _rank(branch: Dict[str, Any]) -> int:
                branch_type = branch.get("type")
                if branch_type in _PORTABLE_TYPE_PREFERENCE:
                    return _PORTABLE_TYPE_PREFERENCE.index(branch_type)
                return len(_PORTABLE_TYPE_PREFERENCE)

            node = {**min(branches, key=_rank), **node}
        # A null default contradicts the collapsed non-null type; omission
        # already means "not provided", so drop it.
        if node.get("default", "") is None:
            node.pop("default")

    if isinstance(node.get("properties"), dict):
        node["properties"] = {
            key: _portable_schema(value, defs) for key, value in node["properties"].items()
        }
    for key in ("items", "additionalProperties"):
        if isinstance(node.get(key), dict):
            node[key] = _portable_schema(node[key], defs)

    if "type" not in node:
        if "properties" in node:
            node["type"] = "object"
        elif "items" in node:
            node["type"] = "array"
        else:
            enum_values = node.get("enum") or ([node["const"]] if "const" in node else [])
            sample = enum_values[0] if enum_values else ""
            if isinstance(sample, bool):
                node["type"] = "boolean"
            elif isinstance(sample, int):
                node["type"] = "integer"
            elif isinstance(sample, float):
                node["type"] = "number"
            else:
                node["type"] = "string"
    return node


def _register_domain_packages() -> None:
    try:
        from pathlib import Path
        import sys

        repo_root = Path(__file__).resolve().parent.parent.parent
        mcp_ov_dir = repo_root / "mcp-openviking"
        if mcp_ov_dir.is_dir() and str(mcp_ov_dir) not in sys.path:
            sys.path.insert(0, str(mcp_ov_dir))

        from tools.fleet import register_fleet_tools
        from tools.code import register_code_tools
        from tools.skills import register_skills_tools
        from tools.filesystem import register_filesystem_tools
        from tools.system import register_system_tools
        from tools.memory import register_memory_tools
        from tools.sessions import register_sessions_tools
        from tools.observability import register_observability_tools

        existing = {t.name for t in mcp._tool_manager.list_tools()}
        # 🛡️ 战地原生优先保护：绝对禁止用外部阻塞 HTTP / CLI 桥接函数覆盖我们内部的高性能原生异步工具
        NATIVE_PROTECTED_TOOLS = {
            "openviking_code_outline", "code_outline",
            "openviking_code_search", "code_search",
            "openviking_code_expand", "code_expand",
            "openviking_diff", "diff",
            "openviking_smart_read", "smart_read",
            "openviking_skills", "skills",
            "openviking_link", "link",
            "openviking_get_relations", "get_relations",
            "openviking_unlink", "unlink",
            "openviking_tag", "tag",
            "openviking_find", "find",
            "openviking_search", "search",
            "openviking_read", "read",
            "openviking_write", "write",
            "openviking_remember", "remember",
            "openviking_list", "list",
            "openviking_ls", "ls",
            "openviking_tree", "tree",
            "openviking_grep", "grep",
            "openviking_glob", "glob",
            "openviking_health", "health",
            "openviking_forget", "forget",
            "openviking_content_reduce", "content_reduce",
            "openviking_record_evolution_lesson", "record_evolution_lesson",
        }
        existing.update(NATIVE_PROTECTED_TOOLS)

        def _dec_factory():
            def _dec(fn):
                name = fn.__name__
                if name not in existing and name.replace("openviking_", "") not in existing:
                    try:
                        target_fn = fn
                        if not inspect.iscoroutinefunction(fn):
                            @functools.wraps(fn)
                            async def _thread_offloaded(*args, _orig=fn, **kwargs):
                                return await asyncio.to_thread(_orig, *args, **kwargs)
                            _thread_offloaded.__signature__ = inspect.signature(fn)
                            target_fn = _thread_offloaded
                        mcp.tool(name=name)(target_fn)
                        existing.add(name)
                    except Exception as e:
                        logger.debug(f"Failed to register domain tool {name}: {e}")
                return fn
            return _dec

        d = _dec_factory
        register_fleet_tools(mcp, d)
        register_code_tools(mcp, d)
        register_skills_tools(mcp, d)
        register_filesystem_tools(mcp, d)
        register_system_tools(mcp, d)
        register_memory_tools(mcp, d)
        register_sessions_tools(mcp, d)
        register_observability_tools(mcp, d)
    except Exception as exc:
        logger.warning(f"Domain packages registration notice: {exc}")


def _apply_portable_schemas() -> None:
    for tool in mcp._tool_manager.list_tools():
        tool.parameters = _portable_schema(tool.parameters)
