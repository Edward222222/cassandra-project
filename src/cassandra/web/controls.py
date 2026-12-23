"""Operator controls (#131): how much Cassandra may do, and which nodes it leaves alone.

- Control mode: ``automatic`` (act within the limits), ``advisory`` (propose; nothing is
  applied until an operator approves) or ``monitor`` (warn only: record what the rules
  would have done, never act).
- Node exclusions set by operators, maintenance windows (whole machine or one rack), and
  nodes that Nagios shows as drained or down: the rules take no action on any of them.
- Notification rules: which events reach the alert inbox.

Every change is checked, saved and written to the operator log.
"""
from __future__ import annotations

import json

from cassandra.rules.engine import Action

MODES = ("automatic", "advisory", "monitor")
PROPOSAL_TTL_MIN = 15          # a proposal not approved within this is no longer offered
NOTIFY_DEFAULTS = {"rack_cooling": True, "limit_reached": True, "feed_down": True,
                   "node_down": True}


class Controls:
    def __init__(self, db):
        self.db = db

    # --- stored settings ------------------------------------------------------------------
    def _get(self, key, default):
        raw = self.db.setting(key)
        return json.loads(raw) if raw else default

    def _put(self, key, value) -> None:
        self.db.save_setting(key, json.dumps(value))

    @property
    def mode(self) -> str:
        return self.db.setting("mode") or "automatic"

    def set_mode(self, mode: str, by: str, minute: int, when: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        before = self.mode
        self.db.save_setting("mode", mode)
        self.db.log(minute, when, by, "mode changed", f"control mode {before} -> {mode}")

    def exclusions(self) -> dict[int, dict]:
        return {int(k): v for k, v in self._get("exclusions", {}).items()}

    def exclude(self, node: int, by: str, minute: int, when: str, reason: str,
                minutes: int | None) -> None:
        ex = self.exclusions()
        ex[node] = {"reason": reason, "since": minute,
                    "until": None if minutes is None else minute + minutes, "by": by}
        self._put("exclusions", {str(k): v for k, v in ex.items()})
        span = "until further notice" if minutes is None else f"for {minutes} minutes"
        self.db.log(minute, when, by, "node excluded", f"node {node} excluded {span}: {reason}",
                    node=node)

    def include(self, node: int, by: str, minute: int, when: str) -> None:
        ex = self.exclusions()
        if ex.pop(node, None) is None:
            raise ValueError(f"node {node} is not excluded")
        self._put("exclusions", {str(k): v for k, v in ex.items()})
        self.db.log(minute, when, by, "node included", f"node {node} back under Cassandra",
                    node=node)

    def maintenance(self) -> list[dict]:
        return self._get("maintenance", [])

    def add_maintenance(self, start: int, end: int, rack: int | None, reason: str, by: str,
                        minute: int, when: str, label: str) -> None:
        if end <= start:
            raise ValueError("a maintenance window must end after it starts")
        windows = self.maintenance()
        wid = max([w["id"] for w in windows], default=0) + 1
        windows.append({"id": wid, "start": start, "end": end, "rack": rack, "reason": reason,
                        "by": by})
        self._put("maintenance", windows)
        scope = "whole machine" if rack is None else f"rack {rack}"
        self.db.log(minute, when, by, "maintenance added", f"{scope}, {label}: {reason}", rack=rack)

    def remove_maintenance(self, wid: int, by: str, minute: int, when: str) -> None:
        windows = self.maintenance()
        keep = [w for w in windows if w["id"] != wid]
        if len(keep) == len(windows):
            raise ValueError(f"no maintenance window {wid}")
        self._put("maintenance", keep)
        self.db.log(minute, when, by, "maintenance removed", f"maintenance window {wid} removed")

    def notify(self) -> dict:
        return {**NOTIFY_DEFAULTS, **self._get("notify", {})}

    def set_notify(self, rules: dict, by: str, minute: int, when: str) -> None:
        clean = {k: bool(rules[k]) for k in NOTIFY_DEFAULTS if k in rules}
        self._put("notify", {**self.notify(), **clean})
        on = ", ".join(k for k, v in self.notify().items() if v) or "none"
        self.db.log(minute, when, by, "notifications changed", f"notify on: {on}")

    # --- what the rules may touch ----------------------------------------------------------
    def skipped(self, minute: int, nagios_out: set[int]) -> tuple[set[int], set[int]]:
        """Nodes and racks the rules leave alone at ``minute``."""
        nodes = set(nagios_out)
        for n, e in self.exclusions().items():
            if e["since"] <= minute and (e["until"] is None or minute < e["until"]):
                nodes.add(n)
        rack_set, machine = set(), False
        for w in self.maintenance():
            if w["start"] <= minute < w["end"]:
                if w["rack"] is None:
                    machine = True
                else:
                    rack_set.add(w["rack"])
        if machine:
            rack_set = set(range(49))
        return nodes, rack_set

    # --- modes -----------------------------------------------------------------------------
    def hold_back(self, made: list, engine, mode: str) -> list[tuple]:
        """In advisory and monitor mode, undo what the engine just applied and return each
        decision with the action name to record: (decision, recorded action)."""
        out = []
        for d in made:
            if mode == "automatic" or d.action == Action.FLAG:
                out.append((d, d.action.value))
                continue
            if d.action == Action.HOLD:
                engine.state.held_until.pop(d.node, None)       # not applied
                if engine.state.hold_starts and engine.state.hold_starts[-1] == d.minute:
                    engine.state.hold_starts.pop()              # does not use the budget
            word = "proposed" if mode == "advisory" else "recommended"
            out.append((d, f"{word} {'hold' if d.action == Action.HOLD else 'cooling'}"))
        return out
