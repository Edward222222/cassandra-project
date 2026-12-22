"""What the dashboard shows at the current minute (#127).

Every view is built at the clock's minute from readings, predictions and decisions at or
before it, so the dashboard can never show the future. The rule engine runs live: each call
first steps it through every minute since the last call, using that minute's warnings,
temperatures and job starts, and stores each decision. It takes no action while the
monitoring feed is down, and a node with no temperature reading cannot warn. Its state
(holds, cool-downs, the hourly budget, warning streaks) is saved after every step, so a
restart carries on exactly where it stopped. On the very first start it steps through the
period from its beginning.
"""
from __future__ import annotations

import json
import math
from collections import deque

import numpy as np

from cassandra import config
from cassandra.data import racks
from cassandra.rules.engine import JobStart, RuleEngine
from cassandra.rules.limits import Limits
from cassandra.rules.log import record
from cassandra.web import datastate
from cassandra.web.clock import Clock
from cassandra.web.db import Database
from cassandra.web.sources import HORIZONS, SHOWN, Sources

HISTORY_MIN = 180
SENSOR_DAY_MIN = 1440
CHUNK_MIN = 1440
COOLING_SHOWN_MIN = 30


def clean(values) -> list:
    """Floats rounded for display, with missing readings as None."""
    return [None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 3)
            for v in np.asarray(values, dtype=np.float64).tolist()]


