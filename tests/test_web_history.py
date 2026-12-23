"""History figures (#130) use the final test's definitions."""
import numpy as np

from cassandra import config
from cassandra.ml.metrics import warning_scores
from cassandra.web import history
from tests.test_web_service import make


def setup_events(svc):
    g = svc.src.store.grids[config.TARGET]
    w = svc.src.warn[15]
    w[:] = 0
    g[1, 200:230] = 76.0          # event at 200, warned from 190 (10 min ahead)
    w[1, 190:200] = 0.9
    g[2, 300:310] = 76.0          # event at 300, never warned: missed
    w[3, 400:405] = 0.9           # an alarm on node 3 that never comes true
    return g, w


def test_counts_match_warning_scores_on_the_same_minutes():
    svc, _ = make(590)
    g, w = setup_events(svc)
    s = history.period_stats(svc.src, [], 0.35, 30, 575, 590)
    ref = warning_scores(np.asarray(w[:, 5:590], np.float32) >= 0.35, g[:, 5:590], 15)
    assert s["events"] == ref["events"] == 2
    assert s["cassandra"]["warned"] == ref["warned"] == 1
    assert s["cassandra"]["alarms"] == ref["alarms"] == 2 and s["cassandra"]["right"] == 1
    assert s["cassandra"]["lead_hist"][9] == 1                      # lead of 10 minutes
    assert s["responses"] == {"acted": 0, "flagged": 0, "warned": 1, "missed": 1}


def test_a_hold_before_the_event_counts_as_acted():
    svc, _ = make(590)
    setup_events(svc)
    holds = [{"minute": 191, "action": "hold node", "node": 1, "rack": 0, "hold_until_minute": 211}]
    s = history.period_stats(svc.src, holds, 0.35, 30, 575, 590)
    assert s["responses"]["acted"] == 1 and s["actions"]["hold node"] == 1
    assert s["node_hours_held"] == round(20 / 60, 2)


def test_alarms_not_yet_checkable_are_left_out():
    svc, _ = make(410)
    setup_events(svc)
    s = history.period_stats(svc.src, [], 0.35, 30, 411, 410)
    assert s["cassandra"]["alarms"] == 1                            # node 3's alarm at 400 waits


def test_days_add_up_and_finished_days_are_saved():
    svc, now = make(599)
    setup_events(svc)
    h = svc.history("all")
    assert h["total"]["events"] == 2 and h["rates"]["cassandra"]["recall"] == 0.5
    assert svc.db.history_day(0) is None            # the only day is not finished
    assert svc.history_csv().splitlines()[0].startswith("date,events,acted")


def test_history_endpoints():
    from fastapi.testclient import TestClient

    from cassandra.web.app import create_app
    svc, _ = make(599)
    setup_events(svc)
    client = TestClient(create_app(svc))
    assert client.get("/api/history?period=7d").json()["total"]["events"] == 2
    r = client.get("/api/history.csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert client.get("/api/history?period=year").status_code == 422
