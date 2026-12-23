"""History and reports (#130): what happened and what Cassandra did, from 11 January to now.

Every figure uses the same definitions as the final test (``ml.metrics.warning_scores``):
an event is a crossing of 75 C after 10 quiet minutes; it was warned if a warning fell in
the 15 minutes before it, and the lead time is how early the first of those came; an alarm
is the first minute of a run of warnings, and it was right if the node reached 75 C within
15 minutes. Here each figure is kept per day, so finished days are worked out once and
saved, and only today is recomputed. Nothing after the clock is read: alarms from the last
15 minutes are left out until they can be checked.

Each event is also put in one of four groups by what the rules did, as in the replay:
acted (the node was held at the crossing, or a hold or a cooling request for its rack came
in the 15 minutes before), flagged (only a flag), warned but no action, or missed.
"""
from __future__ import annotations

import numpy as np

from cassandra import config
from cassandra.data import racks
from cassandra.data.summary import alert_starts

HORIZON = 15
QUIET = 10
EARLY = 5
CONTEXT = HORIZON + QUIET
ALERTS = {"alert70": 70.0, "alert72": 72.0}
GPU_TEMPS = ("gpu0_core_temp", "gpu1_core_temp", "gpu3_core_temp", "gpu4_core_temp")
MAX_CLOCK_MHZ, BUSY_GPU_W, REDUCED_SHARE = 1530, 150, 0.98
RESPONSES = ("acted", "flagged", "warned", "missed")


def _alarm_counts(warn, hot, lo_k, hi_k):
    """Alarms starting in columns [lo_k, hi_k) of the block and how many were right."""
    prev = np.zeros_like(warn)
    prev[:, 1:] = warn[:, :-1]
    alarm = warn & ~prev
    alarm[:, :lo_k] = False
    alarm[:, hi_k:] = False
    an, at = np.nonzero(alarm)
    right = np.zeros(len(an), dtype=bool)
    for k in range(1, HORIZON + 1):
        ok = at + k < hot.shape[1]
        right[ok] |= hot[an[ok], at[ok] + k]
    return len(an), int(right.sum())


def _warned(warn, en, ec):
    before = np.zeros((HORIZON, len(en)), dtype=bool)
    for k in range(1, HORIZON + 1):
        before[k - 1] = warn[en, ec - k]
    warned = before.any(axis=0)
    lead = np.where(warned, HORIZON - np.argmax(before[::-1], axis=0), 0)
    return warned, lead


