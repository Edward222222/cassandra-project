"""Controls (#131): modes, limits, exclusions, maintenance and Nagios out-of-service nodes."""
import pandas as pd
from fastapi.testclient import TestClient

from cassandra.rules.limits import Limits
from cassandra.web.app import create_app
from cassandra.web.sources import nagios_out
from tests.test_web_service import START, make


def setup(minute=110):
    svc, now = make(minute)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    return svc, TestClient(create_app(svc)), now


def actions(client):
    entries = client.get("/api/audit?source=rules").json()["entries"]
    return [(e["action"], e["node"]) for e in entries]


def later(svc, minute=110):
    """The clock moved on to ``minute`` (after a setting changed earlier)."""
    at = (START + pd.Timedelta(minutes=minute)).isoformat()
    return type(svc.clock)(override=at, now=svc.clock._now)


def test_automatic_holds_the_warning_node():
    svc, client, _ = setup()
    assert actions(client) == [("hold node", 7)]
    assert client.get("/api/controls").json()["active"]["holds"][0]["node"] == 7


def test_advisory_proposes_and_queues_without_holding():
    svc, client, _ = setup(90)
    client.post("/api/controls/mode/advisory")
    svc.clock = later(svc)
    c = client.get("/api/controls").json()
    assert c["mode"] == "advisory" and c["active"]["holds"] == []
    assert [(q["action"], q["node"]) for q in c["queue"]] == [("hold node", 7)]
    assert actions(client) == [("proposed hold", 7)]


def test_monitor_records_but_never_acts_or_queues():
    svc, client, _ = setup(90)
    client.post("/api/controls/mode/monitor")
    svc.clock = later(svc)
    c = client.get("/api/controls").json()
    assert c["queue"] == [] and c["active"]["holds"] == []
    assert actions(client) == [("recommended hold", 7)]


def test_excluded_drained_and_maintenance_nodes_are_left_alone():
    for how in ("exclude", "maintenance", "nagios"):
        svc, client, _ = setup(90)
        if how == "exclude":
            r = client.post("/api/controls/exclusions/7?reason=firmware update")
            assert r.status_code == 200
        elif how == "maintenance":
            start = (START + pd.Timedelta(minutes=95)).isoformat()
            end = (START + pd.Timedelta(minutes=200)).isoformat()
            q = f"start={start}&end={end}&rack=0&reason=coolant work"
            assert client.post(f"/api/controls/maintenance?{q}").status_code == 200
        else:
            svc.src.nagios = pd.DataFrame({"minute": [90, 105], "node": [7, 7],
                                           "check": ["x", "x"], "value": [0, 0],
                                           "drained": [True, True]})
            svc.src.out_keys, svc.src.out_sets = nagios_out(svc.src.nagios)
        svc.clock = later(svc)
        assert actions(client) == [], how


def test_limits_are_checked_and_changes_logged():
    svc, client, _ = setup()
    bad = client.post("/api/controls/limits", json={"warn_threshold": 1.5})
    assert bad.status_code == 400 and "warn_threshold" in str(bad.json())
    assert client.post("/api/controls/limits", json={"hold_min": 25}).status_code == 200
    assert svc.engine.limits.hold_min == 25 and svc.db.limits().hold_min == 25
    log = client.get("/api/audit?source=operators").json()["entries"]
    assert log[0]["action"] == "limits changed" and "hold_min 20 -> 25" in log[0]["reason"]
    assert client.post("/api/controls/mode/turbo").status_code == 400
    assert client.post("/api/controls/notify", json={"feed_down": False}).status_code == 200
    assert client.get("/api/controls").json()["notify"]["feed_down"] is False
