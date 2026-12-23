"""Overrides (#59): release a hold, cancel cooling, approve or dismiss proposals."""
from fastapi.testclient import TestClient

from cassandra.web.app import create_app
from tests.test_web_controls import later, setup


def test_release_ends_the_hold_and_shortens_it_in_history():
    svc, client, _ = setup(110)                      # node 7 held from minute 101 to 121
    r = client.post("/api/overrides/hold/7/release?reason=job is a known benchmark")
    assert r.status_code == 200
    assert client.get("/api/controls").json()["active"]["holds"] == []
    hold = [d for d in svc.db.decisions_between(0, 200) if d["action"] == "hold node"][0]
    assert hold["hold_until_minute"] == 110 and hold["override"] == "released"
    log = client.get("/api/audit?source=operators").json()["entries"][0]
    assert log["action"] == "hold released" and "11 min early" in log["reason"]
    again = client.post("/api/overrides/hold/7/release?reason=again")
    assert again.status_code == 409


def test_release_needs_a_reason():
    _, client, _ = setup(110)
    assert client.post("/api/overrides/hold/7/release").status_code == 422


def test_approving_a_proposal_applies_it_and_dismissing_does_not():
    for approve in (True, False):
        svc, client, _ = setup(90)
        client.post("/api/controls/mode/advisory")
        svc.clock = later(svc, 102)
        q = client.get("/api/controls").json()["queue"][0]
        r = client.post(f"/api/overrides/proposals/{q['id']}/{'approve' if approve else 'dismiss'}")
        assert r.status_code == 200
        c = client.get("/api/controls").json()
        assert c["queue"] == []
        assert [h["node"] for h in c["active"]["holds"]] == ([7] if approve else [])
        if approve:
            d = svc.db.decisions(102, action="hold node")[0]
            assert d["trigger"] == "approved" and d["hold_until_minute"] == 122
        r = client.post(f"/api/overrides/proposals/{q['id']}/approve")
        assert r.status_code == 409


def test_expired_or_unknown_proposals_are_refused():
    svc, client, _ = setup(90)
    client.post("/api/controls/mode/advisory")
    svc.clock = later(svc, 102)
    q = client.get("/api/controls").json()["queue"][0]
    svc.clock = later(svc, 130)
    r = client.post(f"/api/overrides/proposals/{q['id']}/approve")
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert client.post("/api/overrides/proposals/999/approve").status_code == 404


def test_approval_rechecks_the_limits():
    svc, client, _ = setup(90)
    client.post("/api/controls/mode/advisory")
    svc.clock = later(svc, 102)
    q = client.get("/api/controls").json()["queue"][0]
    client.post("/api/controls/limits", json={"max_holds_per_hour": 0})
    r = client.post(f"/api/overrides/proposals/{q['id']}/approve")
    assert r.status_code == 409 and "holds used" in r.json()["detail"]


def test_cancel_cooling_without_a_request_is_refused():
    svc, _, _ = setup(110)
    client = TestClient(create_app(svc))
    assert client.post("/api/overrides/cooling/0/cancel?reason=not needed").status_code == 409


def test_cancelled_cooling_leaves_the_active_list():
    from cassandra.rules.engine import Action, Decision
    from cassandra.rules.log import record
    svc, client, _ = setup(110)
    svc.db.add_decisions([record(Decision(105, Action.COOL, None, 0, "rack", "rack 0 hot"),
                                 svc.engine.limits, svc.when(105))])
    assert [c["rack"] for c in client.get("/api/controls").json()["active"]["cooling"]] == [0]
    assert client.post("/api/overrides/cooling/0/cancel?reason=chiller fixed").status_code == 200
    assert client.get("/api/controls").json()["active"]["cooling"] == []
    assert client.post("/api/overrides/cooling/0/cancel?reason=again").status_code == 409
