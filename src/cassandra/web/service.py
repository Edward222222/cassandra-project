"""What the dashboard shows at the current minute (#127).

Every view is built at the clock's minute from readings, predictions and decisions at or
before it, so the dashboard can never show the future. The rule engine runs live: each call
first steps it through every minute since the last call, using that minute's warnings,
temperatures and job starts, and stores each decision. It takes no action while the
monitoring feed is down, and a node with no temperature reading cannot warn. It leaves alone
nodes an operator excluded, racks under maintenance and nodes Nagios shows as drained or
down; in advisory and monitor mode it proposes or records actions instead of applying them.
Its state (holds, cool-downs, the hourly budget, warning streaks) is saved after every step, so a
restart carries on exactly where it stopped. On the very first start it steps through the
period from its beginning.
"""
from __future__ import annotations

import json
import math
from collections import deque
from datetime import UTC, datetime

import numpy as np
import pandas as pd

import cassandra
from cassandra import config
from cassandra.data import racks
from cassandra.ml.features import FEATURES
from cassandra.rules import checks
from cassandra.rules.engine import Action, Decision, JobStart, RuleEngine
from cassandra.rules.limits import Limits
from cassandra.rules.log import record
from cassandra.web import datastate, history
from cassandra.web.clock import Clock, parse
from cassandra.web.controls import PROPOSAL_TTL_MIN, Controls
from cassandra.web.db import Database
from cassandra.web.sources import GANGLIA, HORIZONS, SHOWN, Sources

HISTORY_MIN = 180
JOBS_BACK_MIN = 1440
MAX_CLOCK_MHZ = 1530      # V100 maximum boost clock
BUSY_GPU_W = 150          # a GPU drawing more than this is doing work
REDUCED_SHARE = 0.98      # busy and below this share of the maximum clock: reduced
GPU_RECENT_MIN = 10        # Ganglia readings older than this are not shown
NAGIOS_EVERY_MIN = 15     # Nagios checks every node every 15 minutes
SERIES_MIN = 360          # machine-wide charts on Fleet: last 6 hours
FEED_SHOWN = 12
HANDOVER_MIN = 480       # shift handover: the last 8 hours
PERIODS = {"all": None, "7d": 7 * 1440, "today": None}
ASHRAE_INLET_C = 27       # top of the ASHRAE recommended inlet range (18-27 C)
FACILITY_STALE_MIN = 15      # a facility reading older than this is not shown as current
FACILITY_STEP_MIN = 5        # facility charts: five-minute averages
AIR_UNIT_IDLE_DELTA_C = 1.0  # air leaving within 1 C of the air coming in: little cooling
LOOPS = ("Q101", "Q102")
AIR_UNITS = tuple(f"cdz{k}" for k in range(1, 7))
HALL_BACK_MIN = 7 * 1440    # the data hall can look back a week
TUNE_REPORT = config.REPO_ROOT / "reports" / "evaluation_tune.json"
CAL_EDGES = (0.0, 0.05, 0.15, 0.25, 0.35, 0.5, 0.7, 1.0)
TRAIN_FROM = "2021-10-01T00:00+00:00"   # the final models' training months
TRAIN_TO = "2022-01-11T00:00+00:00"
DRIFT_METRICS = (("gpu0_core_temp", "GPU temperature"), ("total_power", "node power"),
                 ("fan0_0", "fan speed"), ("ambient", "inlet air"))
DRIFT_NODES = np.arange(10, 980, 20)                # one node per rack (slot 11)
DRIFT_EVERY_MIN = 10
DRIFT_MIN_SAMPLES = 200
HALL_SPANS = {"1h": (60, 1), "6h": (360, 5), "24h": (1440, 10), "7d": (HALL_BACK_MIN, 60)}
ALARM_NAMES = {"alarm": "loop alarm", "alarm_supply_high": "supply water too warm",
               "alarm_return_high": "return water too warm", "alarm_flow_low": "flow too low"}

SENSOR_DAY_MIN = 1440
CHUNK_MIN = 1440
COOLING_SHOWN_MIN = 30