class MinuteService:
    def __init__(self, sources: Sources, clock: Clock, db: Database):
        self.src, self.clock, self.db = sources, clock, db
        self.engine = RuleEngine(db.limits() or Limits())
        self.stepped: int | None = self._load_state()   # last minute the engine processed
        if self.stepped is not None and self.stepped > self.minute():
            # the clock was set back (development only): forget everything after it
            self.engine = RuleEngine(self.engine.limits)
            self.db.delete_after(self.minute())
            self.stepped = None

    # --- time ---------------------------------------------------------------------------
    def minute(self) -> int:
        """The clock's minute on the data timeline."""
        return self.src.store.minute(self.clock.data_time())

    def when(self, minute: int) -> str:
        return self.src.store.timestamp(minute).isoformat()

    def status(self) -> dict:
        m = self.minute()
        if m < 0:
            state = "before_data"
        elif m >= self.src.store.n_minutes:
            state = "end_of_data"
        else:
            state = "live"
        feed = (state == "live"
                and datastate.feed_down(self.src.store.window(config.TARGET, m, m + 1)[:, 0]))
        predictions = self.src.has_predictions(m) and not feed
        fallback = None
        if state == "live" and feed:
            fallback = "Monitoring feed down: threshold alert only"
        elif state == "live" and not predictions:
            fallback = "Predictions unavailable: threshold alert only"
        hot = 0
        if state == "live":
            temp = self.src.store.window(config.TARGET, m, m + 1)[:, 0]
            hot = int(np.sum(np.nan_to_num(temp) >= config.THRESHOLD_C))
        return {"time": self.when(m), "minute": m, "state": state,
                "feed": "down" if feed else "ok", "predictions": predictions,
                "fallback": fallback, "hot_nodes": hot,
                "mode": self.db.setting("mode") or "automatic",
                "model": self.src.model if predictions else None,
                "limits": self.engine.limits.to_dict()}

    # --- live rule engine ---------------------------------------------------------------
    def _save_state(self) -> None:
        s = self.engine.state
        nz = np.flatnonzero(self.engine.streak)
        self.db.save_setting("engine", json.dumps({
            "stepped": self.stepped,
            "held_until": s.held_until, "node_cooldown": s.node_cooldown,
            "rack_cooldown": s.rack_cooldown, "hold_starts": list(s.hold_starts),
            "streak": {int(n): int(self.engine.streak[n]) for n in nz}}))

    def _load_state(self) -> int | None:
        raw = self.db.setting("engine")
        if raw is None:
            return None
        d = json.loads(raw)
        s = self.engine.state
        s.held_until = {int(k): v for k, v in d["held_until"].items()}
        s.node_cooldown = {int(k): v for k, v in d["node_cooldown"].items()}
        s.rack_cooldown = {int(k): v for k, v in d["rack_cooldown"].items()}
        s.hold_starts = deque(d["hold_starts"])
        for n, v in d["streak"].items():
            self.engine.streak[int(n)] = v
        return d["stepped"]

    def advance(self) -> int:
        """Step the rule engine up to the clock's minute; returns that minute."""
        m = self.minute()
        if self.stepped is not None and m <= self.stepped:
            return m
        first = self.src.pred_start if self.stepped is None else self.stepped + 1
        logged = self.db.last_minute()
        hi_all = min(m, self.src.pred_stop - 1)
        p0, s = self.src.pred_start, self.src.starts
        for lo in range(max(first, p0), hi_all + 1, CHUNK_MIN):
            hi = min(lo + CHUNK_MIN - 1, hi_all)
            temp = self.src.store.window(config.TARGET, lo, hi + 1)
            prob = np.asarray(self.src.warn[15][:, lo - p0:hi + 1 - p0], dtype=np.float32)
            starts = s[(s["minute"] >= lo) & (s["minute"] <= hi)]
            by_minute = {k: g for k, g in starts.groupby("minute")}
            for k in range(hi - lo + 1):
                minute = lo + k
                if datastate.feed_down(temp[:, k]):
                    continue                 # no fresh data: no action, threshold alert only
                p = prob[:, k]
                p[np.isnan(temp[:, k])] = 0  # a node with no temperature now cannot warn
                g = by_minute.get(minute)
                js = [] if g is None else [
                    JobStart(int(n), float(r), None if np.isnan(q) else float(q))
                    for n, r, q in zip(g["node"], g["risk"], g["qos"], strict=True)]
                made = self.engine.step(minute, temp[:, k], p, js)
                if made and (logged is None or minute > logged):
                    self.db.add_decisions([record(d, self.engine.limits, self.when(minute))
                                           for d in made])
        self.stepped = m
        self._save_state()
        return m

    # --- views --------------------------------------------------------------------------
    def fleet(self) -> dict:
        m = self.advance()
        out = {"time": self.when(m), "minute": m}
        now = {metric: self.src.store.window(metric, m, m + 1)[:, 0] for metric in datastate.CORE}
        for metric, values in now.items():
            out[metric] = clean(values)
        down = datastate.feed_down(now[config.TARGET])
        out["feed"] = "down" if down else "ok"
        states = datastate.node_states(now)
        out["node_state"] = states.tolist()
        out["node_state_counts"] = {s: int((states == s).sum())
                                    for s in (datastate.OK, datastate.PARTIAL, datastate.SILENT)}
        out["warn15"] = (clean(self.src.warn[15][:, m - self.src.pred_start])
                         if self.src.has_predictions(m) else None)
        held = {n: end for n, end in self.engine.state.held_until.items() if end > m}
        out["held"] = [{"node": n, "until": self.when(end)} for n, end in sorted(held.items())]
        recent = self.db.decisions(m, limit=500, since=m - COOLING_SHOWN_MIN + 1,
                                   action="request cooling")
        out["cooling_racks"] = sorted({d["rack"] for d in recent})
        out["holds_last_hour"] = self.db.counts(m, since=m - 59).get("hold node", 0)
        return out

    def node(self, node: int, minutes: int = HISTORY_MIN) -> dict:
        if not 0 <= node < config.N_NODES:
            raise ValueError(f"no node {node}")
        m = self.advance()
        lo = m - minutes + 1
        mins = np.arange(lo, m + 1)
        nodes = np.full(mins.shape, node)
        out = {"node": node, "rack": int(racks.rack_of(node)), "minute": m, "time": self.when(m),
               "times": [self.when(t) for t in mins], "readings": {}}
        for metric in SHOWN:
            out["readings"][metric] = clean(self.src.store.values(metric, nodes, mins))
        day = np.arange(max(0, m - SENSOR_DAY_MIN + 1), m + 1)   # only minutes with data
        out["sensors"] = {metric: datastate.sensor_state(
            self.src.store.values(metric, np.full(day.shape, node), day)) for metric in SHOWN}
        now = {metric: np.array([out["readings"][metric][-1] if out["readings"][metric][-1]
                                 is not None else np.nan]) for metric in datastate.CORE}
        out["node_state"] = datastate.node_states(now)[0]
        temp_now = out["readings"][config.TARGET][-1]
        inside = (mins >= self.src.pred_start) & (mins < self.src.pred_stop)
        out["warn"], out["forecast"], out["forecast_as_issued"] = {}, {}, {}
        for h in HORIZONS:
            w = np.full(mins.shape, np.nan)
            w[inside] = self.src.warn[h][node, mins[inside] - self.src.pred_start]
            out["warn"][h] = clean(w)
            # forecasts are changes from the temperature when made; add that temperature back
            made = mins - h
            ok = (made >= self.src.pred_start) & (made < self.src.pred_stop)
            issued = np.full(mins.shape, np.nan)
            base = self.src.store.values(config.TARGET, nodes[ok], made[ok])
            issued[ok] = base + self.src.change[h][node, made[ok] - self.src.pred_start]
            out["forecast_as_issued"][h] = clean(issued)
            if temp_now is None or not self.src.has_predictions(m):
                out["forecast"][h] = None
            else:
                change = float(self.src.change[h][node, m - self.src.pred_start])
                out["forecast"][h] = round(temp_now + change, 2)
        out["decisions"] = self.db.decisions(m, limit=20, node=node)
        until = self.engine.state.held_until.get(node, -1)
        out["held_until"] = self.when(until) if until > m else None
        return out

    def alerts(self) -> dict:
        """Nodes warning now, one alert per warning episode, with what operators did. A node
        still below 75 C is a warning; one already at it is hot (the threshold alert)."""
        m = self.advance()
        out = {"minute": m, "time": self.when(m), "alerts": []}
        if not self.src.has_predictions(m):
            return out
        streak = self.engine.streak
        nodes = np.flatnonzero(streak > 0)
        keys = [(int(n), m - int(streak[n]) + 1) for n in nodes]
        states = self.db.alert_states(keys)
        temp = self.src.store.window(config.TARGET, m, m + 1)[:, 0]
        prob = self.src.warn[15][:, m - self.src.pred_start]
        for n, start in keys:
            st = states.get((n, start), {})
            if st.get("snooze_until") is not None and st["snooze_until"] > m:
                status = "snoozed"
            else:
                status = st.get("status") or "open"
            # an action just before the warning began (a hold for a risky job start) counts too
            last = self.db.decisions(m, limit=1, node=n,
                                     since=start - self.engine.limits.max_hold_min)
            hot = not np.isnan(temp[n]) and temp[n] >= config.THRESHOLD_C
            out["alerts"].append({
                "kind": "hot" if hot else "warning",
                "node": n, "rack": int(racks.rack_of(n)), "since": self.when(start),
                "start_minute": start, "minutes": m - start + 1,
                "temp": None if np.isnan(temp[n]) else round(float(temp[n]), 1),
                "probability": round(float(prob[n]), 3), "status": status,
                "assignee": st.get("assignee"),
                "action": last[0]["action"] if last else None,
                "action_time": last[0]["time"] if last else None,
                "reason": last[0]["reason"] if last else None})
        # open warnings first (still time to act), then hot nodes, most likely first
        out["alerts"].sort(key=lambda a: (a["status"] != "open", a["kind"] != "warning",
                                          -a["probability"]))
        return out

    def update_alert(self, node: int, start: int, by: str, action: str,
                     assignee: str | None = None, snooze_min: int = 30) -> None:
        m = self.advance()
        if start > m:
            raise ValueError("alert starts after the clock")
        if action == "acknowledge":
            self.db.set_alert(node, start, by, status="acknowledged")
        elif action == "reopen":
            self.db.set_alert(node, start, by, status="open")
        elif action == "assign":
            self.db.set_alert(node, start, by, assignee=assignee or by)
        elif action == "snooze":
            self.db.set_alert(node, start, by, snooze_until=m + snooze_min)
        else:
            raise ValueError(f"unknown action {action}")

    def decisions(self, limit: int = 100, action: str | None = None,
                  node: int | None = None, rack: int | None = None) -> dict:
        m = self.advance()
        return {"minute": m, "time": self.when(m),
                "counts": self.db.counts(m),
                "decisions": self.db.decisions(m, limit=limit, action=action, node=node, rack=rack)}
