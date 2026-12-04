# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Gateway and Prompt Cache monitoring endpoints for OpenViking Server."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Request

from openviking.server.identity import RequestContext, Role
from openviking.server.models import Response
from openviking.storage.sqlite_base import SQLiteStoreBase
from openviking_cli.session.user_id import UserIdentifier
from openviking_gateway.overview import cache_alerts, overview_summary

from openviking.server.auth import require_role
from openviking.server.identity import Role

router = APIRouter(
    prefix="/api/v1/gateway",
    tags=["gateway"],
    dependencies=[require_role(Role.ROOT, Role.ADMIN, Role.USER)],
)

_MAX_BUFFER_SIZE = 10_000


class GatewayEventStore(SQLiteStoreBase):
    """SQLite WAL-backed store for recent gateway request events."""

    def __init__(self, db_path: Optional[Union[str, Path]] = None) -> None:
        super().__init__(db_path=db_path, default_rel_path="gateway/events.db")

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS gateway_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )

    def append_event(self, event: Dict[str, Any]) -> None:
        now = time.time()
        payload = json.dumps(event, ensure_ascii=False, default=str)
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO gateway_events (payload_json, created_at) VALUES (?, ?)",
                (payload, now),
            )
            conn.execute(
                """
                DELETE FROM gateway_events
                WHERE seq NOT IN (
                    SELECT seq FROM gateway_events ORDER BY seq DESC LIMIT ?
                )
                """,
                (_MAX_BUFFER_SIZE,),
            )

    def list_events(self) -> List[Dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM gateway_events ORDER BY seq ASC"
            ).fetchall()
        events: List[Dict[str, Any]] = []
        for r in rows:
            events.append(json.loads(r["payload_json"]))
        return events

    def clear(self) -> None:
        with self._connection() as conn:
            conn.execute("DELETE FROM gateway_events")


def record_gateway_request_event(event: Dict[str, Any]) -> None:
    """Record a gateway request log event into SQLite WAL."""
    GatewayEventStore.get_instance().append_event(event)


def get_gateway_events() -> List[Dict[str, Any]]:
    """Return a copy of recorded events from SQLite WAL."""
    return GatewayEventStore.get_instance().list_events()


def clear_gateway_events() -> None:
    """Clear stored events for testing."""
    GatewayEventStore.get_instance().clear()


async def _resolve_ctx(request: Request) -> RequestContext:
    plugin = getattr(request.app.state, "auth_plugin", None)
    if plugin is not None:
        try:
            from openviking.server.auth import resolve_identity
            return await resolve_identity(request)
        except Exception:
            pass
    return RequestContext(user=UserIdentifier.the_default_user("default"), role=Role.USER)


@router.get("/overview")
async def get_gateway_overview(
    request: Request,
) -> Response:
    """Get Gateway 2.0 real-time overview, Prompt Cache metrics, and miss streak alerts."""
    _ctx = await _resolve_ctx(request)
    now = time.time()
    events = get_gateway_events()
    summary = overview_summary(events, now=now)
    return Response(status="ok", result=summary)


@router.get("/cache-alerts")
async def get_gateway_cache_alerts(
    request: Request,
) -> Response:
    """Get prompt cache miss alerts for long conversations and silent upstreams."""
    _ctx = await _resolve_ctx(request)
    now = time.time()
    events = get_gateway_events()
    alerts = cache_alerts(events, now=now)
    return Response(status="ok", result=alerts)


