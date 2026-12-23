"""Audit log (#58): rule decisions and operator actions together, filtered and paged."""
import pandas as pd
from fastapi.testclient import TestClient

from cassandra.rules.limits import Limits
from cassandra.web.app import create_app
from tests.test_web_service import make


def setup():
    starts = pd.DataFrame({"node": [7, 7], "minute": [101, 105], "risk": [0.0, 0.0],
                           "qos": [1.0, 1.0]})
    svc, now = make(130, starts=starts)
    svc.engine.set_limits(Limits(persist_min=2, hold_min=20))
    return svc, TestClient(create_app(svc))


def test_operator_actions_are_logged_with_the_rules():
    svc, client = setup()
    client.post("/api/alerts/7/100/acknowledge")
    e = client.get("/api/audit").json()["entries"]
    assert [x["source"] for x in e] == ["operators", "rules"]
    assert e[0]["action"] == "alert acknowledge" and "node 7" in e[0]["reason"]
    assert e[1]["action"] == "hold node" and e[1]["actor"] == "rule engine"


def test_filters_and_paging():
    svc, client = setup()
    client.post("/api/alerts/7/100/acknowledge")
    rules = client.get("/api/audit?source=rules").json()["entries"]
    assert [x["source"] for x in rules] == ["rules"]
    assert client.get("/api/audit?action=flag").json()["entries"] == []
    assert len(client.get("/api/audit?node=7").json()["entries"]) == 2
    assert client.get("/api/audit?node=8").json()["entries"] == []
    assert len(client.get("/api/audit?q=acknowledged").json()["entries"]) == 1
    page = client.get("/api/audit?limit=1").json()
    assert len(page["entries"]) == 1 and page["next_before"] is not None
    older = client.get(f"/api/audit?limit=1&before={page['next_before']}").json()["entries"]
    assert older[0]["minute"] < page["next_before"]


def test_delayed_jobs_and_csv():
    svc, client = setup()
    jobs = client.get("/api/delayed-jobs").json()
    assert [(j["node"], j["wait_min"]) for j in jobs] == [(7, 16), (7, 20)]   # newest first
    csv = client.get("/api/audit.csv").text.splitlines()
    assert csv[0].startswith("time,actor,action") and "hold node" in csv[1]
