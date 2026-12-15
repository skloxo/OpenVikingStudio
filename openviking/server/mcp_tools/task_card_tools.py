# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS

import time
from typing import List

from openviking.server.mcp_tools.shared import _get_ctx, logger, mcp


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_file_task_card(
    title: str,
    module: str,
    symptom: str,
    hypothesis: str = "",
    reproduce_steps: str = "",
    agent_id: str = "agent",
    priority: str = "P1",
) -> str:
    """File a task card for an issue, anomaly, or regression discovered by an agent.
    Computes a deterministic fingerprint sha256(module + symptom) to deduplicate and prevent card flooding.
    If the same issue has already been reported, increments occurrence count and merges context.
    """
    from openviking.service.task_card_manager import TaskCardManager

    manager = TaskCardManager.get_instance()
    res = await manager.file_issue_card(
        title=title,
        priority=priority,
        module=module,
        symptom=symptom,
        initiator=agent_id,
        root_cause_hypothesis=hypothesis,
        reproduce_steps=reproduce_steps,
    )
    return (
        f"Task card processed: status={res['status']}, card_id={res['card_id']}, "
        f"occurrences={res['occurrence_count']}, priority={res['priority']}, affected={res['affected_agents']}"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_list_pending_cards(limit: int = 20) -> str:
    """List pending/inbox issue task cards waiting for triage and iteration planning."""
    from openviking.service.task_card_manager import TaskCardManager

    manager = TaskCardManager.get_instance()
    cards = await manager.list_pending_cards()
    if not cards:
        return "No pending task cards in inbox."
    cards = cards[:limit]
    lines = [f"=== Pending Task Cards ({len(cards)}) ==="]
    for c in cards:
        lines.append(
            f"- [{c.get('priority', 'P2')}] {c.get('card_id')}: {c.get('title')} "
            f"(module: {c.get('module')}, hits: {c.get('occurrence_count', 1)}, agents: {','.join(c.get('affected_agents', []))})"
        )
    return "\n".join(lines)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_resolve_task_card(
    card_id: str,
    resolution_tag: str,
    commit_hash: str = "",
    summary: str = "",
) -> str:
    """Resolve and archive an issue task card with delivery version tag and commit traceability."""
    from openviking.service.task_card_manager import TaskCardManager

    manager = TaskCardManager.get_instance()
    try:
        res = await manager.resolve_card(
            card_id=card_id,
            resolution_tag=resolution_tag,
            commit_hash=commit_hash,
            summary=summary,
        )
        return f"Task card {card_id} successfully resolved under tag {res['resolution_tag']} (commit: {res['commit_hash'] or 'N/A'})."
    except Exception as e:
        return f"Failed to resolve task card {card_id}: {e}"


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_task_cards_summary() -> str:
    """Inspect operational metrics across autonomous issue task cards (pending count, storm suppression, etc.)."""
    from openviking.service.task_card_manager import TaskCardManager

    manager = TaskCardManager.get_instance()
    stats = await manager.get_card_summary_stats()
    return (
        f"=== Autonomous Issue Task Cards Cockpit Summary ===\n"
        f"Pending Cards: {stats['pending_count']} (P0: {stats['p0_count']}, P1: {stats['p1_count']}, P2: {stats['p2_count']})\n"
        f"Resolved Cards: {stats['resolved_count']}\n"
        f"Total Occurrences: {stats['total_occurrences']} (Storm Suppression: {stats['storm_suppression_pct']}%)\n"
        f"Affected Agents ({stats['affected_agents_count']}): {', '.join(stats['affected_agents']) or 'None'}"
    )


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_valet_handover(
    uri: str,
    content: str,
    source: str = "mcp",
    caller: str = "Agent",
) -> str:
    """Handover memory or documentation payload to Valet Parking for instant (<2ms) non-blocking ingestion.
    Returns an HTTP 202-style ticket immediately, eliminating 504 Gateway Timeouts for large contents.
    """
    import time
    from openviking.service.valet_ingestion import ValetIngestionEngine

    t_start = time.perf_counter()
    engine = ValetIngestionEngine.get_instance()
    ticket = engine.handover(
        uri=uri,
        content=content,
        source=source,
        metadata={},
        caller=caller,
    )
    latency_ms = (time.perf_counter() - t_start) * 1000.0
    return (
        f"=== Valet Ingestion Ticket Issued ===\n"
        f"Ticket ID: {ticket.ticket_id}\n"
        f"Status: {ticket.status}\n"
        f"Target URI: {ticket.uri}\n"
        f"Handover Latency: {latency_ms:.2f}ms\n"
        f"Payload Size: {len(content)} chars"
    )


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_valet_ticket_status(ticket_id: str) -> str:
    """Check asynchronous ingestion and indexing status of a Valet ticket."""
    from openviking.service.valet_ingestion import ValetIngestionEngine

    engine = ValetIngestionEngine.get_instance()
    ticket = engine.get_ticket(ticket_id)
    if not ticket:
        return f"Ticket '{ticket_id}' not found."
    return (
        f"=== Valet Ticket {ticket.ticket_id} ===\n"
        f"Status: {ticket.status}\n"
        f"Target URI: {ticket.uri}\n"
        f"Initiator: {ticket.initiator}\n"
        f"Action: {ticket.action or 'None'}\n"
        f"Message: {ticket.message}"
    )