def period_stats(src, decisions: list[dict], warn_at: float, lo: int, hi: int, clock: int) -> dict:
    """Figures for minutes [lo, hi), using readings up to ``clock`` only."""
    hi = min(hi, clock + 1)
    b0, b1 = max(0, lo - CONTEXT), min(clock + 1, hi + HORIZON)   # look back for context
    temp = src.store.window(config.TARGET, b0, b1)
    hot = np.nan_to_num(temp, nan=-np.inf) >= config.THRESHOLD_C
    p0 = src.pred_start
    prob = np.zeros(temp.shape, np.float32)
    a, b = max(b0, p0), min(b1, src.pred_stop)
    if a < b:
        prob[:, a - b0:b - b0] = np.asarray(src.warn[15][:, a - p0:b - p0], dtype=np.float32)
    cass = (prob >= warn_at) & ~hot
    lo_k, hi_k = lo - b0, hi - b0
    check_k = min(hi_k, clock + 1 - HORIZON - b0)           # alarms that can be checked by now

    starts = alert_starts(hot, QUIET)
    starts[:, :lo_k] = False
    starts[:, hi_k:] = False
    starts[:, :HORIZON] = False
    en, ec = np.nonzero(starts)
    out = {"minutes": int(hi - lo), "events": len(en)}
    warned, lead = _warned(cass, en, ec)
    out["cassandra"] = {"warned": int(warned.sum()), "early": int((lead >= EARLY).sum()),
                        "lead_hist": np.bincount(lead[warned], minlength=HORIZON + 1)[1:].tolist()}
    out["cassandra"]["alarms"], out["cassandra"]["right"] = _alarm_counts(cass, hot, lo_k, check_k)
    for name, level in ALERTS.items():
        w = (np.nan_to_num(temp, nan=-np.inf) >= level) & ~hot
        ww, ll = _warned(w, en, ec)
        alarms, right = _alarm_counts(w, hot, lo_k, check_k)
        out[name] = {"warned": int(ww.sum()), "early": int((ll >= EARLY).sum()),
                     "lead_hist": np.bincount(ll[ww], minlength=HORIZON + 1)[1:].tolist(),
                     "alarms": alarms, "right": right}

    # what the rules did about each event
    holds, cool, flags = {}, {}, {}
    actions = {"hold node": 0, "request cooling": 0, "flag": 0}
    held_min = 0
    for d in decisions:
        if lo <= d["minute"] < hi:
            actions[d["action"]] = actions.get(d["action"], 0) + 1
        if d["action"] == "hold node":
            holds.setdefault(d["node"], []).append((d["minute"], d["hold_until_minute"]))
            held_min += max(0, min(d["hold_until_minute"], hi) - max(d["minute"], lo))
        elif d["action"] == "request cooling":
            cool.setdefault(d["rack"], []).append(d["minute"])
        elif d["action"] == "flag":
            flags.setdefault(d["node"], []).append(d["minute"])
    resp = dict.fromkeys(RESPONSES, 0)
    for n, k, w in zip(en.tolist(), ec.tolist(), warned.tolist(), strict=True):
        t = b0 + k
        if (any(s < t and (s >= t - HORIZON or u > t) for s, u in holds.get(n, []))
                or any(t - HORIZON <= s < t for s in cool.get(int(racks.rack_of(n)), []))):
            resp["acted"] += 1
        elif any(t - HORIZON <= s < t for s in flags.get(n, [])):
            resp["flagged"] += 1
        else:
            resp["warned" if w else "missed"] += 1
    out["responses"], out["actions"] = resp, actions
    out["node_hours_held"] = round(held_min / 60, 2)

    # jobs that started on a held node, and how long they waited
    s = src.starts
    st = s[(s["minute"] >= lo) & (s["minute"] < hi)]
    waits = []
    for n, minute in zip(st["node"].to_numpy(), st["minute"].to_numpy(), strict=True):
        for a_, u in holds.get(int(n), []):
            if a_ <= minute < u:
                waits.append(int(u - minute))
                break
    out["job_starts"], out["jobs_waited"] = len(st), len(waits)
    out["wait_hist"] = np.bincount(np.clip(np.asarray(waits, int), 0, 60), minlength=61).tolist()

    # where and when it ran hot, and heat exposure per GPU
    inside = hot[:, lo_k:hi_k]
    out["rack_hot_min"] = inside.reshape(49, 20, -1).sum((1, 2)).tolist()
    hours = (np.arange(lo, hi) + src.store.start.hour * 60 + src.store.start.minute) % 1440 // 60
    by_hour = np.bincount(hours, weights=inside.sum(0), minlength=24)
    out["hour_hot_min"] = by_hour.astype(int).tolist()
    exposure = np.zeros((config.N_NODES, 4), np.int32)
    for g, metric in enumerate(GPU_TEMPS):
        t = src.store.window(metric, lo, hi)
        exposure[:, g] = (np.nan_to_num(t, nan=-np.inf) >= config.THRESHOLD_C).sum(1)
    out["gpu_hot_min"] = exposure.tolist()

    # GPU clocks while busy (Ganglia reports only part of the time)
    busy = reduced = 0
    for g in range(4):
        c = src.store.window(f"Gpu{g}_sm_clock", lo, hi)
        p = src.store.window(f"Gpu{g}_power_usage", lo, hi)
        is_busy = ~np.isnan(c) & (np.nan_to_num(p) >= BUSY_GPU_W)
        busy += int(is_busy.sum())
        reduced += int((is_busy & (c < REDUCED_SHARE * MAX_CLOCK_MHZ)).sum())
    out["gpu_busy_min"], out["gpu_reduced_min"] = busy, reduced
    return out


def combine(parts: list[dict]) -> dict:
    """Add per-day figures together."""
    if not parts:
        return {}
    out = {"minutes": 0, "events": 0, "job_starts": 0, "jobs_waited": 0, "node_hours_held": 0.0,
           "gpu_busy_min": 0, "gpu_reduced_min": 0}
    for p in parts:
        for k in out:
            out[k] += p[k]
    for name in ("cassandra", *ALERTS):
        out[name] = {k: sum(p[name][k] for p in parts)
                     for k in ("warned", "early", "alarms", "right")}
        out[name]["lead_hist"] = np.sum([p[name]["lead_hist"] for p in parts], axis=0).tolist()
    for key in ("responses", "actions"):
        out[key] = {k: sum(p[key].get(k, 0) for p in parts) for k in parts[0][key]}
    for key in ("wait_hist", "rack_hot_min", "hour_hot_min", "gpu_hot_min"):
        out[key] = np.sum([p[key] for p in parts], axis=0).tolist()
    out["node_hours_held"] = round(out["node_hours_held"], 1)
    return out


def summary(total: dict) -> dict:
    """Shares and rates for display, from added-up counts."""
    ev, days = total["events"], total["minutes"] / 1440
    def rates(x):
        hist = np.array(x["lead_hist"])
        median = None
        if hist.sum():
            median = int(np.searchsorted(np.cumsum(hist), (hist.sum() + 1) / 2) + 1)
        return {"recall": x["warned"] / ev if ev else None,
                "recall_early": x["early"] / ev if ev else None,
                "median_lead_min": median,
                "precision": x["right"] / x["alarms"] if x["alarms"] else None,
                "false_alarms_per_day": (x["alarms"] - x["right"]) / days if days else None}
    out = {name: rates(total[name]) for name in ("cassandra", *ALERTS)}
    out["alert75"] = {"recall": 0.0, "recall_early": 0.0, "median_lead_min": None,
                      "precision": None, "false_alarms_per_day": 0.0}
    return out
