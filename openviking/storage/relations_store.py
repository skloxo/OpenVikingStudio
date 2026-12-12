# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""VikingFS Relations SQLite 物理持久化存储引擎 (RelationStore SSOT).

核心物理公理:
  1. 真实实体关联持久化: 拒绝内存虚无或空实现，所有显式 (from_uri, to_uri, reason, link_type)
     关系统一收口落地至 SQLite relations.db，保障跨进程、跨重启 100% 数据一致。
  2. 纯粹有向图索引: 支持基于出度 (Outbound) 与入度 (Inbound) 的亚毫秒级检索。
  3. 线程安全单例与 WAL 模式: 高并发读写零锁死。

(Card-20F: Card-Graph-RealTopology-DynamicWiring v1.5.82)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from openviking.storage.sqlite_base import SQLiteStoreBase


class RelationItem(BaseModel):
    """单条显式实体关联记录（支持双时态 valid_from/valid_to + ingest_time）。"""
    from_uri: str
    to_uri: str
    reason: str = ""
    link_type: str = "related_to"
    weight: float = 1.0
    created_at: float = Field(default_factory=time.time)
    valid_from: float = Field(default_factory=time.time)
    valid_to: Optional[float] = None
    ingest_time: float = Field(default_factory=time.time)
    invalidated_by: Optional[str] = None


