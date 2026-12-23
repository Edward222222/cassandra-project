"""The dashboard's clock and minute service (#127) on a small made-up timeline."""
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from cassandra import config
from cassandra.rules.limits import Limits
from cassandra.web.app import create_app
from cassandra.web.clock import Clock, years_back
from cassandra.web.db import Database
from cassandra.web.service import MinuteService
from cassandra.web.sources import GANGLIA, SHOWN, Sources

N, T = config.N_NODES, 600
START = pd.Timestamp("2022-01-11", tz="UTC")


class FakeStore:
    """Same reading methods as GridStore, over T minutes from START."""

    def __init__(self, grids):
        self.grids, self.start, self.n_minutes = grids, START, T

    def minute(self, ts):
        return int((pd.Timestamp(ts) - self.start) // pd.Timedelta(minutes=1))

    def timestamp(self, minute):
        return self.start + pd.Timedelta(minutes=int(minute))

    def window(self, metric, a, b):
        return self.grids[metric][:, a:b]

    def values(self, metric, nodes, minutes):
        out = np.full(np.shape(minutes), np.nan, np.float32)
        ok = (minutes >= 0) & (minutes < T)
        out[ok] = self.grids[metric][nodes[ok], minutes[ok]]
        return out


class FixedNow:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make(clock_minute, temp_future=None, starts=None):
    grids = {m: np.full((N, T), 50.0, np.float32) for m in SHOWN + GANGLIA}
    if temp_future is not None:      # a reading after the clock that must never be shown
        grids[config.TARGET][:, clock_minute + 1:] = temp_future
    warn = {h: np.zeros((N, T), np.float16) for h in (5, 10, 15)}
    change = {h: np.full((N, T), 2.0, np.float16) for h in (5, 10, 15)}
    warn[15][7, 100:] = 0.9          # node 7 warns from minute 100
    if starts is None:
        starts = pd.DataFrame({"node": [], "minute": [], "risk": [], "qos": []})
    src = Sources(FakeStore(grids), 0, warn, change, starts, model="test model")
    now = FixedNow(datetime(2027, 1, 1, tzinfo=UTC))
    clock = Clock(override=(START + pd.Timedelta(minutes=clock_minute)).isoformat(), now=now)
    return MinuteService(src, clock, Database()), now


def test_years_back_keeps_date_and_time():
    t = datetime(2027, 2, 25, 3, 19, tzinfo=UTC)
    assert years_back(t) == datetime(2022, 2, 25, 3, 19, tzinfo=UTC)
    assert years_back(datetime(2028, 2, 29, tzinfo=UTC)) == datetime(2023, 2, 28, tzinfo=UTC)


def test_clock_is_real_time_minus_five_years_without_override(monkeypatch):
    monkeypatch.delenv("CASSANDRA_CLOCK", raising=False)
    now = FixedNow(datetime(2027, 2, 25, 3, 19, tzinfo=UTC))
    assert Clock(now=now).data_time() == datetime(2022, 2, 25, 3, 19, tzinfo=UTC)


def test_override_starts_there_and_runs_in_real_time():
    now = FixedNow(datetime(2026, 12, 22, tzinfo=UTC))
    clock = Clock(override="2022-02-25T03:19", now=now)
    now.t += timedelta(minutes=7)
    assert clock.data_time() == datetime(2022, 2, 25, 3, 26, tzinfo=UTC)


def test_status_states():
    svc, now = make(300)
    s = svc.status()
    assert s["state"] == "live" and s["predictions"] and s["minute"] == 300
    now.t += timedelta(minutes=T)
    end = svc.status()
    assert end["state"] == "end_of_data" and end["last_reading"] == svc.when(T - 1)
    early, _ = make(0)
    early.clock = Clock(override="2022-01-10T23:00", now=FixedNow(datetime(2027, 1, 1, tzinfo=UTC)))
    assert early.status()["state"] == "before_data"


def test_nothing_after_the_clock_is_shown():
    svc, _ = make(300, temp_future=99.0)
    n = svc.node(3)
    assert n["times"][-1] == (START + pd.Timedelta(minutes=300)).isoformat()
    assert 99.0 not in n["readings"][config.TARGET]
    assert len(n["times"]) == 180 and n["minute"] == 300
    assert 99.0 not in svc.fleet()["gpu0_core_temp"]
    assert all(d["minute"] <= 300 for d in svc.decisions()["decisions"])


def test_forecast_adds_the_change_to_the_temperature_now():
    svc, _ = make(300)
    n = svc.node(3)
    assert n["forecast"][15] == 52.0
    assert n["forecast_as_issued"][15][-1] == 52.0


def test_rules_run_live_and_hold_the_warning_node_once():
    svc, now = make(110)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    f = svc.fleet()
    assert [h["node"] for h in f["held"]] == [7]
    holds = svc.decisions(action="hold node")["decisions"]
    assert len(holds) == 1 and holds[0]["node"] == 7 and holds[0]["minute"] == 101
    now.t += timedelta(minutes=5)
    svc.fleet()
    assert len(svc.decisions(action="hold node")["decisions"]) == 1


def test_restart_resumes_the_saved_state_without_logging_twice():
    svc, now = make(110)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    svc.fleet()
    before = svc.decisions()["counts"]
    again = MinuteService(svc.src, svc.clock, svc.db)
    assert again.stepped == 110 and again.engine.state.held_until == {7: 121}
    again.fleet()
    assert again.decisions()["counts"] == before


def test_first_start_steps_from_the_beginning_like_the_replay():
    svc, _ = make(400)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    svc.advance()
    holds = svc.decisions(action="hold node")["decisions"]
    assert [d["minute"] for d in holds] == [101]


def test_api_status_and_unknown_node():
    svc, _ = make(300)
    client = TestClient(create_app(svc))
    assert client.get("/api/status").json()["state"] == "live"
    assert client.get("/api/node/980").status_code == 404
    assert client.get("/api/node/5").json()["node"] == 5


@pytest.mark.parametrize("minute", [0, 599])
def test_edges_of_the_timeline(minute):
    svc, _ = make(minute)
    assert svc.node(0)["minute"] == minute


def test_feed_down_switches_to_the_threshold_alert_only():
    svc, _ = make(300)
    svc.src.store.grids[config.TARGET][:900, 300] = np.nan
    s = svc.status()
    assert s["feed"] == "down" and not s["predictions"] and "threshold alert only" in s["fallback"]
    assert svc.fleet()["feed"] == "down"


def test_predictions_unavailable_outside_their_period():
    svc, _ = make(300)
    svc.src.warn = {h: w[:, :200] for h, w in svc.src.warn.items()}
    s = svc.status()
    assert s["fallback"].startswith("Predictions unavailable") and s["model"] is None


def test_node_and_sensor_states_in_the_views():
    svc, _ = make(300)
    g = svc.src.store.grids
    for m in ("gpu0_core_temp", "total_power", "fan0_0", "ambient"):
        g[m][4, 300] = np.nan                      # node 4 silent now
    g["gpu0_core_temp"][5, 296:301] = np.nan        # node 5: GPU temperature gone 5 min
    f = svc.fleet()
    assert f["node_state"][4] == "silent" and f["node_state"][5] == "partial"
    assert f["node_state_counts"] == {"ok": N - 2, "partial": 1, "silent": 1}
    n = svc.node(5)
    assert n["node_state"] == "partial"
    assert n["sensors"]["gpu0_core_temp"] == {"state": "missing", "minutes_since": 5}
    assert n["sensors"]["fan0_0"]["state"] == "ok"


def test_clock_set_back_forgets_what_came_after():
    svc, _ = make(110)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    svc.fleet()
    earlier = Clock(override=START.isoformat(), now=FixedNow(datetime(2027, 1, 1, tzinfo=UTC)))
    back = MinuteService(svc.src, earlier, svc.db)
    assert back.fleet()["held"] == [] and back.decisions()["decisions"] == []


def test_no_action_while_the_feed_is_down_or_the_node_is_silent():
    svc, _ = make(110)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    g = svc.src.store.grids[config.TARGET]
    g[:900, 95:105] = np.nan                 # feed down 95-104
    g[7, 105:] = np.nan                      # then node 7 (the one warning) stays silent
    svc.fleet()
    assert svc.decisions()["decisions"] == []


def test_alert_inbox_acknowledge_assign_snooze():
    svc, now = make(110)
    client = TestClient(create_app(svc))
    a = client.get("/api/alerts").json()["alerts"]
    assert [(x["node"], x["start_minute"], x["status"], x["kind"]) for x in a] == [
        (7, 100, "open", "warning")]
    assert client.post("/api/alerts/7/100/acknowledge").status_code == 200
    assert client.get("/api/alerts").json()["alerts"][0]["status"] == "acknowledged"
    client.post("/api/alerts/7/100/reopen")
    client.post("/api/alerts/7/100/assign")
    client.post("/api/alerts/7/100/snooze?minutes=30")
    x = client.get("/api/alerts").json()["alerts"][0]
    assert x["status"] == "snoozed" and x["assignee"] == "operator"
    now.t += timedelta(minutes=31)
    assert client.get("/api/alerts").json()["alerts"][0]["status"] == "open"
    assert client.post("/api/alerts/7/100/delete").status_code == 404
    assert client.post("/api/alerts/7/999/acknowledge").status_code == 400


def test_page_and_status_for_the_top_bar():
    svc, _ = make(300)
    svc.src.store.grids[config.TARGET][:3, 300] = 80.0
    client = TestClient(create_app(svc))
    assert "Cassandra" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    s = client.get("/api/status").json()
    assert s["hot_nodes"] == 3 and s["mode"] == "automatic"


def test_inbox_shows_a_hold_made_just_before_the_warning():
    starts = pd.DataFrame({"node": [7], "minute": [99], "risk": [0.9], "qos": [np.nan]})
    svc, _ = make(110, starts=starts)
    svc.engine.set_limits(Limits(persist_min=1, hold_min=20, job_start_threshold=0.3))
    a = svc.alerts()["alerts"][0]
    assert a["start_minute"] == 100 and a["action"] == "hold node" and "job-start" in a["reason"]


def test_gpu_clock_states():
    svc, _ = make(300)
    g = svc.src.store.grids
    g["Gpu0_sm_clock"][3, 300], g["Gpu0_power_usage"][3, 300] = 1530, 250   # full speed
    g["Gpu1_sm_clock"][3, 300], g["Gpu1_power_usage"][3, 300] = 1450, 250   # reduced
    g["Gpu2_sm_clock"][3, 300], g["Gpu2_power_usage"][3, 300] = 135, 40     # idle
    g["Gpu3_sm_clock"][3, 280:301] = np.nan       # nothing in the last 10 minutes
    g["Gpu0_sm_clock"][4, 298:301] = np.nan       # last reading 3 minutes ago
    states = [x["state"] for x in svc.node(3)["gpus"]]
    assert states == ["full speed", "reduced", "idle", "no recent reading"]
    assert svc.node(3)["gpus"][3]["age_min"] == 21
    assert svc.node(4)["gpus"][0]["age_min"] == 3


def test_hint_tells_workload_from_cooling():
    svc, _ = make(300)
    g = svc.src.store.grids
    g["total_power"][:, 300] = np.linspace(300, 1500, N)
    g["ambient"][:, 300] = 22.0
    g["ambient"][9, 300] = 29.0
    assert svc.node(9)["hint"]["kind"] == "cooling"
    assert svc.node(N - 1)["hint"]["kind"] == "workload"
    assert svc.node(10)["hint"]["kind"] == "mixed"


def test_jobs_on_the_node_never_show_their_end():
    svc, _ = make(300)
    idx = np.full((N, T), -1, np.int32)
    idx[3, 200:400] = 0                       # job 0 runs 200-399, still running at 300
    idx[3, 100:150] = 1
    svc.src.job_index = idx
    svc.src.jobs = pd.DataFrame({"job": ["aaaa1111bbbb", "cccc2222dddd"], "num_nodes": [4, 1],
                                 "gpus_per_node": [4, np.nan], "time_limit_min": [1440, 60],
                                 "qos": [1, 0], "partition": [2, 2], "start_min": [200, 100],
                                 "end_min": [400, 150]})
    jobs = svc.node(3)["jobs"]
    assert [(j["job"], j["running"]) for j in jobs] == [("aaaa1111bb", True), ("cccc2222dd", False)]
    assert all("end" not in k for j in jobs for k in j)


def test_fleet_health_from_nagios_at_its_latest_check_only():
    svc, _ = make(300)
    svc.src.nagios = pd.DataFrame({
        "minute": [285, 285, 285, 300, 300, 315],
        "node": [1, 2, 2, 1, 3, 4],
        "check": ["alive::ping", "bmc::events", "ssh::daemon", "alive::ping",
                  "nvidia::configuration", "alive::ping"],
        "value": [2, 2, 2, 2, 0, 2], "drained": [False, False, False, False, True, False]})
    h = svc.fleet()["health"]
    assert h["down"] == [1] and h["drained"] == [3] and h["checks"] == {1: ["alive::ping"]}
    assert 4 not in h["down"]                     # its check is after the clock


def test_fleet_series_cover_the_last_six_hours():
    svc, _ = make(400)
    s = svc.fleet()["series"]
    assert len(s["hot"]) == 360 and len(s["warnings"]) == 360 and s["warnings"][-1] == 1


def test_views_show_the_last_minute_after_the_data_ends():
    svc, now = make(590)
    now.t += timedelta(minutes=60)
    assert svc.status()["state"] == "end_of_data"
    assert svc.fleet()["minute"] == T - 1 and svc.node(3)["minute"] == T - 1
