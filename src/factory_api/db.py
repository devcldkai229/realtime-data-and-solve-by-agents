"""SQLite (tests) / Postgres factory database."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "factory_schema.sql"

JSON_COLS = {
    "work_orders": {"checklist", "evidence", "required_parts", "verification"},
    "incidents": {"evidence"},
    "approvals": {"options"},
    "reports": {"related_ids"},
    "maintenance_history": {"parts"},
}


def _now() -> float:
    return time.time()


def _row_to_dict(cursor, row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    cols = [d[0] for d in cursor.description]
    d = dict(zip(cols, row))
    table_guess = None
    return d


class FactoryDB:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self._seq: dict[str, int] = {}

    @classmethod
    def from_env(cls) -> FactoryDB:
        url = os.environ.get("FACTORY_DATABASE_URL") or os.environ.get("DATABASE_URL") or "sqlite:///:memory:"
        if url.startswith("postgresql"):
            raise RuntimeError("Use sqlite for local/tests; set FACTORY_DATABASE_URL=sqlite:///factory.db")
        if url in ("sqlite:///:memory:", "sqlite://"):
            conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            path = url.replace("sqlite:///", "")
            conn = sqlite3.connect(path, check_same_thread=False)
        db = cls(conn)
        db.apply_schema()
        return db

    def apply_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        self.conn.executescript(sql)
        self.conn.commit()

    def reset(self) -> None:
        for t in (
            "work_orders",
            "incidents",
            "approvals",
            "notifications",
            "reports",
            "maintenance_history",
            "spare_parts",
            "shift_schedule",
            "production_orders",
            "manuals",
            "audit_log",
        ):
            self.conn.execute(f"DROP TABLE IF EXISTS {t}")
        self.conn.commit()
        self._seq.clear()
        self.apply_schema()

    def next_id(self, prefix: str) -> str:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        key = f"{prefix}:{day}"
        self._seq[key] = self._seq.get(key, 0) + 1
        return f"{prefix}-{day}-{self._seq[key]:04d}"

    def audit(self, who: str, what: str, resource_id: str, idem_key: str | None, result: str) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (id, ts, who, what, resource_id, idempotency_key, result) VALUES (?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), _now(), who, what, resource_id, idem_key, result),
        )
        self.conn.commit()

    def get_by_idem(self, table: str, key: str) -> dict[str, Any] | None:
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE idempotency_key = ?", (key,))
        row = cur.fetchone()
        return self._decode(table, row) if row else None

    def get_by_id(self, table: str, rid: str) -> dict[str, Any] | None:
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE id = ?", (rid,))
        row = cur.fetchone()
        return self._decode(table, row) if row else None

    def insert(self, table: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        json_fields = JSON_COLS.get(table, set())
        for k in json_fields:
            if k in payload and not isinstance(payload[k], str):
                payload[k] = json.dumps(payload[k], ensure_ascii=False)
        cols = list(payload.keys())
        qs = ",".join("?" * len(cols))
        self.conn.execute(
            f"INSERT INTO {table} ({','.join(cols)}) VALUES ({qs})",
            [payload[c] for c in cols],
        )
        self.conn.commit()
        return self.get_by_id(table, data["id"]) or data

    def list_rows(self, table: str, where: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {table}"
        args: list[Any] = []
        if where:
            parts = []
            for k, v in where.items():
                if v is None or v == "":
                    continue
                parts.append(f"{k} = ?")
                args.append(v)
            if parts:
                sql += " WHERE " + " AND ".join(parts)
        sql += " ORDER BY created_at DESC" if table in JSON_COLS or table in (
            "work_orders",
            "incidents",
            "approvals",
            "notifications",
            "reports",
        ) else ""
        try:
            cur = self.conn.execute(sql, args)
        except sqlite3.OperationalError:
            sql = f"SELECT * FROM {table}"
            if where:
                parts = [f"{k} = ?" for k, v in where.items() if v not in (None, "")]
                args = [v for v in where.values() if v not in (None, "")]
                if parts:
                    sql += " WHERE " + " AND ".join(parts)
            cur = self.conn.execute(sql, args)
        return [self._decode(table, r) for r in cur.fetchall()]

    def update(self, table: str, rid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        if not fields:
            return self.get_by_id(table, rid)
        json_fields = JSON_COLS.get(table, set())
        payload = {}
        for k, v in fields.items():
            payload[k] = json.dumps(v, ensure_ascii=False) if k in json_fields and not isinstance(v, str) else v
        sets = ", ".join(f"{k} = ?" for k in payload)
        self.conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*payload.values(), rid])
        self.conn.commit()
        return self.get_by_id(table, rid)

    def _decode(self, table: str, row: sqlite3.Row) -> dict[str, Any]:
        d = {k: row[k] for k in row.keys()}
        for k in JSON_COLS.get(table, set()):
            if k in d and isinstance(d[k], str) and d[k]:
                try:
                    d[k] = json.loads(d[k])
                except (ValueError, TypeError):
                    pass
        return d
