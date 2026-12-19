"""The checks the rule layer applies before acting. Each returns (passed, reason).

Kept as small pure functions so each can be read, tested and shown to an operator on its
own. ``State`` holds what the checks need to remember between minutes.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from cassandra.rules.limits import Limits


@dataclass
class State:
    held_until: dict[int, int] = field(default_factory=dict)      # node -> minute hold ends
    node_cooldown: dict[int, int] = field(default_factory=dict)   # node -> minute it ends
    rack_cooldown: dict[int, int] = field(default_factory=dict)   # rack -> minute it ends
    hold_starts: deque = field(default_factory=deque)             # minutes holds began

    def held_now(self, minute: int) -> int:
        return sum(1 for end in self.held_until.values() if end > minute)

    def holds_last_hour(self, minute: int) -> int:
        while self.hold_starts and self.hold_starts[0] <= minute - 60:
            self.hold_starts.popleft()
        return len(self.hold_starts)


# --- eligibility (#48): can this node be held so that its next job waits? ---------------

def not_already_held(node: int, minute: int, state: State) -> tuple[bool, str]:
    end = state.held_until.get(node, -1)
    return (end <= minute,
            "not held" if end <= minute else f"already held until minute {end}")


def not_cooling_down(node: int, minute: int, state: State) -> tuple[bool, str]:
    end = state.node_cooldown.get(node, -1)
    return (end <= minute,
            "no recent action" if end <= minute else f"acted on recently (until minute {end})")


def job_not_protected(qos: float | None, limits: Limits) -> tuple[bool, str]:
    """The job that would wait is not one operators have protected."""
    if qos is None or np.isnan(qos):
        return True, "no job waiting"
    protected = int(qos) in limits.protected_qos
    return (not protected, f"QoS {int(qos)} is protected" if protected else "job may wait")


def within_hold_budget(minute: int, state: State, limits: Limits) -> tuple[bool, str]:
    used = state.holds_last_hour(minute)
    ok = used < limits.max_holds_per_hour
    return ok, f"{used} of {limits.max_holds_per_hour} holds used in the last hour"


def within_held_share(minute: int, state: State, limits: Limits, n_nodes: int) -> tuple[bool, str]:
    cap = int(limits.max_held_share * n_nodes)
    held = state.held_now(minute)
    return held < cap, f"{held} of at most {cap} nodes held"


def eligible(node, minute, qos, state, limits, n_nodes) -> dict[str, tuple[bool, str]]:
    """All eligibility checks for holding ``node`` now, by name."""
    return {
        "not already held": not_already_held(node, minute, state),
        "no recent action": not_cooling_down(node, minute, state),
        "job may wait": job_not_protected(qos, limits),
        "hourly hold budget": within_hold_budget(minute, state, limits),
        "share of machine held": within_held_share(minute, state, limits, n_nodes),
    }

