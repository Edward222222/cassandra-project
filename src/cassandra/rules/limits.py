"""Operator-set limits on what Cassandra may do (#47).

Every action the rule layer takes is bounded by these values. They are set by an operator
(through the dashboard in M2; stored and enforced on the server in M3) and checked here, so
a forecast alone can never change the workload beyond what an operator has allowed.

The defaults are starting values; the replay on the tuning days (#11) tunes the
thresholds, never the test period.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields


@dataclass(frozen=True)
class Limits:
    # When a warning counts
    warn_threshold: float = 0.35      # warning-model probability that counts as a warning
    persist_min: int = 2              # minutes in a row it must last before acting
    job_start_threshold: float = 0.30  # job-start risk that counts at a job start

    # Holding a node (no new job starts on it)
    hold_min: int = 20                # how long a hold lasts
    max_hold_min: int = 30            # the longest any hold may last
    max_holds_per_hour: int = 30      # across the whole machine
    max_held_share: float = 0.05      # most of the machine that may be held at once
    cooldown_min: int = 10            # after an action on a node (or rack), wait this long

    # When the rack is the problem rather than one node
    rack_alarm_nodes: int = 3         # this many warning nodes in a rack -> request cooling
    rack_hot_c: float = 70.0          # rest of the rack this hot on average -> request cooling

    # Jobs that are never held back (QoS codes as in the job table)
    protected_qos: frozenset[int] = field(default_factory=frozenset)

    def __post_init__(self):
        problems = self.problems()
        if problems:
            raise ValueError("; ".join(problems))

    def problems(self) -> list[str]:
        """Plain-language reasons these limits cannot be used (empty if they are valid)."""
        out = []
        if not 0 < self.warn_threshold < 1:
            out.append("warn_threshold must be between 0 and 1")
        if not 0 < self.job_start_threshold < 1:
            out.append("job_start_threshold must be between 0 and 1")
        if self.persist_min < 1:
            out.append("persist_min must be at least 1")
        if not 1 <= self.hold_min <= self.max_hold_min:
            out.append("hold_min must be between 1 and max_hold_min")
        if self.max_hold_min > 240:
            out.append("max_hold_min may not exceed 240 minutes")
        if self.max_holds_per_hour < 0:
            out.append("max_holds_per_hour may not be negative")
        if not 0 <= self.max_held_share <= 0.25:
            out.append("max_held_share must be between 0 and 0.25")
        if self.cooldown_min < 0:
            out.append("cooldown_min may not be negative")
        if self.rack_alarm_nodes < 2:
            out.append("rack_alarm_nodes must be at least 2")
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d["protected_qos"] = sorted(self.protected_qos)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Limits:
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown limits: {', '.join(sorted(unknown))}")
        d = dict(d)
        if "protected_qos" in d:
            d["protected_qos"] = frozenset(int(q) for q in d["protected_qos"])
        return cls(**d)
