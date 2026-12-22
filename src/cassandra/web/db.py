"""SQLite storage for the dashboard (#127): decisions, the operator limits in force and
the rule engine's saved state.

Users, overrides and the hash-chained audit log are added in later issues (M3).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from cassandra.rules.limits import Limits

SCHEMA = """
create table if not exists decisions (
    id integer primary key,
    minute integer not null,
    time text,
    action text not null,
    node integer,
    rack integer,
    trigger text,
    reason text,
    hold_until_minute integer,
    checks text,
    limits text
);
create index if not exists decisions_minute on decisions(minute);
create table if not exists settings (
    key text primary key,
    value text not null,
    updated_at text not null
);
"""
COLUMNS = ("minute", "time", "action", "node", "rack", "trigger", "reason",
           "hold_until_minute", "checks", "limits")


class Database:
    def __init__(self, path: Path | str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    def add_decisions(self, records: list[dict]) -> None:
        rows = [tuple(json.dumps(r[c]) if c in ("checks", "limits") else r[c] for c in COLUMNS)
                for r in records]
        with self.lock, self.conn:
            marks = ", ".join("?" * len(COLUMNS))
            sql = f"insert into decisions ({', '.join(COLUMNS)}) values ({marks})"  # noqa: S608
            self.conn.executemany(sql, rows)

    def delete_after(self, minute: int) -> None:
        with self.lock, self.conn:
            self.conn.execute("delete from decisions where minute > ?", (minute,))
            self.conn.execute("delete from settings where key = 'engine'")

    def last_minute(self) -> int | None:
        with self.lock:
            row = self.conn.execute("select max(minute) from decisions").fetchone()
        return row[0]

    def decisions(self, upto: int, limit: int = 100, since: int | None = None,
                  action: str | None = None, node: int | None = None,
                  rack: int | None = None) -> list[dict]:
        """Newest first, never after ``upto``."""
        where, args = ["minute <= ?"], [upto]
        for col, val in (("action", action), ("node", node), ("rack", rack)):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        if since is not None:
            where.append("minute >= ?")
            args.append(since)
        sql = (f"select {', '.join(COLUMNS)} from decisions where {' and '.join(where)} "  # noqa: S608
               "order by minute desc, id desc limit ?")
        with self.lock:
            rows = self.conn.execute(sql, [*args, limit]).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["checks"], d["limits"] = json.loads(d["checks"]), json.loads(d["limits"])
            out.append(d)
        return out

    def counts(self, upto: int, since: int | None = None) -> dict[str, int]:
        sql = "select action, count(*) from decisions where minute <= ?"
        args = [upto]
        if since is not None:
            sql += " and minute >= ?"
            args.append(since)
        with self.lock:
            rows = self.conn.execute(sql + " group by action", args).fetchall()
        return {a: n for a, n in rows}

    def setting(self, key: str) -> str | None:
        with self.lock:
            row = self.conn.execute("select value from settings where key = ?", (key,)).fetchone()
        return row[0] if row else None

    def save_setting(self, key: str, value: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "insert into settings (key, value, updated_at) values (?, ?, ?) "
                "on conflict(key) do update set value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, datetime.now(UTC).isoformat()))

    def limits(self) -> Limits | None:
        raw = self.setting("limits")
        return Limits.from_dict(json.loads(raw)) if raw else None

    def save_limits(self, limits: Limits) -> None:
        self.save_setting("limits", json.dumps(limits.to_dict()))
