"""Turn warnings into actions within operator limits (#50).

Each minute the engine receives, for every node, the warning model's probability and the
temperature now, plus the job starts happening that minute with their job-start risk. It
returns a list of decisions, each with the trigger, the checks that were applied and a
plain-language reason. The models never change the workload themselves.

Triggers:
- a warning that has lasted ``persist_min`` minutes in a row (acted on once per episode);
- a job about to start on a node with job-start risk of at least ``job_start_threshold``.

Actions:
- hold the node: no new job starts on it for ``hold_min`` minutes;
- request cooling for the rack, when the rack rather than one node is the problem;
- flag only, when an action is not allowed (limits used, protected job, recent action).

Today's 75 C alert is separate and always stays in place.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from cassandra import config
from cassandra.data import racks
from cassandra.rules import checks
from cassandra.rules.limits import Limits


def _minutes(n: int) -> str:
    return f"{n} minute" if n == 1 else f"{n} minutes"

class Action(StrEnum):
    HOLD = "hold node"
    COOL = "request cooling"
    FLAG = "flag"


@dataclass(frozen=True)
class JobStart:
    node: int
    risk: float
    qos: float | None = None


@dataclass(frozen=True)
class Decision:
    minute: int
    action: Action
    node: int | None
    rack: int
    trigger: str
    reason: str
    until: int | None = None
    checks: dict = field(default_factory=dict)


class RuleEngine:
    def __init__(self, limits: Limits | None = None, n_nodes: int = config.N_NODES):
        self.limits = limits or Limits()
        self.n_nodes = n_nodes
        self.state = checks.State()
        self.streak = np.zeros(n_nodes, np.int32)

    def set_limits(self, limits: Limits) -> None:
        """New operator limits apply from the next minute; nothing already done is undone."""
        self.limits = limits

    def step(self, minute: int, temp: np.ndarray, prob: np.ndarray,
             starts: list[JobStart] = ()) -> list[Decision]:
        lim = self.limits
        warn = np.nan_to_num(np.asarray(prob, np.float32), nan=0.0) >= lim.warn_threshold
        self.streak = np.where(warn, self.streak + 1, 0)
        warning_nodes = set(np.flatnonzero(self.streak >= lim.persist_min).tolist())

        triggers: dict[int, dict] = {}
        for n in np.flatnonzero(self.streak == lim.persist_min):
            triggers[int(n)] = {"trigger": "warning", "qos": None,
                                "detail": f"warning probability {prob[n]:.2f} for "
                                          f"{_minutes(lim.persist_min)}"}
        for s in starts:
            if s.risk >= lim.job_start_threshold:
                t = triggers.setdefault(s.node, {"trigger": "job start", "detail": ""})
                t["qos"] = s.qos
                job = f"job-start risk {s.risk:.2f}"
                t["detail"] = f"{t['detail']}; {job}" if t["detail"] else job
                if t["trigger"] == "warning":
                    t["trigger"] = "warning and job start"

        decisions, cooled = [], set()
        for node, t in sorted(triggers.items()):
            if self.state.held_until.get(node, -1) > minute:
                continue  # already held: no job will start on it anyway
            rack = int(racks.rack_of(node))
            problem, why = checks.rack_is_the_problem(node, temp, warning_nodes, lim)
            if problem:
                if rack in cooled or self.state.rack_cooldown.get(rack, -1) > minute:
                    continue  # cooling already requested for this rack
                cooled.add(rack)
                self.state.rack_cooldown[rack] = minute + lim.cooldown_min
                decisions.append(Decision(minute, Action.COOL, None, rack, t["trigger"],
                                          f"{t['detail']} on node {node}; {why}",
                                          checks={"rack is the problem": (True, why)}))
                continue
            result = checks.eligible(node, minute, t["qos"], self.state, lim, self.n_nodes)
            result["rack is the problem"] = (False, why)
            failed = [r for k, (ok, r) in result.items() if not ok and k != "rack is the problem"]
            if failed:
                decisions.append(Decision(minute, Action.FLAG, node, rack, t["trigger"],
                                          f"{t['detail']}; not held: {'; '.join(failed)}",
                                          checks=result))
                continue
            until = minute + lim.hold_min
            self.state.held_until[node] = until
            self.state.node_cooldown[node] = until + lim.cooldown_min
            self.state.hold_starts.append(minute)
            decisions.append(Decision(minute, Action.HOLD, node, rack, t["trigger"],
                                      f"{t['detail']}; node held for {_minutes(lim.hold_min)}",
                                      until=until, checks=result))
        return decisions
