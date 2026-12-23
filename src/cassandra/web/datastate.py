"""Telling apart the kinds of missing data (#128).

On Marconi100 a missing reading means different things, and each needs a different
message on screen (measured on the test period):

- feed down: most nodes silent in the same minute, so the monitoring itself has stopped,
  not the hardware. The dashboard falls back to the threshold alert only;
- node silent: every sensor on one node missing, so the node is down, rebooting or
  unreachable;
- partial: some of a node's sensors missing while others report (typically GPU
  temperatures and power gone, fans and inlet air still there);
- sensor unavailable: a sensor that is rarely reported at all (CPU core temperature is
  missing about 60% of the time), shown as a dash with no alarm.

A missing reading is never shown as current: the screen gives the age of the last one.
"""
from __future__ import annotations

import numpy as np

FEED_DOWN_SHARE = 0.9      # at least this share of nodes silent in a minute: feed down
UNAVAILABLE_SHARE = 0.5    # a sensor missing at least this often in the last day: unavailable
CORE = ("gpu0_core_temp", "total_power", "fan0_0", "ambient")   # judged for node state

OK, SILENT, PARTIAL = "ok", "silent", "partial"
MISSING, UNAVAILABLE = "missing", "unavailable"


def feed_down(temp: np.ndarray) -> bool:
    """``temp``: one minute's GPU temperature for every node."""
    return bool(np.isnan(temp).mean() >= FEED_DOWN_SHARE)


def node_states(minute: dict[str, np.ndarray]) -> np.ndarray:
    """``minute``: one minute's readings of the CORE sensors, one array per sensor.
    Returns 'ok', 'silent' or 'partial' for every node."""
    gone = np.stack([np.isnan(minute[m]) for m in CORE])
    out = np.full(gone.shape[1], OK, dtype=object)
    out[gone.any(0)] = PARTIAL
    out[gone.all(0)] = SILENT
    return out


def sensor_state(history: np.ndarray) -> dict:
    """``history``: one sensor on one node over the last day, oldest first, ending now."""
    if not np.isnan(history[-1]):
        return {"state": OK, "minutes_since": 0}
    seen = np.flatnonzero(~np.isnan(history))
    since = int(len(history) - 1 - seen[-1]) if len(seen) else None
    state = UNAVAILABLE if np.isnan(history).mean() >= UNAVAILABLE_SHARE else MISSING
    return {"state": state, "minutes_since": since}
