"""Step through a period minute by minute, as if it were live (#53).

At each minute the rule engine sees only that minute's warning probabilities and
temperatures and the job starts happening then; it never sees later data and nothing is
retrained. The replay records every decision and, for each real job start, whether the node
was held at that moment (so the job would have had to wait).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from cassandra.rules.engine import Decision, JobStart, RuleEngine
from cassandra.rules.limits import Limits


@dataclass
class Replay:
    limits: Limits
    start: int                                   # first minute on the store's timeline
    decisions: list[Decision] = field(default_factory=list)
    waits: list[dict] = field(default_factory=list)  # job starts that met a hold


def run(limits: Limits, start: int, temp: np.ndarray, prob: np.ndarray,
        starts: pd.DataFrame) -> Replay:
    """``temp`` and ``prob`` are (nodes, minutes) from ``start``; ``starts`` has node,
    minute (on the store's timeline), risk and qos for every job start in the period."""
    eng = RuleEngine(limits, n_nodes=temp.shape[0])
    rep = Replay(limits, start)
    by_minute = {m: g for m, g in starts.groupby("minute")}
    for k in range(temp.shape[1]):
        minute = start + k
        g = by_minute.get(minute)
        js = [] if g is None else [JobStart(int(n), float(r), None if np.isnan(q) else float(q))
                                   for n, r, q in zip(g["node"], g["risk"], g["qos"], strict=True)]
        rep.decisions += eng.step(minute, temp[:, k], prob[:, k].astype(np.float32), js)
        for s in js:  # a job starting on a held node would have waited for the hold to end
            end = eng.state.held_until.get(s.node, -1)
            if end > minute:
                rep.waits.append({"node": s.node, "minute": minute, "wait_min": end - minute})
    return rep