def bin_shares(values: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Share of values in each bin; values outside the edges count in the end bins."""
    return np.histogram(np.clip(values, edges[0], edges[-1]), edges)[0] / max(1, values.size)


def datastate_down(temp: np.ndarray) -> np.ndarray:
    """Per minute: is the monitoring feed down (so a hot-node count would be meaningless)?"""
    return np.array([datastate.feed_down(temp[:, k]) for k in range(temp.shape[1])], bool)


def clean(values) -> list:
    """Floats rounded for display, with missing readings as None."""
    return [None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 3)
            for v in np.asarray(values, dtype=np.float64).tolist()]


class MinuteService:
    def __init__(self, sources: Sources, clock: Clock, db: Database):
        self.src, self.clock, self.db = sources, clock, db
        self.controls = Controls(db)
        self._hot_days: dict[int, tuple[np.ndarray, int]] = {}   # data hall timeline
        self._reference: dict | None = sources.reference   # training-month input statistics
        self.started = datetime.now(UTC)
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
        if m < getattr(self.src.store, "first_minute", 0):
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
        last = None if state == "before_data" else self.when(min(m, self.src.store.n_minutes - 1))
        pack = (None if self.src.pack is None else
                {"start": self.when(self.src.pack["start_minute"]),
                 "stop": self.when(self.src.pack["stop_minute"] - 1)})
        return {"time": self.when(m), "minute": m, "state": state, "last_reading": last,
                "pack": pack,
                "feed": "down" if feed else "ok", "predictions": predictions,
                "fallback": fallback, "hot_nodes": hot,
                "mode": self.controls.mode,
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
        """Step the rule engine up to the clock's minute; returns the minute the views show
        (the clock's, or the last minute of data once the data has ended)."""
        m = self.minute()
        if self.stepped is not None and m <= self.stepped:
            return min(m, self.src.store.n_minutes - 1)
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
                skip, skip_racks = self.controls.skipped(minute, self.src.out_of_service(minute))
                for r in skip_racks:
                    p[r * 20:(r + 1) * 20] = 0
                if skip:
                    p[list(skip)] = 0         # excluded, drained or down: the rules leave it
                g = by_minute.get(minute)
                js = [] if g is None else [
                    JobStart(int(n), float(r), None if np.isnan(q) else float(q))
                    for n, r, q in zip(g["node"], g["risk"], g["qos"], strict=True)
                    if int(n) not in skip and int(n) // 20 not in skip_racks]
                made = self.engine.step(minute, temp[:, k], p, js)
                mode = self.controls.mode
                if made and (logged is None or minute > logged):
                    rows = []
                    for d, action in self.controls.hold_back(made, self.engine, mode):
                        row = record(d, self.engine.limits, self.when(minute))
                        if action != row["action"]:
                            row["action"], row["hold_until_minute"] = action, None
                            if mode == "advisory":
                                self.db.queue_add(minute, minute + PROPOSAL_TTL_MIN,
                                                  d.action.value, d.node, d.rack, d.trigger,
                                                  d.reason)
                        rows.append(row)
                    self.db.add_decisions(rows)
                elif made and mode != "automatic":
                    self.controls.hold_back(made, self.engine, mode)
        self.stepped = m
        self._save_state()
        return min(m, self.src.store.n_minutes - 1)   # past the end: show the last minute

    def warm(self) -> None:
        """Read the last day of every sensor once, so the first views are not slowed by
        reading 980 separate places on disk per sensor (the grids are stored node by node)."""
        m = self.minute()
        if 0 <= m < self.src.store.n_minutes:
            for metric in SHOWN + GANGLIA:
                self.src.store.window(metric, max(0, m - SENSOR_DAY_MIN + 1), m + 1)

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
        out["health"] = self.health(m)
        out["allocated"] = (None if self.src.job_index is None
                            else (np.asarray(self.src.job_index[:, m]) >= 0).astype(int).tolist())
        out["series"] = self._series(m)
        out["recent_actions"] = self.db.decisions(m, limit=FEED_SHOWN)
        return out

    # --- model and system health (#134) ----------------------------------------------------
    def model(self) -> dict:
        """What the models are and how they were checked before release (the tuning days),
        how they are doing now (only from data up to the clock), whether today's inputs still
        look like the training months, and the health of this server."""
        m = self.advance()
        out = {"time": self.when(m), "minute": m, "card": self._model_card(),
               "validation": self._validation()}
        out["live"] = {p: self.history(p).get("rates") for p in ("today", "7d")}
        out["calibration"] = self._calibration(m)
        out["drift"] = self._drift(m)
        out["system"] = self._system(m)
        return out

    def _model_card(self) -> dict:
        return {"name": self.src.model, "trained": "1 Oct 2021 to 10 Jan 2022",
                "horizons_min": list(HORIZONS),
                "outputs": ["chance of reaching 75 °C within 5, 10 and 15 minutes",
                            "forecast change in GPU temperature 5, 10 and 15 minutes ahead"],
                "kind": "gradient-boosted trees (LightGBM), one model per output and horizon",
                "inputs": [{"name": k, "about": v} for k, v in FEATURES.items()],
                "warn_threshold": self.engine.limits.warn_threshold,
                "retrained_while_running": False}

    def _validation(self) -> dict | None:
        """The tuning-day evaluation (1-10 Jan 2022): what was known when the models went live."""
        if not TUNE_REPORT.exists():
            return None
        r = json.loads(TUNE_REPORT.read_text())
        rows = []
        for h, v in r["horizons"].items():
            acc, warns = v["accuracy"], v["warnings"]
            name = next(k for k in warns if k.startswith("warning classifier"))
            w, a70 = warns[name], warns["alert at 70 C"]
            rows.append({"horizon_min": int(h), "events": w["events"],
                         "error_c": acc["gbm"]["error_c"],
                         "persistence_error_c": acc["persistence"]["error_c"],
                         "classifier": name.replace("warning classifier ", ""),
                         "recall": w["warned_share"], "recall_early": w["warned_early_share"],
                         "median_lead_min": w["median_lead_min"], "precision": w["precision"],
                         "false_alarms_per_day": w["false_alarms_per_day"],
                         "alert70": {"recall": a70["warned_share"], "precision": a70["precision"],
                                     "false_alarms_per_day": a70["false_alarms_per_day"]}})
        return {"period": r["period"], "commit": r["commit"], "rows": rows}

    def _calibration(self, m: int) -> dict | None:
        """Over the last day that is complete (each minute's next 15 minutes have happened):
        for each band of predicted chance, how often the node really reached 75 C."""
        h = 15
        hi = m - h                       # last minute whose outcome is known
        lo = max(self.src.pred_start, hi - SENSOR_DAY_MIN + 1)
        if hi < lo or not self.src.has_predictions(hi):
            return None
        p = np.asarray(self.src.warn[h][:, lo - self.src.pred_start:hi + 1 - self.src.pred_start],
                       dtype=np.float32)
        temp = self.src.store.window(config.TARGET, lo + 1, hi + h + 1)
        reached = np.zeros(p.shape, bool)
        hot = np.nan_to_num(temp) >= config.THRESHOLD_C
        for k in range(h):
            reached |= hot[:, k:k + p.shape[1]]
        known = ~np.isnan(p) & ~np.isnan(temp[:, h - 1:h - 1 + p.shape[1]])
        bands = []
        for a, b in zip(CAL_EDGES[:-1], CAL_EDGES[1:], strict=True):
            sel = known & (p >= a) & (p < b if b < 1 else p <= b)
            n = int(sel.sum())
            bands.append({"from": a, "to": b, "n": n,
                          "predicted": float(p[sel].mean()) if n else None,
                          "observed": float(reached[sel].mean()) if n else None})
        return {"from": self.when(lo), "to": self.when(hi), "horizon_min": h, "bands": bands}

    def _drift(self, m: int) -> list[dict]:
        """Population stability index of each main input, last 24 h against the training
        months, on one node per rack every 10 minutes. Under 0.1 stable, 0.1-0.25 some change,
        over 0.25 a large change."""
        if self._reference is None:
            self._reference = self._training_reference()
        out = []
        lo = max(0, m - SENSOR_DAY_MIN + 1)
        for metric, label in DRIFT_METRICS:
            ref = self._reference.get(metric)
            now = self._sample(metric, lo, m + 1)
            row = {"metric": metric, "label": label, "psi": None, "n_now": int(now.size)}
            if ref is not None and now.size >= DRIFT_MIN_SAMPLES:
                share = np.clip(bin_shares(now, np.array(ref["edges"])), 1e-4, None)
                expected = np.clip(np.array(ref.get("shares", share)), 1e-4, None)
                row["psi"] = round(float(np.sum((share - expected) * np.log(share / expected))), 3)
                row["training"] = ref["quartiles"]
                row["now"] = [round(float(v), 1) for v in np.percentile(now, [25, 50, 75])]
            out.append(row)
        return out

    def _training_reference(self) -> dict:
        """Deciles and quartiles of each drift input over the training months (1 Oct 2021 to
        10 Jan 2022), worked out once per server start."""
        a = self.src.store.minute(TRAIN_FROM)
        b = min(self.src.store.minute(TRAIN_TO), self.src.store.n_minutes)
        ref = {}
        if b <= a:
            return ref
        for metric, _ in DRIFT_METRICS:
            v = self._sample(metric, max(0, a), b)
            if v.size < DRIFT_MIN_SAMPLES:
                continue
            edges = np.unique(np.percentile(v, np.linspace(0, 100, 11)))
            quartiles = np.percentile(v, [25, 50, 75])
            ref[metric] = {"edges": edges.tolist(),
                           "shares": bin_shares(v, edges).tolist(),
                           "quartiles": [round(float(q), 1) for q in quartiles]}
        return ref

    def _sample(self, metric: str, lo: int, hi: int) -> np.ndarray:
        """One node per rack, every 10 minutes in [lo, hi): the readings that are present."""
        store = self.src.store
        if hasattr(store, "rows"):
            v = store.rows(metric, DRIFT_NODES, lo, hi, DRIFT_EVERY_MIN)
        else:
            minutes = np.arange(lo, hi, DRIFT_EVERY_MIN)
            v = store.values(metric, np.repeat(DRIFT_NODES, len(minutes)),
                             np.tile(minutes, len(DRIFT_NODES)))
        v = np.ravel(v)
        return v[~np.isnan(v)]

    def _system(self, m: int) -> dict:
        db_file = self.db.path
        now = self.minute()
        lag = None if self.stepped is None else max(0, min(now, self.src.store.n_minutes - 1)
                                                         - self.stepped)
        started = self.clock.data_time() - (datetime.now(UTC) - self.started)
        return {"server_started": started.isoformat(timespec="seconds"),
                "uptime_min": int((datetime.now(UTC) - self.started).total_seconds() // 60),
                "clock": self.when(now), "data_minute": self.when(m),
                "rules_up_to": self.when(self.stepped) if self.stepped is not None else None,
                "rules_lag_min": lag,
                "predictions": "available" if self.src.has_predictions(m) else "none for this time",
                "decisions_stored": self.db.decision_count(),
                "database_mb": round(db_file.stat().st_size / 1e6, 1) if db_file else None,
                "version": cassandra.__version__,
                "sensors": {name: s for name, s in self.sensor_overview(m).items()}}

    def sensor_overview(self, m: int) -> dict:
        """Share of nodes reporting each main sensor at this minute."""
        out = {}
        for metric, label in DRIFT_METRICS:
            v = self.src.store.window(metric, m, m + 1)[:, 0]
            out[label] = round(float(np.mean(~np.isnan(v))), 3)
        return out

    # --- data hall (#133) ----------------------------------------------------------------
    def hall(self, at: int | None = None, span: str = "24h") -> dict:
        """The hall at minute ``at`` (default now; at most 7 days back, never ahead of now):
        every node's readings, warnings, holds and cooling requests as they were then, and
        the peak number of hot nodes per bucket over the chosen span, ending now."""
        if span not in HALL_SPANS:
            raise ValueError(f"span must be one of {', '.join(HALL_SPANS)}")
        m = self.advance()
        first = getattr(self.src.store, "first_minute", 0)
        at = m if at is None else max(m - HALL_BACK_MIN, first, min(int(at), m))
        out = {"time": self.when(at), "minute": at, "now": self.when(m), "now_minute": m,
               "live": at == m}
        snap = {metric: self.src.store.window(metric, at, at + 1)[:, 0]
                for metric in datastate.CORE}
        for metric, values in snap.items():
            out[metric] = clean(values)
        out["feed"] = "down" if datastate.feed_down(snap[config.TARGET]) else "ok"
        out["node_state"] = datastate.node_states(snap).tolist()
        out["warn15"] = (clean(self.src.warn[15][:, at - self.src.pred_start])
                         if self.src.has_predictions(at) else None)
        out["warn_threshold"] = self.engine.limits.warn_threshold
        out["allocated"] = (None if self.src.job_index is None
                            else (np.asarray(self.src.job_index[:, at]) >= 0).astype(int).tolist())
        if at == m:
            held = {n: end for n, end in self.engine.state.held_until.items() if end > m}
        else:
            held = {}
            for d in self.db.decisions_between(at - self.engine.limits.max_hold_min, at + 1):
                if d["action"] == "hold node" and d["hold_until_minute"] > at:
                    held[d["node"]] = d["hold_until_minute"]
        out["held"] = [{"node": n, "until": self.when(end)} for n, end in sorted(held.items())]
        out["cooling_racks"] = sorted({
            d["rack"] for d in self.db.decisions_between(at - COOLING_SHOWN_MIN + 1, at + 1)
            if d["action"] == "request cooling" and d["override"] is None})
        span_min, step = HALL_SPANS[span]
        lo = max(0, m - span_min + 1)
        hot = self._hot_counts(lo, m + 1)
        peaks = []
        for k in range(lo, m + 1, step):
            chunk = hot[k - lo:k - lo + step]
            peaks.append(None if np.isnan(chunk).all() else int(np.nanmax(chunk)))
        out["timeline"] = {"span": span, "step_min": step, "start_minute": lo,
                           "start": self.when(lo), "peaks": peaks}
        return out

    def _hot_counts(self, lo: int, hi: int) -> np.ndarray:
        """Nodes at or above 75 C each minute in [lo, hi), NaN while the feed is down. Whole
        days are worked out once and kept; today is extended as the clock moves."""
        out = np.full(hi - lo, np.nan)
        for day in range(lo // 1440, (hi - 1) // 1440 + 1):
            d0 = day * 1440
            want = min(hi, d0 + 1440)
            counts, done = self._hot_days.get(day, (np.full(1440, np.nan), d0))
            if done < want:
                temp = self.src.store.window(config.TARGET, done, want)
                c = (np.nan_to_num(temp) >= config.THRESHOLD_C).sum(0).astype(float)
                c[datastate_down(temp)] = np.nan
                counts = counts.copy()
                counts[done - d0:want - d0] = c
                self._hot_days[day] = (counts, want)
            a, b = max(lo, d0), want
            out[a - lo:b - lo] = counts[a - d0:b - d0]
        return out

    def health(self, m: int) -> dict:
        """Nagios at its latest check at or before m: drained nodes, nodes failing ping
        (down) and every failing check by node."""
        out = {"time": None, "drained": [], "down": [], "checks": {}}
        nag = self.src.nagios
        if nag is None:
            return out
        lo = np.searchsorted(nag["minute"].to_numpy(), m - NAGIOS_EVERY_MIN + 1)
        hi = np.searchsorted(nag["minute"].to_numpy(), m, side="right")
        rows = nag.iloc[lo:hi]
        if rows.empty:
            return out
        rows = rows[rows["minute"] == rows["minute"].max()]
        out["time"] = self.when(int(rows["minute"].iloc[0]))
        out["drained"] = sorted(int(n) for n in rows.loc[rows["drained"], "node"].unique())
        bad = rows[rows["value"] != 0]
        ping = bad.loc[bad["check"] == "alive::ping", "node"]
        out["down"] = sorted(int(n) for n in ping.unique())
        out["checks"] = {int(n): sorted(g["check"].astype(str).unique().tolist())
                         for n, g in bad.groupby("node")}
        return out

    def _series(self, m: int) -> dict:
        lo = max(0, m - SERIES_MIN + 1)
        temp = self.src.store.window(config.TARGET, lo, m + 1)
        power = self.src.store.window("total_power", lo, m + 1)
        out = {"times": [self.when(t) for t in range(lo, m + 1, 30)], "start": self.when(lo),
               "hot": (np.nan_to_num(temp) >= config.THRESHOLD_C).sum(0).tolist(),
               "power_kw": [round(float(v) / 1000, 1) for v in np.nansum(power, 0)]}
        p0 = self.src.pred_start
        a, b = max(lo, p0), min(m + 1, self.src.pred_stop)
        warn = np.full(m + 1 - lo, np.nan)
        if a < b:
            w = np.asarray(self.src.warn[15][:, a - p0:b - p0], dtype=np.float32)
            warn[a - lo:b - lo] = (w >= self.engine.limits.warn_threshold).sum(0)
        out["warnings"] = clean(warn)
        out["allocated"] = (None if self.src.job_index is None else
                            (np.asarray(self.src.job_index[:, lo:m + 1]) >= 0).sum(0).tolist())
        return out

    # --- facility (#132) -----------------------------------------------------------------
    def facility(self) -> dict:
        """The machine room now: power and PUE, the two liquid cooling loops, the six room air
        units, outdoor weather, loop alarms in the last day, and Cassandra's cooling requests,
        with six hours of history beside the node-side picture (inlet air, hot nodes)."""
        m = self.advance()
        out = {"time": self.when(m), "minute": m, "available": self.src.facility is not None}
        if self.src.facility is None:
            return out
        f = self.src.facility
        day = f.loc[m - SENSOR_DAY_MIN + 1:m]
        recent = f.loc[m - FACILITY_STALE_MIN + 1:m]

        def now(col: str, within: int = FACILITY_STALE_MIN) -> float | None:
            s = (recent if within == FACILITY_STALE_MIN else f.loc[m - within + 1:m])[col].dropna()
            return None if s.empty else round(float(s.iloc[-1]), 2)

        def age(prefix: str) -> int | None:
            cols = [c for c in f.columns if c.startswith(prefix)]
            seen = day[cols].dropna(how="all")
            return None if seen.empty else int(m - seen.index[-1])

        p = {k.split(".")[1]: now(k) for k in f.columns if k.startswith("power.")}
        cooling = [p.get(k) for k in ("chiller_kw", "air_units_kw", "pumps_kw")]
        p["cooling_kw"] = None if None in cooling else round(sum(cooling), 1)
        pue_day = day["power.pue"].dropna()
        p["pue_day_median"] = None if pue_day.empty else round(float(pue_day.median()), 3)
        out["power"] = p
        out["outdoor"] = {"temp_c": now("outdoor.temp_c", 30),
                          "humidity_pct": now("outdoor.humidity_pct", 30)}
        out["loops"] = [{"name": loop, **{k.split(".")[1]: now(k) for k in f.columns
                                           if k.startswith(loop + ".")}} for loop in LOOPS]
        units = []
        for u in AIR_UNITS:
            d = {k.split(".")[1]: now(k) for k in f.columns if k.startswith(u + ".")}
            sup, ret = d.get("supply_c"), d.get("return_c")
            d["delta_c"] = None if sup is None or ret is None else round(ret - sup, 1)
            d["state"] = ("no reading" if d["delta_c"] is None else
                          "little cooling" if d["delta_c"] < AIR_UNIT_IDLE_DELTA_C else
                          "compressor" if (d.get("compressor_pct") or 0) > 0 else
                          "free cooling" if d.get("free_cooling") else "cooling")
            units.append({"name": u, **d})
        out["air_units"] = units
        out["feeds"] = {name: age(prefix) for name, prefix in (
            ("power meters", "power."), ("cooling loops", "Q10"), ("air units", "cdz"),
            ("weather", "outdoor."))}
        out["alarms"] = self._facility_alarms(day, m)
        out["cooling_requests"] = [
            {"rack": d["rack"], "time": d["time"], "reason": d["reason"],
             "cancelled": d["override"] is not None}
            for d in self.db.decisions(m, limit=50, since=m - SENSOR_DAY_MIN + 1,
                                       action="request cooling")]
        out["series"] = self._facility_series(m)
        return out

    def _facility_alarms(self, day: pd.DataFrame, m: int) -> list[dict]:
        """Each loop alarm episode in the last day, newest first; ``end`` None if still on."""
        out = []
        for col in [c for c in day.columns if ".alarm" in c]:
            on = (day[col].fillna(0) > 0).to_numpy()
            if not on.any():
                continue
            idx = day.index.to_numpy()
            edges = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0]))
            for a, b in zip(edges[::2], edges[1::2], strict=True):
                loop, kind = col.split(".")
                ongoing = b == len(on) and idx[-1] >= m - 1
                out.append({"loop": loop, "kind": ALARM_NAMES.get(kind, kind),
                            "start": self.when(int(idx[a])),
                            "end": None if ongoing else self.when(int(idx[b - 1]) + 1),
                            "minutes": int(idx[b - 1] - idx[a] + 1)})
        return sorted(out, key=lambda e: e["start"], reverse=True)

    def _facility_series(self, m: int) -> dict:
        lo = max(0, m - SERIES_MIN + 1)
        f = self.src.facility.reindex(range(lo, m + 1))
        step = FACILITY_STEP_MIN
        g = f.groupby((f.index - lo) // step)
        mean = g.mean()
        mean["outdoor.temp_c"] = mean["outdoor.temp_c"].ffill(limit=3)   # reported every 10 min

        def col(c: str, digits: int = 2) -> list:
            return [None if pd.isna(v) else round(float(v), digits) for v in mean[c]]

        inlet = self.src.store.window("ambient", lo, m + 1)
        temp = self.src.store.window(config.TARGET, lo, m + 1)
        with np.errstate(all="ignore"):
            inlet_mean = np.nanmean(inlet, 0)
        hot = (np.nan_to_num(temp) >= config.THRESHOLD_C).sum(0).astype(float)
        hot[datastate_down(temp)] = np.nan
        bucket = (np.arange(lo, m + 1) - lo) // step

        def node_side(v: np.ndarray, digits: int) -> list:
            s = pd.Series(v).groupby(bucket).mean()
            return [None if pd.isna(x) else round(float(x), digits) for x in s]

        return {"times": [self.when(lo + k * step) for k in range(len(mean))], "step_min": step,
                "pue": col("power.pue", 3), "it_kw": col("power.it_kw", 0),
                "cooling_kw": [None if pd.isna(a) else round(float(a), 0) for a in
                               mean[["power.chiller_kw", "power.air_units_kw",
                                     "power.pumps_kw"]].sum(axis=1, min_count=3)],
                **{f"{loop}_{k}": col(f"{loop}.{k}", 1) for loop in LOOPS
                   for k in ("supply_c", "return_c")},
                **{f"{u}_supply_c": col(f"{u}.supply_c", 1) for u in AIR_UNITS},
                "outdoor_c": col("outdoor.temp_c", 1),
                "node_inlet_c": node_side(inlet_mean, 2), "hot_nodes": node_side(hot, 1)}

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
            self.src.store.values(metric, np.full(day.shape, node), day))
            for metric in SHOWN + GANGLIA}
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
        for metric in GANGLIA:
            out["readings"][metric] = clean(self.src.store.values(metric, nodes, mins))
        out["gpus"] = [self._gpu(out["readings"], out["sensors"], g) for g in range(4)]
        out["hint"] = self._hint(node, m)
        out["jobs"] = self._jobs(node, m)
        s = self.src.starts
        last = s[(s["node"] == node) & (s["minute"] <= m)]
        out["last_start"] = (None if last.empty else
                             {"time": self.when(int(last["minute"].iloc[-1])),
                              "risk": round(float(last["risk"].iloc[-1]), 3)})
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
        since = self.src.store.timestamp(start).strftime("%d %b %H:%M UTC")
        if action == "acknowledge":
            self.db.set_alert(node, start, by, status="acknowledged")
            detail = f"acknowledged the warning on node {node} (since {since})"
        elif action == "reopen":
            self.db.set_alert(node, start, by, status="open")
            detail = f"reopened the warning on node {node} (since {since})"
        elif action == "assign":
            self.db.set_alert(node, start, by, assignee=assignee or by)
            detail = f"assigned the warning on node {node} to {assignee or by}"
        elif action == "snooze":
            self.db.set_alert(node, start, by, snooze_until=m + snooze_min)
            detail = f"snoozed the warning on node {node} for {snooze_min} minutes"
        else:
            raise ValueError(f"unknown action {action}")
        self.db.log(m, self.when(m), by, f"alert {action}", detail, node=node,
                    rack=int(racks.rack_of(node)))

    @staticmethod
    def _gpu(readings: dict, sensors: dict, g: int) -> dict:
        """Ganglia reports in bursts: use its latest reading of the last GPU_RECENT_MIN
        minutes and say how old it is; with none that recent, say when the last one was."""
        def latest(values):
            for age, v in enumerate(reversed(values[-GPU_RECENT_MIN:])):
                if v is not None:
                    return v, age
            return None, None
        clock, age = latest(readings[f"Gpu{g}_sm_clock"])
        power, _ = latest(readings[f"Gpu{g}_power_usage"])
        if clock is None or power is None:
            state = "no recent reading"
            age = sensors[f"Gpu{g}_sm_clock"]["minutes_since"]
        elif power < BUSY_GPU_W:
            state = "idle"
        elif clock < REDUCED_SHARE * MAX_CLOCK_MHZ:
            state = "reduced"
        else:
            state = "full speed"
        return {"gpu": g, "clock_mhz": clock, "power_w": power, "state": state, "age_min": age,
                "share": None if clock is None else round(clock / MAX_CLOCK_MHZ, 3)}

    def _hint(self, node: int, m: int) -> dict:
        """Is the heat coming from the job or from the cooling? A plain comparison of this
        node's power and inlet air with the rest of the machine at the same minute."""
        power = self.src.store.window("total_power", m, m + 1)[:, 0]
        inlet = self.src.store.window("ambient", m, m + 1)[:, 0]
        p, a = power[node], inlet[node]
        if np.isnan(p) or np.isnan(a):
            return {"kind": "unknown", "text": "Not enough readings to tell"}
        p_rank = float(np.nanmean(power < p))
        a_rank = float(np.nanmean(inlet < a))
        if a >= ASHRAE_INLET_C or a_rank >= 0.9:
            kind, text = "cooling", (f"Inlet air {a:.1f} C is warmer than {a_rank:.0%} of nodes: "
                                     "check cooling and airflow")
        elif p_rank >= 0.75:
            kind, text = "workload", (f"Node power {p:.0f} W is higher than {p_rank:.0%} of nodes "
                                      "with normal inlet air: the job is driving the heat")
        else:
            kind, text = "mixed", "Power and inlet air are both typical: no single cause"
        return {"kind": kind, "text": text, "power_rank": round(p_rank, 3),
                "inlet_rank": round(a_rank, 3), "inlet_c": round(float(a), 1)}

    def _jobs(self, node: int, m: int) -> list[dict]:
        if self.src.job_index is None:
            return []
        lo = max(0, m - JOBS_BACK_MIN + 1)
        rows = np.asarray(self.src.job_index[node, lo:m + 1])
        now = int(rows[-1])
        seen = [int(r) for r in dict.fromkeys(rows[::-1].tolist()) if r >= 0][:8]
        s = self.src.starts
        out = []
        for r in seen:
            j = self.src.jobs.iloc[r]
            risk = s[(s["node"] == node) & (s["minute"] == int(j["start_min"]))]["risk"]
            out.append({
                "job": str(j["job"])[:10], "running": r == now,
                "start": self.when(int(j["start_min"])),
                "nodes": int(j["num_nodes"]),
                "gpus": None if pd.isna(j["gpus_per_node"]) else int(j["gpus_per_node"]),
                "limit_min": None if pd.isna(j["time_limit_min"]) else int(j["time_limit_min"]),
                "qos": None if pd.isna(j["qos"]) else int(j["qos"]),
                "partition": None if pd.isna(j["partition"]) else int(j["partition"]),
                "start_risk": None if risk.empty else round(float(risk.iloc[0]), 3)})
        return out

    # --- history (#130) ----------------------------------------------------------------
    def _stats(self, lo: int, hi: int, m: int) -> dict:
        back = lo - self.engine.limits.max_hold_min - history.HORIZON
        decisions = self.db.decisions_between(back, hi)
        return history.period_stats(self.src, decisions, self.engine.limits.warn_threshold,
                                    lo, hi, m)

    def _day(self, day: int, m: int) -> dict:
        """One day's figures; days that can no longer change are saved."""
        lo, hi = max(day * 1440, self.src.pred_start), (day + 1) * 1440
        final = hi + history.HORIZON <= m + 1
        if final:
            saved = self.db.history_day(day)
            if saved is not None:
                return saved
        out = self._stats(lo, hi, m)
        out["date"] = self.src.store.timestamp(day * 1440).date().isoformat()
        if final:
            self.db.save_history_day(day, out)
        return out

    def history(self, period: str = "all") -> dict:
        m = self.advance()
        if not self.src.has_predictions(min(m, self.src.pred_stop - 1)) or m < self.src.pred_start:
            return {"minute": m, "time": self.when(m), "days": [], "total": None}
        last = min(m, self.src.pred_stop - 1)
        first = self.src.pred_start // 1440
        if period == "7d":
            first = max(first, last // 1440 - 6)
        elif period == "today":
            first = last // 1440
        days = [self._day(d, m) for d in range(first, last // 1440 + 1)]
        total = history.combine(days)
        hand_lo = max(self.src.pred_start, m - HANDOVER_MIN + 1)
        handover = self._stats(hand_lo, m + 1, m)
        open_alerts = [a for a in self.alerts()["alerts"] if a["status"] == "open"]
        return {
            "minute": m, "time": self.when(m), "period": period,
            "from": self.when(max(first * 1440, self.src.pred_start)),
            "days": [{k: d[k] for k in ("date", "events", "responses", "actions", "job_starts",
                                         "jobs_waited", "node_hours_held", "rack_hot_min")}
                     for d in days],
            "total": total, "rates": history.summary(total),
            "handover": {"from": self.when(hand_lo), "events": handover["events"],
                         "responses": handover["responses"], "actions": handover["actions"],
                         "jobs_waited": handover["jobs_waited"],
                         "open_warnings": sum(a["kind"] == "warning" for a in open_alerts),
                         "open_hot": sum(a["kind"] == "hot" for a in open_alerts),
                         "health": self.health(m)}}

    def history_csv(self, period: str = "all") -> str:
        h = self.history(period)
        cols = ["date", "events", "acted", "flagged", "warned_no_action", "missed", "holds",
                "cooling_requests", "flags", "job_starts", "jobs_waited", "node_hours_held"]
        lines = [",".join(cols)]
        for d in h["days"]:
            r, a = d["responses"], d["actions"]
            lines.append(",".join(str(v) for v in (
                d["date"], d["events"], r["acted"], r["flagged"], r["warned"], r["missed"],
                a.get("hold node", 0), a.get("request cooling", 0), a.get("flag", 0),
                d["job_starts"], d["jobs_waited"], d["node_hours_held"])))
        return "\n".join(lines) + "\n"

    # --- controls (#131) ----------------------------------------------------------------
    def controls_view(self) -> dict:
        m = self.advance()
        c = self.controls
        held = {n: end for n, end in self.engine.state.held_until.items() if end > m}
        cooling = self.db.decisions(m, limit=50, since=m - COOLING_SHOWN_MIN + 1,
                                    action="request cooling")
        return {
            "minute": m, "time": self.when(m), "mode": c.mode,
            "limits": self.engine.limits.to_dict(),
            "exclusions": [{"node": n, **e, "since": self.when(e["since"]),
                            "until": None if e["until"] is None else self.when(e["until"])}
                           for n, e in sorted(c.exclusions().items())
                           if e["until"] is None or e["until"] > m],
            "maintenance": [{**w, "start": self.when(w["start"]), "end": self.when(w["end"]),
                             "active": w["start"] <= m < w["end"]}
                            for w in c.maintenance() if w["end"] > m],
            "out_of_service": sorted(self.src.out_of_service(m)),
            "notify": c.notify(), "queue": self.db.queue(m),
            "active": {"holds": [{"node": n, "until": self.when(end)}
                                 for n, end in sorted(held.items())],
                       "cooling": [{"rack": d["rack"], "time": d["time"]} for d in cooling
                                   if d["override"] is None]}}

    # --- overrides (#59) -----------------------------------------------------------------
    def release_hold(self, node: int, by: str, reason: str) -> None:
        """End a hold now: jobs can start on the node again from this minute."""
        m = self.advance()
        end = self.engine.state.held_until.get(node, -1)
        hold = self.db.latest_decision(m, "hold node", node=node)
        if end <= m or hold is None:
            raise ValueError(f"node {node} is not held")
        self.engine.state.held_until[node] = m
        self.db.add_override(hold["id"], m, "released", by, reason)
        self.db.forget_history_day(hold["minute"] // 1440)
        self._save_state()
        self.db.log(m, self.when(m), by, "hold released",
                    f"hold on node {node} released {end - m} min early: {reason}", node=node,
                    rack=node // 20)

    def cancel_cooling(self, rack: int, by: str, reason: str) -> None:
        """Withdraw a cooling request for the rack (the cool-down still applies)."""
        m = self.advance()
        req = self.db.latest_decision(m, "request cooling", rack=rack)
        if req is None or req["minute"] < m - COOLING_SHOWN_MIN + 1:
            raise ValueError(f"no cooling request in force for rack {rack}")
        if self.db.overrides([req["id"]]):
            raise ValueError(f"the cooling request for rack {rack} was already cancelled")
        self.db.add_override(req["id"], m, "cancelled", by, reason)
        self.db.log(m, self.when(m), by, "cooling cancelled",
                    f"cooling request for rack {rack} cancelled: {reason}", rack=rack)

    def decide_proposal(self, qid: int, approve: bool, by: str) -> dict:
        """Approve or dismiss a proposal queued in advisory mode. An approval is checked again
        against the limits now, and applied only if it still passes."""
        m = self.advance()
        q = self.db.queue_item(qid)
        if q is None or q["minute"] > m:
            raise LookupError(f"no proposal {qid}")
        if q["status"] != "pending":
            raise ValueError(f"proposal {qid} was already {q['status']}")
        if q["expires"] <= m:
            raise ValueError(f"proposal {qid} expired at {self.when(q['expires'])[11:16]} UTC")
        what = f"node {q['node']}" if q["node"] is not None else f"rack {q['rack']}"
        if not approve:
            self.db.queue_decide(qid, "dismissed", by, m)
            self.db.log(m, self.when(m), by, "proposal dismissed",
                        f"proposed {q['action']} on {what} dismissed", node=q["node"],
                        rack=q["rack"])
            return {"applied": False}
        lim, st = self.engine.limits, self.engine.state
        if q["action"] == Action.HOLD:
            node = q["node"]
            skip, racks = self.controls.skipped(m, self.src.out_of_service(m))
            if node in skip or node // 20 in racks:
                raise ValueError(f"node {node} is excluded, in maintenance or out of service")
            result = checks.eligible(node, m, None, st, lim, self.engine.n_nodes)
            result.pop("no recent action")   # its cool-down was started by this proposal
            failed = [d for ok, d in result.values() if not ok]
            if failed:
                raise ValueError("no longer within limits: " + "; ".join(failed))
            until = m + min(lim.hold_min, lim.max_hold_min)
            st.held_until[node] = until
            st.node_cooldown[node] = until + lim.cooldown_min
            st.hold_starts.append(m)
            d = Decision(m, Action.HOLD, node, q["rack"], "approved", q["reason"], until, result)
        else:
            st.rack_cooldown[q["rack"]] = m + lim.cooldown_min
            d = Decision(m, Action.COOL, None, q["rack"], "approved", q["reason"])
        self.db.add_decisions([record(d, lim, self.when(m))])
        self.db.queue_decide(qid, "approved", by, m)
        self._save_state()
        self.db.log(m, self.when(m), by, "proposal approved",
                    f"proposed {q['action']} on {what} approved and applied", node=q["node"],
                    rack=q["rack"])
        return {"applied": True}

    def set_mode(self, mode: str, by: str) -> None:
        m = self.advance()
        self.controls.set_mode(mode, by, m, self.when(m))

    def set_limits(self, values: dict, by: str) -> list[str]:
        """Apply new limits from the next minute on. Returns the problems, if any."""
        m = self.advance()
        old = self.engine.limits.to_dict()
        try:
            new = Limits.from_dict({**old, **values})
        except (TypeError, ValueError) as e:
            return [str(e)]
        problems = new.problems()
        if problems:
            return problems
        changed = {k: (old[k], v) for k, v in new.to_dict().items() if old[k] != v}
        if changed:
            self.engine.set_limits(new)
            self.db.save_limits(new)
            self._save_state()
            detail = "; ".join(f"{k} {a} -> {b}" for k, (a, b) in changed.items())
            self.db.log(m, self.when(m), by, "limits changed", detail)
        return []

    def exclude(self, node: int, by: str, reason: str, minutes: int | None) -> None:
        m = self.advance()
        self.controls.exclude(node, by, m, self.when(m), reason, minutes)

    def include(self, node: int, by: str) -> None:
        m = self.advance()
        self.controls.include(node, by, m, self.when(m))

    def add_maintenance(self, start: str, end: str, rack: int | None, reason: str, by: str):
        m = self.advance()
        a = self.src.store.minute(parse(start.strip()))
        b = self.src.store.minute(parse(end.strip()))
        if b <= m:
            raise ValueError("a maintenance window must end in the future")
        label = f"{self.when(a)[:16]} to {self.when(b)[:16]} UTC"
        self.controls.add_maintenance(max(a, m), b, rack, reason, by, m, self.when(m), label)

    def remove_maintenance(self, wid: int, by: str) -> None:
        m = self.advance()
        self.controls.remove_maintenance(wid, by, m, self.when(m))

    def set_notify(self, rules: dict, by: str) -> None:
        m = self.advance()
        self.controls.set_notify(rules, by, m, self.when(m))

    # --- audit log (#58) -----------------------------------------------------------------
    def audit(self, **filters) -> dict:
        m = self.advance()
        entries = self.db.audit(m, **filters)
        return {"minute": m, "time": self.when(m), "counts": self.db.counts(m),
                "operator_actions": self.db.operator_count(m), "entries": entries,
                "next_before": entries[-1]["minute"] if len(entries) == filters.get("limit", 50)
                else None}

    def audit_csv(self, **filters) -> str:
        import csv
        import io
        filters["limit"] = 100_000
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["time", "actor", "action", "node", "rack", "trigger", "reason",
                    "checks_passed"])
        for e in self.audit(**filters)["entries"]:
            checks = e.get("checks") or {}
            passed = f"{sum(c['passed'] for c in checks.values())}/{len(checks)}" if checks else ""
            w.writerow([e["time"], e["actor"], e["action"], e.get("node"), e.get("rack"),
                        e.get("trigger") or "", e["reason"], passed])
        return buf.getvalue()

    def delayed_jobs(self, limit: int = 10) -> list[dict]:
        """The latest job starts that landed on a held node, newest first."""
        m = self.advance()
        holds = [d for d in self.db.decisions_between(m - 7 * 1440, m + 1)
                 if d["action"] == "hold node"]
        s = self.src.starts
        out = []
        for h in reversed(holds):
            st = s[(s["node"] == h["node"]) & (s["minute"] >= h["minute"])
                   & (s["minute"] < h["hold_until_minute"]) & (s["minute"] <= m)]
            for minute in st["minute"].to_numpy()[::-1]:
                job = None
                if self.src.job_index is not None:
                    r = int(self.src.job_index[h["node"], minute])
                    if r >= 0:
                        j = self.src.jobs.iloc[r]
                        job = {"job": str(j["job"])[:10], "nodes": int(j["num_nodes"]),
                               "qos": None if pd.isna(j["qos"]) else int(j["qos"])}
                out.append({"node": h["node"], "start": self.when(int(minute)),
                            "held_at": self.when(h["minute"]),
                            "wait_min": int(h["hold_until_minute"] - minute), "job": job})
                if len(out) >= limit:
                    return out
        return out

    def decisions(self, limit: int = 100, action: str | None = None,
                  node: int | None = None, rack: int | None = None) -> dict:
        m = self.advance()
        return {"minute": m, "time": self.when(m),
                "counts": self.db.counts(m),
                "decisions": self.db.decisions(m, limit=limit, action=action, node=node, rack=rack)}
