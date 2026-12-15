# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS

import json
import time
from typing import Any, Dict

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_context_route(
    content: str,
    default_code_mode: str = "skeleton",
    target_dehydration_rate: float = 0.50,
    enable_skillzip: bool = True,
    preserve_static_header: bool = True,
) -> str:
    """Route, segment and compress hybrid multi-modal context (code, natural language, skills, static rules).

    Dispatches code to TokenShift AST engine, prose to LLMLingua-2 dehydration,
    skills to SkillZip contract compressor, and freezes static rule headers.
    """
    from openviking.service.context_router_engine import ContextRouterEngine
    from openviking.service.context_router_types import ContextRouteRequest

    engine = ContextRouterEngine.get_instance()
    req = ContextRouteRequest(
        content=content,
        default_code_mode=default_code_mode,
        target_dehydration_rate=target_dehydration_rate,
        enable_skillzip=enable_skillzip,
        preserve_static_header=preserve_static_header,
    )
    res = engine.route_and_compress(req)
    seg_lines = []
    for s in res.segments:
        seg_lines.append(
            f"  - [{s.engine.value}] {s.segment_type.value} ({s.original_tokens} -> {s.compressed_tokens} tok, saved {s.tokens_saved})"
        )
    segs_str = "\n".join(seg_lines)
    return (
        f"=== Context Router Compression Report ===\n"
        f"Original Tokens: {res.total_original_tokens} | Compressed Tokens: {res.total_compressed_tokens}\n"
        f"Overall Reduction: {res.overall_reduction_ratio:.1%} | Tokens Saved: {res.total_tokens_saved}\n"
        f"Segment Routing Breakdown:\n{segs_str}\n\n"
        f"=== Compressed Content Output ===\n"
        f"{res.assembled_content}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_agent_sensors(session_id: str = "") -> str:
    """Query 3D performance sensors (Token SNR effective ratio, P@5 Precision, Human Intervention Rate). If session_id provided, returns whitebox breakdown."""
    from openviking.core.agent_sensors import AgentSensorsAggregator

    agg = AgentSensorsAggregator.get_instance()
    if session_id and session_id.strip():
        detail = agg.get_session_detail(session_id.strip())
        if detail:
            return (
                f"=== Agent Sensor Session Detail: {detail['session_id']} ===\n"
                f"Total Tokens: {detail['total_tokens']:,} (Effective: {detail['effective_tokens']:,}, Overhead: {detail['overhead_tokens']:,})\n"
                f"Token SNR: {detail['token_snr']:.1%} [{detail['snr_formula']}] ({detail['snr_status'].upper()})\n"
                f"P@5 Adoption: {detail['p5_precision']:.1%} [{detail['p5_formula']}] ({detail['p5_status'].upper()})\n"
                f"Human Steering: {detail['interventions_count']} intervention(s) ({detail['intervention_status'].upper()})\n"
                f"Recorded At: {detail['timestamp']}"
            )
        return f"Session telemetry '{session_id}' not found in active window."

    m = agg.get_aggregated_metrics()
    return (
        f"=== Agent 3D Performance Sensors Telemetry ===\n"
        f"Sample Count: {m.get('sample_count', 0)}\n"
        f"Token SNR (Effective Payload Ratio): {m.get('avg_token_snr', 0.0):.1%} ({str(m.get('snr_status', 'unknown')).upper()}) [Target: >=65.0%]\n"
        f"P@5 Retrieval Adoption Precision: {m.get('avg_p5_precision', 0.0):.1%} ({str(m.get('p5_status', 'unknown')).upper()}) [Target: >=80.0%]\n"
        f"Human Intervention Rate: {m.get('human_intervention_rate', 0.0):.1%} ({str(m.get('intervention_status', 'unknown')).upper()}) [Limit: <=15.0%]"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_active_notes_get(session_id: str = "default") -> str:
    """Retrieve active goal, working constraints, current milestone state, and discovered facts for a session."""
    from openviking.service.active_notes_history import ActiveNotesHistoryManager

    manager = ActiveNotesHistoryManager.get_instance()
    try:
        norm_sess = session_id.strip() if session_id and session_id.strip() else "default"
        notes = manager.get_or_create_notes(norm_sess)
        stats = manager.get_stats(norm_sess)
        constraints_str = "\n".join(f"  - {c}" for c in notes.working_constraints) if notes.working_constraints else "  (None)"
        facts_str = "\n".join(f"  - {f}" for f in notes.discovered_facts) if notes.discovered_facts else "  (None)"
        return (
            f"=== Active Notes for Session [{notes.session_id}] (v{notes.version}) ===\n"
            f"Active Goal: {notes.active_goal or '(None)'}\n"
            f"Current State: {notes.current_state or '(None)'}\n"
            f"Working Constraints:\n{constraints_str}\n"
            f"Discovered Facts:\n{facts_str}\n\n"
            f"=== Context Token Telemetry ===\n"
            f"Estimated Active Notes Tokens: {notes.estimate_tokens()} tok\n"
            f"Historical Messages in Archive: {stats.get('history_count', 0)} ({stats.get('history_total_tokens', 0)} tok)\n"
            f"Token Saving Ratio: {stats.get('token_saving_ratio', 0.0):.1%}"
        )
    except Exception as e:
        return f"Failed to retrieve active notes for session [{session_id}]: {e}"


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_active_notes_update(
    session_id: str = "default",
    active_goal: str = "",
    working_constraints: list[str] | None = None,
    current_state: str = "",
    discovered_facts: list[str] | None = None,
) -> str:
    """Update active goal, working constraints, current milestone state, and immutable discovered facts."""
    from openviking.service.active_notes_history import ActiveNotesHistoryManager

    manager = ActiveNotesHistoryManager.get_instance()
    try:
        norm_sess = session_id.strip() if session_id and session_id.strip() else "default"
        existing = manager.get_or_create_notes(norm_sess)
        final_goal = active_goal if active_goal else existing.active_goal
        final_state = current_state if current_state else existing.current_state
        final_constraints = working_constraints if working_constraints is not None else existing.working_constraints
        final_facts = discovered_facts if discovered_facts is not None else existing.discovered_facts

        updated = manager.update_notes(
            session_id=norm_sess,
            active_goal=final_goal,
            working_constraints=final_constraints,
            current_state=final_state,
            discovered_facts=final_facts,
        )
        return (
            f"Successfully updated Active Notes for session [{norm_sess}] to version {updated.version}.\n"
            f"Goal: {updated.active_goal}\n"
            f"State: {updated.current_state}\n"
            f"Constraints: {len(updated.working_constraints)} item(s)\n"
            f"Facts: {len(updated.discovered_facts)} item(s)\n"
            f"Estimated Size: {updated.estimate_tokens()} tokens"
        )
    except Exception as e:
        return f"Failed to update active notes: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_history_search(
    query: str,
    session_id: str = "default",
    top_k: int = 5,
) -> str:
    """Search uncompressed historical dialogue stream via FTS5 full-text index with substring fallback."""
    from openviking.service.active_notes_history import ActiveNotesHistoryManager

    manager = ActiveNotesHistoryManager.get_instance()
    try:
        norm_sess = session_id.strip() if session_id and session_id.strip() else "default"
        results = manager.search_history(
            session_id=norm_sess,
            query=query,
            top_k=max(1, min(top_k, 50)),
        )
        if not results:
            return f"No historical messages matched query '{query}' in session [{norm_sess}]."
        lines = [f"=== History Search Results for '{query}' in [{norm_sess}] (Total Hits: {len(results)}) ==="]
        for idx, hit in enumerate(results, 1):
            snippet = hit.content.strip()
            if len(snippet) > 300:
                snippet = snippet[:300] + "... [truncated]"
            lines.append(
                f"{idx}. [{hit.role.upper()}][Turn #{hit.turn_index}] (Score: {hit.score}) (MsgID: {hit.message_id})\n   {snippet}"
            )
        from openviking.service.privacy_masker import PrivacyMasker
        raw_output = "\n\n".join(lines)
        return PrivacyMasker.mask_text(raw_output)
    except Exception as e:
        return f"Failed to search history: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_harness_probe() -> str:
    """Execute live physical verification probe for LLMLingua-2 & DSPy Compiler.

    Runs real sample payloads through both in-process engines, returns execution metrics
    (latency_ms, compression_ratio, tokens_saved, accuracy), and updates monitoring counters.
    """
    import json
    import time
    from openviking.service.wiki_dehydration_engine import (
        WikiDehydrationEngine,
        DehydrationRequest,
    )

    results: Dict[str, Any] = {"status": "ok", "timestamp": time.time()}

    try:
        dehy_engine = WikiDehydrationEngine.get_instance()
        sample_doc = (
            "---\ntitle: Probe Verification\ncategory: test\n---\n\n"
            "# Architecture Physical Probe\n\n"
            "众所周知，系统架构设计非常关键。在日常工程开发过程中，我们需要进行自演进度量。\n"
            "显而易见的是，结构化断言必须 100% 成立，代码块必须物理冻结保护。\n\n"
            "```python\ndef probe_check():\n    return True\n```\n"
        )
        t0 = time.perf_counter()
        dehy_res = dehy_engine.dehydrate(DehydrationRequest(content=sample_doc, target_rate=0.5))
        llm_latency = (time.perf_counter() - t0) * 1000
        results["llmlingua"] = {
            "passed": dehy_res.structural_integrity_verified,
            "latency_ms": round(llm_latency, 2),
            "compression_ratio": dehy_res.compression_ratio,
            "original_tokens": dehy_res.original_tokens,
            "compressed_tokens": dehy_res.compressed_tokens,
            "tokens_saved": dehy_res.tokens_saved,
            "engine": dehy_res.engine_used,
        }
    except Exception as e:
        results["llmlingua"] = {"passed": False, "error": str(e)}

    # 2. 斯坦福 DSPy 编译器已物理退役 (Card-189 SSOT)
    results["dspy"] = None

    return json.dumps(results, ensure_ascii=False, indent=2)