class RelationStore(SQLiteStoreBase):
    """线程安全的 Viking URI 实体关系 SQLite 存储。单例模式。"""

    def __init__(self, db_path: Optional[Path] = None):
        super().__init__(
            db_path=db_path,
            default_rel_path=Path("viking") / "default" / "relations.db",
            timeout=10.0,
        )

    _COLS = (
        "from_uri, to_uri, reason, link_type, weight, created_at, "
        "valid_from, valid_to, ingest_time, invalidated_by"
    )

    @staticmethod
    def _build_temporal_clause(
        as_of: Optional[float] = None,
        include_invalid: bool = False,
    ) -> tuple[str, List[Any]]:
        if include_invalid:
            return "", []
        if as_of is not None:
            return (
                " AND COALESCE(valid_from, created_at) <= ? "
                "AND (valid_to IS NULL OR valid_to > ?)",
                [as_of, as_of],
            )
        return " AND valid_to IS NULL", []

    @staticmethod
    def _row_to_item(r: Any) -> RelationItem:
        created_at = float(r["created_at"])
        return RelationItem(
            from_uri=r["from_uri"],
            to_uri=r["to_uri"],
            reason=r["reason"],
            link_type=r["link_type"],
            weight=r["weight"],
            created_at=created_at,
            valid_from=float(r["valid_from"]) if r["valid_from"] is not None else created_at,
            valid_to=float(r["valid_to"]) if r["valid_to"] is not None else None,
            ingest_time=float(r["ingest_time"]) if r["ingest_time"] is not None else created_at,
            invalidated_by=r["invalidated_by"],
        )

    def _init_db(self) -> None:
        with self._db_lock, self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS relations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_uri TEXT NOT NULL,
                    to_uri TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    link_type TEXT DEFAULT 'related_to',
                    weight REAL DEFAULT 1.0,
                    created_at REAL NOT NULL,
                    valid_from REAL,
                    valid_to REAL,
                    ingest_time REAL,
                    invalidated_by TEXT,
                    UNIQUE(from_uri, to_uri)
                );
                """
            )
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(relations)").fetchall()
            }
            for col_name, col_def in (
                ("valid_from", "REAL"),
                ("valid_to", "REAL"),
                ("ingest_time", "REAL"),
                ("invalidated_by", "TEXT"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE relations ADD COLUMN {col_name} {col_def};")
            conn.execute("UPDATE relations SET valid_from = created_at WHERE valid_from IS NULL;")
            conn.execute("UPDATE relations SET ingest_time = created_at WHERE ingest_time IS NULL;")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_from ON relations(from_uri);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_to ON relations(to_uri);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_valid_to ON relations(valid_to);")
            conn.commit()

    def add_link(
        self,
        from_uri: str,
        to_uri: str,
        reason: str = "",
        link_type: str = "related_to",
        weight: float = 1.0,
        valid_from: Optional[float] = None,
        valid_to: Optional[float] = None,
    ) -> RelationItem:
        """创建或更新单条显式关联。"""
        now = time.time()
        item = RelationItem(
            from_uri=from_uri,
            to_uri=to_uri,
            reason=reason or "",
            link_type=link_type or "related_to",
            weight=weight,
            created_at=now,
            valid_from=valid_from if valid_from is not None else now,
            valid_to=valid_to,
            ingest_time=now,
            invalidated_by=None,
        )
        with self._db_lock, self._get_connection() as conn:
            conn.execute(
                f"""
                INSERT INTO relations ({self._COLS})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(from_uri, to_uri) DO UPDATE SET
                    reason = excluded.reason,
                    link_type = excluded.link_type,
                    weight = excluded.weight,
                    created_at = excluded.created_at,
                    valid_from = excluded.valid_from,
                    valid_to = excluded.valid_to,
                    ingest_time = COALESCE(relations.ingest_time, excluded.ingest_time),
                    invalidated_by = NULL;
                """,
                (
                    item.from_uri, item.to_uri, item.reason, item.link_type,
                    item.weight, item.created_at, item.valid_from, item.valid_to,
                    item.ingest_time, item.invalidated_by,
                ),
            )
            conn.commit()
        return item

    def add_links_batch(
        self,
        from_uri: str,
        to_uris: List[str],
        reason: str = "",
        link_type: str = "related_to",
        weight: float = 1.0,
        valid_from: Optional[float] = None,
        valid_to: Optional[float] = None,
    ) -> List[RelationItem]:
        """批量建立一对多关联。"""
        now = time.time()
        eff_valid_from = valid_from if valid_from is not None else now
        items = [
            RelationItem(
                from_uri=from_uri,
                to_uri=tu,
                reason=reason or "",
                link_type=link_type or "related_to",
                weight=weight,
                created_at=now,
                valid_from=eff_valid_from,
                valid_to=valid_to,
                ingest_time=now,
                invalidated_by=None,
            )
            for tu in to_uris
            if tu and tu != from_uri
        ]
        if not items:
            return []

        with self._db_lock, self._get_connection() as conn:
            conn.executemany(
                f"""
                INSERT INTO relations ({self._COLS})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(from_uri, to_uri) DO UPDATE SET
                    reason = excluded.reason,
                    link_type = excluded.link_type,
                    weight = excluded.weight,
                    created_at = excluded.created_at,
                    valid_from = excluded.valid_from,
                    valid_to = excluded.valid_to,
                    ingest_time = COALESCE(relations.ingest_time, excluded.ingest_time),
                    invalidated_by = NULL;
                """,
                [
                    (
                        m.from_uri, m.to_uri, m.reason, m.link_type, m.weight,
                        m.created_at, m.valid_from, m.valid_to, m.ingest_time, m.invalidated_by,
                    )
                    for m in items
                ],
            )
            conn.commit()
        return items

    def invalidate_link(
        self,
        from_uri: str,
        to_uri: str,
        reason: str = "",
        invalidated_by: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> bool:
        """非破坏性失效指定关联边（写入 valid_to 截止戳并保留审计轨迹）。"""
        ts = now_ts if now_ts is not None else time.time()
        with self._db_lock, self._get_connection() as conn:
            cur = conn.execute(
                """
                UPDATE relations
                SET valid_to = ?,
                    invalidated_by = COALESCE(?, invalidated_by),
                    reason = CASE WHEN ? != '' THEN ? ELSE reason END
                WHERE from_uri = ? AND to_uri = ? AND valid_to IS NULL
                """,
                (ts, invalidated_by, reason, reason, from_uri, to_uri),
            )
            conn.commit()
            return cur.rowcount > 0

    def invalidate_outbound_for_uri(
        self,
        from_uri: str,
        invalidated_by: Optional[str] = None,
        link_type: Optional[str] = None,
        exclude_to_uri: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> int:
        """批量非破坏性失效指定源节点的现行出边。"""
        ts = now_ts if now_ts is not None else time.time()
        sql = "UPDATE relations SET valid_to = ?, invalidated_by = ? WHERE from_uri = ? AND valid_to IS NULL"
        params: List[Any] = [ts, invalidated_by, from_uri]
        if link_type:
            sql += " AND link_type = ?"
            params.append(link_type)
        if exclude_to_uri:
            sql += " AND to_uri != ?"
            params.append(exclude_to_uri)
        with self._db_lock, self._get_connection() as conn:
            cur = conn.execute(sql, params)
            conn.commit()
            return int(cur.rowcount)

    def supersede_relation(
        self,
        from_uri: str,
        to_uri: str,
        link_type: str = "related_to",
        reason: str = "",
        weight: float = 1.0,
        now_ts: Optional[float] = None,
    ) -> RelationItem:
        """写入互斥关系新边，并将同 (from_uri, link_type) 的旧现行边自动非破坏性失效。"""
        ts = now_ts if now_ts is not None else time.time()
        self.invalidate_outbound_for_uri(
            from_uri=from_uri,
            invalidated_by=to_uri,
            link_type=link_type,
            exclude_to_uri=to_uri,
            now_ts=ts,
        )
        return self.add_link(
            from_uri=from_uri,
            to_uri=to_uri,
            reason=reason,
            link_type=link_type,
            weight=weight,
            valid_from=ts,
            valid_to=None,
        )

    def remove_link(self, from_uri: str, to_uri: str) -> bool:
        """移除指定的显式关联。"""
        with self._db_lock, self._get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM relations WHERE from_uri = ? AND to_uri = ?",
                (from_uri, to_uri),
            )
            conn.commit()
            return cur.rowcount > 0

    def get_outbound(
        self,
        from_uri: str,
        as_of: Optional[float] = None,
        include_invalid: bool = False,
    ) -> List[Dict[str, Any]]:
        """获取指定 URI 的出边（默认仅返回当前有效边，支持 as_of 时点回溯）。"""
        t_clause, t_params = self._build_temporal_clause(as_of=as_of, include_invalid=include_invalid)
        with self._db_lock, self._get_connection() as conn:
            rows = conn.execute(
                f"SELECT {self._COLS} FROM relations WHERE from_uri = ?{t_clause} ORDER BY created_at DESC",
                [from_uri, *t_params],
            ).fetchall()
            return [
                {
                    "uri": r["to_uri"],
                    "reason": r["reason"],
                    "link_type": r["link_type"],
                    "weight": r["weight"],
                    "created_at": r["created_at"],
                    "valid_from": r["valid_from"] if r["valid_from"] is not None else r["created_at"],
                    "valid_to": r["valid_to"],
                    "ingest_time": r["ingest_time"] if r["ingest_time"] is not None else r["created_at"],
                    "invalidated_by": r["invalidated_by"],
                }
                for r in rows
            ]

    def get_inbound(
        self,
        to_uri: str,
        as_of: Optional[float] = None,
        include_invalid: bool = False,
    ) -> List[Dict[str, Any]]:
        """获取指定 URI 的入边（默认仅返回当前有效边，支持 as_of 时点回溯）。"""
        t_clause, t_params = self._build_temporal_clause(as_of=as_of, include_invalid=include_invalid)
        with self._db_lock, self._get_connection() as conn:
            rows = conn.execute(
                f"SELECT {self._COLS} FROM relations WHERE to_uri = ?{t_clause} ORDER BY created_at DESC",
                [to_uri, *t_params],
            ).fetchall()
            return [
                {
                    "uri": r["from_uri"],
                    "reason": r["reason"],
                    "link_type": r["link_type"],
                    "weight": r["weight"],
                    "created_at": r["created_at"],
                    "valid_from": r["valid_from"] if r["valid_from"] is not None else r["created_at"],
                    "valid_to": r["valid_to"],
                    "ingest_time": r["ingest_time"] if r["ingest_time"] is not None else r["created_at"],
                    "invalidated_by": r["invalidated_by"],
                }
                for r in rows
            ]

    def list_all_links(
        self,
        limit: int = 500,
        as_of: Optional[float] = None,
        include_invalid: bool = False,
    ) -> List[RelationItem]:
        """查询系统内的显式关联关系（默认仅返回现行有效边）。"""
        t_clause, t_params = self._build_temporal_clause(as_of=as_of, include_invalid=include_invalid)
        with self._db_lock, self._get_connection() as conn:
            rows = conn.execute(
                f"SELECT {self._COLS} FROM relations WHERE 1=1{t_clause} ORDER BY created_at DESC LIMIT ?",
                [*t_params, limit],
            ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def count_links(self, include_invalid: bool = False) -> int:
        """统计关联总数（默认统计现行有效边）。"""
        where = "" if include_invalid else " WHERE valid_to IS NULL"
        with self._db_lock, self._get_connection() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM relations{where}").fetchone()
            return int(row["cnt"]) if row else 0
