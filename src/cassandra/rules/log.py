"""Every decision recorded with its reason (#51).

Each record says what was decided, for which node or rack, what triggered it, the result
of every check with its reason, and the limits in force. Records are plain JSON so they
can be shown on the dashboard, written one per line to a file, and later chained into the
tamper-evident audit log (M3).
"""
from __future__ import annotations

import json
from pathlib import Path

from cassandra.rules.engine import Decision
from cassandra.rules.limits import Limits


def record(decision: Decision, limits: Limits, when: str | None = None) -> dict:
    return {
        "minute": decision.minute,
        "time": when,
        "action": str(decision.action),
        "node": decision.node,
        "rack": decision.rack,
        "trigger": decision.trigger,
        "reason": decision.reason,
        "hold_until_minute": decision.until,
        "checks": {name: {"passed": bool(ok), "detail": detail}
                   for name, (ok, detail) in decision.checks.items()},
        "limits": limits.to_dict(),
    }


class DecisionLog:
    """Decisions in the order they were made, kept in memory and optionally on disk."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.records: list[dict] = []

    def add(self, decisions, limits: Limits, when: str | None = None) -> list[dict]:
        new = [record(d, limits, when) for d in decisions]
        self.records.extend(new)
        if self.path and new:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as fh:
                for r in new:
                    fh.write(json.dumps(r) + "\n")
        return new

    @staticmethod
    def read(path: Path) -> list[dict]:
        return [json.loads(line) for line in Path(path).read_text().splitlines() if line]
