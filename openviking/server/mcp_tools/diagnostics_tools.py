# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS

import asyncio
import re
from pathlib import Path

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_dlq_status() -> str:
    """Inspect QueueFS Dead Letter Queue (DLQ) health, total failures, and unprocessable messages."""
    import asyncio
    from openviking.storage.queuefs.dlq_manager import DLQManager

    dlq = DLQManager.get_instance()
    stats = await asyncio.to_thread(dlq.get_stats)
    pending = stats.get("pending_count", 0)
    total = stats.get("total_count", 0)
    resolved = stats.get("resolved_count", 0)
    by_type = stats.get("by_error_type", {})
    type_str = ", ".join([f"{k}: {v}" for k, v in by_type.items()]) if by_type else "None"
    return (
        f"=== QueueFS Dead Letter Queue (DLQ) Status ===\n"
        f"Pending Dead Letters: {pending}\n"
        f"Resolved/Retried: {resolved}\n"
        f"Total Recorded: {total}\n"
        f"Active Failure Breakdown: {type_str}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_vector_sync_metrics(account_id: str = "default") -> str:
    """Inspect vector index synchronization completeness rate and unindexed file stragglers."""
    import asyncio
    from openviking.service.vector_sync_tracker import VectorSyncTracker

    tracker = VectorSyncTracker.get_instance()
    metrics = await asyncio.to_thread(tracker.get_metrics, account_id)
    return (
        f"=== Vector Index Synchronization Health ===\n"
        f"Sync Completion Rate: {metrics.get('sync_rate_pct', 100.0)}%\n"
        f"Total Tracked Files: {metrics.get('total_files', 0)}\n"
        f"Fully Indexed: {metrics.get('indexed_count', 0)}\n"
        f"Pending Indexing: {metrics.get('pending_count', 0)}\n"
        f"Failed Indexing: {metrics.get('failed_count', 0)}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_code_impact(target: str) -> str:
    """Inspect blast-radius and reverse dependencies for a SQLite database table or component."""
    from pathlib import Path
    from openviking.service.impact_topology import ImpactTopologyBuilder

    pkg_root = Path(__file__).resolve().parent.parent
    builder = ImpactTopologyBuilder()
    builder.scan_directory_sql(pkg_root)
    table_map = builder.get_table_impact_map()

    clean_target = target.strip().lower()
    if clean_target in table_map:
        record = table_map[clean_target]
        writers = ", ".join(record.writers) if record.writers else "None"
        readers = ", ".join(record.readers) if record.readers else "None"
        return (
            f"=== SQLite Table Impact: {record.table_name} ===\n"
            f"Description: {record.description or 'Persistent SQLite table'}\n"
            f"Total Writers: {len(record.writers)} -> {writers}\n"
            f"Total Readers: {len(record.readers)} -> {readers}"
        )

    return f"Target '{target}' not found in SQLite tables. Available tables: {', '.join(sorted(table_map.keys()))}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_generate_contract_test(route_path: str) -> str:
    """Generate a standard pytest contract test scaffold for an OpenViking REST route."""
    from pathlib import Path
    from openviking.service.code_fact_compiler import CodeFactCompiler
    from openviking.service.test_retina_generator import TestRetinaGenerator

    pkg_root = Path(__file__).resolve().parent.parent
    facts = CodeFactCompiler.scan_project_tools_and_routes(pkg_root)
    clean_path = route_path.strip().lower()

    matched_routes = [
        r for r in facts["routes"]
        if clean_path in r.path.lower() or clean_path in r.handler_name.lower() or clean_path in r.source_file.lower()
    ]
    if not matched_routes:
        return f"No route matching '{route_path}' found among {facts['total_routes']} detected routes."

    target_route = matched_routes[0]
    snippet = TestRetinaGenerator.generate_pytest_for_route(target_route)
    return (
        f"=== Generated Pytest Contract for {target_route.method} {target_route.path} ===\n"
        f"Handler: {target_route.handler_name}\n"
        f"Source: {target_route.source_file}:{target_route.line_number}\n\n"
        f"{snippet}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_skill_zip(skill_content: str) -> str:
    """Perform 0-rollout deterministic contractual compression on skill content with 100% contract fidelity."""
    from openviking.service.skill_zip_engine import SkillZipEngine

    engine = SkillZipEngine.get_instance()
    res = engine.compress(skill_content)
    return (
        f"=== SkillZip Compression Result ===\n"
        f"Original Length: {res.original_length} chars\n"
        f"Compressed Length: {res.compressed_length} chars\n"
        f"Compression Ratio: {res.compression_ratio:.1%}\n"
        f"Tokens Saved: ~{res.tokens_saved}\n"
        f"Contract Fidelity: {res.contract_fidelity:.1f}\n"
        f"Compressed Content:\n{res.compressed_content}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_tokenshift_compress(
    code: str,
    language: str = "auto",
    mode: str = "outline",
) -> str:
    """Compress source code using TokenShift AST folding while preserving syntax validity."""
    from openviking.service.tokenshift_engine import TokenShiftEngine
    from openviking.service.tokenshift_types import (
        TokenShiftLanguage,
        TokenShiftMode,
        TokenShiftRequest,
    )

    try:
        lang_enum = TokenShiftLanguage(language.lower())
    except ValueError:
        lang_enum = TokenShiftLanguage.AUTO
    try:
        mode_enum = TokenShiftMode(mode.lower())
    except ValueError:
        mode_enum = TokenShiftMode.OUTLINE

    req = TokenShiftRequest(code=code, language=lang_enum, mode=mode_enum)
    res = TokenShiftEngine.compress(req)
    lang_val = res.language.value if hasattr(res.language, "value") else str(res.language)
    saved_tokens = max(0, res.original_tokens_est - res.compressed_tokens_est)
    return (
        f"=== TokenShift Code Compression ===\n"
        f"Language: {lang_val}\n"
        f"Syntax Valid: {res.syntax_validation.valid} (Parser: {res.syntax_validation.parser})\n"
        f"Reduction Ratio: {res.reduction_ratio:.1%}\n"
        f"Tokens Saved: ~{saved_tokens}\n"
        f"Compressed Code:\n{res.compressed_code}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_memory_purity_report() -> str:
    """Inspect external brain memory purity metrics (SNR, cognitive conflict rate, freshness, purity score)."""
    from openviking.service.memory_purity import MemoryPurityBenchmark

    bench = MemoryPurityBenchmark.get_instance()
    rep = bench.compute_purity_report()
    return (
        f"=== OpenViking Memory Purity & Anti-Entropy Report ===\n"
        f"Purity Health Score: {rep.purity_score}/100\n"
        f"Signal-to-Noise Ratio (SNR): {rep.snr_ratio:.2f}\n"
        f"Cognitive Conflict Rate: {rep.conflict_rate:.1%}\n"
        f"90-Day Freshness Retained: {rep.freshness_retained:.1%}\n"
        f"Total Memories: {rep.total_memories} (Active: {rep.active_count}, Superseded: {rep.superseded_count})\n"
        f"Master Cards: {rep.master_cards_count}"
    )


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_retry_dead_letter(dlq_id: int) -> str:
    """Retry a failed/unprocessable QueueFS dead letter message by re-enqueuing into its target NamedQueue."""
    from openviking.storage.queuefs.dlq_manager import DLQManager

    dlq = DLQManager.get_instance()
    record = dlq.get_dead_letter(dlq_id)
    if not record:
        return f"Dead letter #{dlq_id} not found."
    try:
        from openviking.server.dependencies import get_app_viking_service

        service = get_app_viking_service()
        if hasattr(service, "_vikingdb") and service._vikingdb and service._vikingdb.has_queue_manager:
            queue_name = record.get("queue_name") or "text_embedding"
            queue = await service._vikingdb._queue_manager.get_queue(queue_name)
            await queue.enqueue(record.get("payload", {}))
            dlq.increment_retry(dlq_id)
            dlq.resolve_dead_letter(dlq_id, resolution_note="Re-enqueued via FastMCP retry tool", resolved_status=2)
            return f"Dead letter #{dlq_id} successfully re-enqueued to queue '{queue_name}' and marked resolved."
        else:
            dlq.increment_retry(dlq_id)
            return f"Queue manager offline in current context. Retry count incremented for #{dlq_id}."
    except Exception as e:
        return f"Failed to retry dead letter #{dlq_id}: {e}"
