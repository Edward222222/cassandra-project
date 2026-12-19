"""What the replay cost and what it achieved (#54, #55).

Job delay is estimated from the real job records: a job that started on a node while that
node was held would have had to wait until the hold ended. This is an upper bound, because
a real scheduler could start the job on another free node instead, and it ignores knock-on
effects (a delayed job changes what happens later), which historical data cannot show.
"""
from __future__ import annotations

import numpy as np

from cassandra.replay.engine import Replay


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
