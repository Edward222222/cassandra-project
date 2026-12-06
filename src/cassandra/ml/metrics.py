"""How models are scored: forecast accuracy and warning quality.

Accuracy is the mean absolute error of the predicted temperature, overall and
when the node is hot. Warning quality asks the operational question: of the
threshold events today's alert fires on, how many did a model warn about in
time, how early, and how many of its alarms were false.
"""
from __future__ import annotations

import numpy as np

from cassandra.config import THRESHOLD_C
from cassandra.data.summary import QUIET_MIN, alert_starts

EARLY_MIN = 5  # a warning this many minutes ahead leaves time for the rule layer to act
HOT_C = 70.0  # "hot": the actual temperature h minutes ahead is at least 70 C


def mae(pred, y, mask=None) -> float:
    """Mean absolute error, optionally only where ``mask`` is True (NaN if nothing selected)."""
    err = np.abs(np.asarray(pred, dtype=np.float64) - np.asarray(y, dtype=np.float64))
    if mask is not None:
        err = err[mask]
    return float(err.mean()) if err.size else float("nan")


def accuracy(pred_change, true_change, now, hot_c: float = HOT_C) -> dict:
    """Error in C overall and when the future temperature is at least ``hot_c``."""
    hot = (np.asarray(now) + np.asarray(true_change)) >= hot_c
    return {
        "error_c": mae(pred_change, true_change),
        "error_hot_c": mae(pred_change, true_change, hot),
        "hot_share": float(hot.mean()),
        "samples": int(len(hot)),
    }


def warning_scores(warn, temp, horizon: int, quiet: int = QUIET_MIN,
                   early_min: int = EARLY_MIN, level: float = THRESHOLD_C) -> dict:
    """Score warnings on a block of shape (nodes, minutes).

    ``warn`` is True where a model says the node will reach 75 C within ``horizon``
    minutes; warnings while the node is already at 75 C do not count. ``temp`` is
    the actual GPU temperature on the same block. ``level`` is the threshold that
    defines an event (75 C unless a study changes it).

    * Events are threshold crossings after ``quiet`` minutes below 75 C (what
      today's alert fires on), counted only where the ``horizon`` minutes before
      them lie inside the block.
    * An event is warned if a warning fell in the ``horizon`` minutes before it;
      the lead time is how early the first of those warnings came.
    * An alarm is the first minute of a run of warnings. It is correct if the node
      reaches 75 C within ``horizon`` minutes; alarms too near the end of the block
      to check are left out.
    """
    temp = np.asarray(temp)
    hot = np.nan_to_num(temp, nan=-np.inf) >= level
    warn = np.asarray(warn, dtype=bool) & ~hot
    n_min = temp.shape[1]

    starts = alert_starts(hot, quiet)
    starts[:, :horizon] = False
    en, ec = np.nonzero(starts)
    before = np.zeros((horizon, len(en)), dtype=bool)  # row k-1: warning k minutes before
    for k in range(1, horizon + 1):
        before[k - 1] = warn[en, ec - k]
    warned = before.any(axis=0)
    lead = np.where(warned, horizon - np.argmax(before[::-1], axis=0), 0)

    previous = np.zeros_like(warn)
    previous[:, 1:] = warn[:, :-1]
    alarm = warn & ~previous
    alarm[:, max(n_min - horizon, 0):] = False
    an, at = np.nonzero(alarm)
    reached = np.zeros(len(an), dtype=bool)
    for k in range(1, horizon + 1):
        reached |= hot[an, at + k]

    events, alarms, correct = len(en), len(an), int(reached.sum())
    days = n_min / 1440
    return {
        "events": events,
        "warned": int(warned.sum()),
        "warned_share": float(warned.mean()) if events else float("nan"),
        "warned_early_share": float((lead >= early_min).mean()) if events else float("nan"),
        "median_lead_min": float(np.median(lead[warned])) if warned.any() else float("nan"),
        "alarms": alarms,
        "correct_alarms": correct,
        "precision": correct / alarms if alarms else float("nan"),
        "false_alarms_per_day": (alarms - correct) / days if days else float("nan"),
    }
