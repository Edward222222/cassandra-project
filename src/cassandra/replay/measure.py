"""What the replay cost and what it achieved (#54, #55).

Job delay is estimated from the real job records: a job that started on a node while that
node was held would have had to wait until the hold ended. This is an upper bound, because
a real scheduler could start the job on another free node instead, and it ignores knock-on
effects (a delayed job changes what happens later), which historical data cannot show.
"""
from __future__ import annotations

import numpy as np

from cassandra.data import racks
from cassandra.data.summary import alert_starts
from cassandra.replay.engine import Replay
from cassandra.rules.engine import Action

LOOK_MIN = 15  # an action counts for an event if it came in the 15 minutes before


def job_delay(rep: Replay, n_starts: int, n_days: float, period_end: int) -> dict:
    """Jobs that would have waited, how long, and how much node time was held (#54)."""
    waits = np.array([w["wait_min"] for w in rep.waits], float)
    holds = [d for d in rep.decisions if d.until is not None]
    held_min = sum(min(d.until, period_end) - d.minute for d in holds)
    return {
        "job_starts": int(n_starts),
        "jobs_waited": int(len(waits)),
        "jobs_waited_share": float(len(waits) / n_starts) if n_starts else float("nan"),
        "wait_mean_min": float(waits.mean()) if len(waits) else 0.0,
        "wait_median_min": float(np.median(waits)) if len(waits) else 0.0,
        "wait_total_hours": float(waits.sum() / 60),
        "node_hours_held": float(held_min / 60),
        "node_hours_held_share": float(held_min / (n_days * 1440 * 980)),
    }


def summary(rep: Replay, temp: np.ndarray, prob: np.ndarray, n_days: float,
            threshold_c: float = 75.0) -> dict:
    """Actions taken against warnings raised and threshold events (#55).

    An event counts as acted on if its node was held at the crossing or a hold was decided
    in the 15 minutes before, or cooling was requested for its rack in those 15 minutes."""
    counts = {str(a): 0 for a in Action}
    triggers: dict[str, int] = {}
    for d in rep.decisions:
        counts[str(d.action)] += 1
        triggers[d.trigger] = triggers.get(d.trigger, 0) + 1
    hot = np.nan_to_num(temp, nan=-np.inf) >= threshold_c
    events = np.argwhere(alert_starts(hot))  # (node, offset) crossings after quiet minutes
    by_node: dict[int, list[int]] = {}
    by_rack: dict[int, list[int]] = {}
    any_node: dict[int, list[int]] = {}
    for d in rep.decisions:
        k = d.minute - rep.start
        if d.action == Action.HOLD:
            by_node.setdefault(d.node, []).append((k, d.until - rep.start))
        elif d.action == Action.COOL:
            by_rack.setdefault(d.rack, []).append(k)
        if d.node is not None:
            any_node.setdefault(d.node, []).append(k)

    def before(times, t):
        return any(t - LOOK_MIN <= x < t for x in times)

    def held(spans, t):  # a hold decided in the 15 minutes before, or still in place
        return any(a < t and (a >= t - LOOK_MIN or b > t) for a, b in spans)

    acted = flagged = 0
    for n, t in events:
        n, t = int(n), int(t)
        if held(by_node.get(n, []), t) or before(by_rack.get(int(racks.rack_of(n)), []), t):
            acted += 1
        elif before(any_node.get(n, []), t):
            flagged += 1
    warned = 0
    p = np.nan_to_num(np.asarray(prob, np.float32), nan=0.0) >= rep.limits.warn_threshold
    for n, t in events:
        if p[n, max(0, t - LOOK_MIN):t].any():
            warned += 1
    holds = [d for d in rep.decisions if d.action == Action.HOLD]
    useful = sum(1 for d in holds
                 if hot[d.node, d.minute - rep.start:d.until - rep.start].any())
    n_ev = len(events)
    return {
        "days": n_days,
        "actions": counts,
        "actions_per_day": {k: v / n_days for k, v in counts.items()},
        "triggers": triggers,
        "events": n_ev,
        "events_with_action": acted,
        "events_with_action_share": acted / n_ev if n_ev else float("nan"),
        "events_flagged_only": flagged,
        "events_warned": warned,
        "events_warned_share": warned / n_ev if n_ev else float("nan"),
        "holds_where_node_reached_75": useful,
        "holds_where_node_reached_75_share": useful / len(holds) if holds else float("nan"),
    }
