"""SQLite storage for the dashboard: decisions, the operator limits in force, the rule
engine's saved state (#127) and what operators did with each alert (#129).

Users, overrides and the hash-chained audit log are added in later issues (M3).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cassandra.rules.limits import Limits


def _shift(iso: str, minutes: int) -> str:
    return (datetime.fromisoformat(iso) + timedelta(minutes=minutes)).isoformat()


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
create table if not exists alerts (
    node integer not null,
    start_minute integer not null,
    status text not null,
    assignee text,
    snooze_until integer,
    updated_by text,
    updated_at text,
    primary key (node, start_minute)
);
create table if not exists operator_log (
    id integer primary key,
    minute integer not null,
    time text,
    real_time text not null,
    actor text not null,
    kind text not null,
    node integer,
    rack integer,
    detail text
);
create index if not exists operator_log_minute on operator_log(minute);
create table if not exists queue (
    id integer primary key,
    minute integer not null,
    expires integer not null,
    action text not null,
    node integer,
    rack integer,
    trigger text,
    reason text,
    status text not null default 'pending',
    decided_by text,
    decided_minute integer
);
create table if not exists overrides (
    decision_id integer primary key,
    minute integer not null,
    kind text not null,
    actor text not null,
    reason text
);
create table if not exists history_days (
    day integer primary key,
    data text not null
);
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
        self.path = None if path == ":memory:" else Path(path)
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
            sql = f"insert into decisions ({', '.join(COLUMNS)}) values ({marks})"  # noqa: S608  # nosec B608: fixed names, bound values
            self.conn.executemany(sql, rows)

    def delete_after(self, minute: int) -> None:
        with self.lock, self.conn:
            self.conn.execute("delete from decisions where minute > ?", (minute,))
            self.conn.execute("delete from settings where key = 'engine'")
            self.conn.execute("delete from operator_log where minute > ?", (minute,))
            self.conn.execute("delete from queue where minute > ?", (minute,))
            self.conn.execute("delete from overrides where minute > ?", (minute,))
            self.conn.execute("delete from history_days where day >= ?", (minute // 1440,))

    def log(self, minute: int, time: str, actor: str, kind: str, detail: str,
            node: int | None = None, rack: int | None = None) -> None:
        """Record what an operator did (acknowledge, override, limit change...)."""
        with self.lock, self.conn:
            self.conn.execute(
                "insert into operator_log (minute, time, real_time, actor, kind, node, rack, "
                "detail) values (?, ?, ?, ?, ?, ?, ?, ?)",
                (minute, time, datetime.now(UTC).isoformat(), actor, kind, node, rack, detail))

    def audit(self, upto: int, limit: int = 50, before: int | None = None, source: str = "all",
              action: str | None = None, trigger: str | None = None, node: int | None = None,
              rack: int | None = None, text: str | None = None) -> list[dict]:
        """Decisions and operator actions, newest first, never after ``upto``. ``before``
        pages back: only entries with minute < before."""
        hi = upto if before is None else min(upto, before - 1)
        out = []
        common = []
        args: list = [hi]
        for col, val in (("node", node), ("rack", rack)):
            if val is not None:
                common.append(f"{col} = ?")   # fixed column names; values are bound
                args.append(val)
        if source in ("all", "rules"):
            where, a = ["minute <= ?", *common], list(args)
            if action:
                where.append("action = ?")
                a.append(action)
            if trigger:
                where.append("trigger = ?")
                a.append(trigger)
            if text:
                where.append("reason like ?")
                a.append(f"%{text}%")
            sql = (f"select {', '.join(COLUMNS)} from decisions where {' and '.join(where)} "  # noqa: S608  # nosec B608: fixed names, bound values
                   "order by minute desc, id desc limit ?")
            with self.lock:
                rows = self.conn.execute(sql, [*a, limit]).fetchall()
            for r in rows:
                d = dict(r)
                d["checks"], d["limits"] = json.loads(d["checks"]), json.loads(d["limits"])
                d["source"], d["actor"] = "rules", "rule engine"
                out.append(d)
        if source in ("all", "operators") and not action and not trigger:
            where, a = ["minute <= ?", *common], list(args)
            if text:
                where.append("detail like ?")
                a.append(f"%{text}%")
            sql = ("select minute, time, real_time, actor, kind, node, rack, detail "  # noqa: S608  # nosec B608: fixed names, bound values
                   f"from operator_log where {' and '.join(where)} "
                   "order by minute desc, id desc limit ?")
            with self.lock:
                rows = self.conn.execute(sql, [*a, limit]).fetchall()
            out += [{**dict(r), "source": "operators", "action": dict(r)["kind"],
                     "reason": dict(r)["detail"]} for r in rows]
        out.sort(key=lambda d: d["minute"], reverse=True)
        return out[:limit]

    def queue_add(self, minute: int, expires: int, action: str, node, rack, trigger, reason):
        with self.lock, self.conn:
            self.conn.execute(
                "insert into queue (minute, expires, action, node, rack, trigger, reason) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (minute, expires, action, node, rack, trigger, reason))

    def queue(self, upto: int, pending_only: bool = True) -> list[dict]:
        sql = "select * from queue where minute <= ?"
        args = [upto]
        if pending_only:
            sql += " and status = 'pending' and expires > ?"
            args.append(upto)
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql + " order by minute desc, id desc",
                                                       args).fetchall()]

    def queue_item(self, qid: int) -> dict | None:
        with self.lock:
            r = self.conn.execute("select * from queue where id = ?", (qid,)).fetchone()
        return dict(r) if r else None

    def queue_decide(self, qid: int, status: str, by: str, minute: int) -> None:
        with self.lock, self.conn:
            self.conn.execute("update queue set status = ?, decided_by = ?, decided_minute = ? "
                              "where id = ?", (status, by, minute, qid))

    def operator_count(self, upto: int) -> int:
        with self.lock:
            return self.conn.execute("select count(*) from operator_log where minute <= ?",
                                     (upto,)).fetchone()[0]

    def history_day(self, day: int) -> dict | None:
        with self.lock:
            row = self.conn.execute("select data from history_days where day = ?",
                                    (day,)).fetchone()
        return json.loads(row[0]) if row else None

    def forget_history_day(self, day: int) -> None:
        """Drop a cached day of History (it is worked out again when next asked for)."""
        with self.lock, self.conn:
            self.conn.execute("delete from history_days where day = ?", (day,))

    def save_history_day(self, day: int, data: dict) -> None:
        with self.lock, self.conn:
            self.conn.execute("insert or replace into history_days (day, data) values (?, ?)",
                              (day, json.dumps(data)))

    def decisions_between(self, lo: int, hi: int) -> list[dict]:
        """Every decision with lo <= minute < hi, oldest first (no checks or limits). A hold
        an operator released early ends at the release."""
        with self.lock:
            rows = self.conn.execute(
                "select d.id, d.minute, d.action, d.node, d.rack, "
                "case when o.minute is not null and o.minute < d.hold_until_minute "
                "then o.minute else d.hold_until_minute end as hold_until_minute, "
                "o.kind as override from decisions d left join overrides o "
                "on o.decision_id = d.id where d.minute >= ? and d.minute < ? "
                "order by d.minute, d.id", (lo, hi)).fetchall()
        return [dict(r) for r in rows]

    # --- operator overrides (#59) ---------------------------------------------------------
    def add_override(self, decision_id: int, minute: int, kind: str, actor: str,
                     reason: str) -> None:
        with self.lock, self.conn:
            self.conn.execute("insert into overrides (decision_id, minute, kind, actor, reason) "
                              "values (?, ?, ?, ?, ?)", (decision_id, minute, kind, actor, reason))

    def overrides(self, ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        marks = ", ".join("?" * len(ids))
        with self.lock:
            rows = self.conn.execute(
                f"select * from overrides where decision_id in ({marks})", ids).fetchall()  # noqa: S608  # nosec B608: fixed names, bound values
        return {r["decision_id"]: dict(r) for r in rows}

    def latest_decision(self, upto: int, action: str, node: int | None = None,
                        rack: int | None = None) -> dict | None:
        """The newest decision of this kind on the node (or rack) at or before ``upto``."""
        col, val = ("node", node) if node is not None else ("rack", rack)
        with self.lock:
            r = self.conn.execute(
                f"select id, minute, hold_until_minute, rack from decisions "  # noqa: S608  # nosec B608: fixed names, bound values
                f"where action = ? and {col} = ? and minute <= ? "
                "order by minute desc, id desc limit 1", (action, val, upto)).fetchone()
        return dict(r) if r else None

    def decision_count(self) -> int:
        with self.lock:
            return self.conn.execute("select count(*) from decisions").fetchone()[0]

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
        sql = (f"select id, {', '.join(COLUMNS)} from decisions "  # noqa: S608  # nosec B608: fixed names, bound values
               f"where {' and '.join(where)} order by minute desc, id desc limit ?")
        with self.lock:
            rows = self.conn.execute(sql, [*args, limit]).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["checks"], d["limits"] = json.loads(d["checks"]), json.loads(d["limits"])
            out.append(d)
        over = self.overrides([d["id"] for d in out])
        for d in out:
            o = over.get(d["id"])
            d["override"] = None if o is None else {k: o[k] for k in ("minute", "kind", "actor")}
            if o is not None and d.get("time"):      # same clock as the decision's own time
                d["override"]["time"] = _shift(d["time"], o["minute"] - d["minute"])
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

    def alert_states(self, keys: list[tuple[int, int]]) -> dict[tuple[int, int], dict]:
        if not keys:
            return {}
        with self.lock:
            rows = self.conn.execute(
                "select node, start_minute, status, assignee, snooze_until, updated_by, "
                "updated_at from alerts").fetchall()
        wanted = set(keys)
        return {(r["node"], r["start_minute"]): dict(r) for r in rows
                if (r["node"], r["start_minute"]) in wanted}

    def set_alert(self, node: int, start: int, by: str, status: str | None = None,
                  assignee: str | None = None, snooze_until: int | None = None) -> None:
        now = datetime.now(UTC).isoformat()
        with self.lock, self.conn:
            self.conn.execute(
                "insert into alerts (node, start_minute, status, updated_by, updated_at) "
                "values (?, ?, 'open', ?, ?) on conflict(node, start_minute) do nothing",
                (node, start, by, now))
            where = " where node = ? and start_minute = ?"   # fixed text, values bound
            for col, val in (("status", status), ("assignee", assignee),
                             ("snooze_until", snooze_until)):
                if val is not None:   # col is one of three fixed names, never user input
                    self.conn.execute(f"update alerts set {col} = ?" + where,  # noqa: S608  # nosec B608: fixed names, bound values
                                      (val, node, start))
            self.conn.execute("update alerts set updated_by = ?, updated_at = ?"  # noqa: S608  # nosec B608: fixed names, bound values
                              + where, (by, now, node, start))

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
