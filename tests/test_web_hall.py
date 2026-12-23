"""Data hall (#133): the hall at any minute in the last week, and the hot-node timeline."""
import numpy as np
from fastapi.testclient import TestClient

from cassandra import config
from cassandra.web.app import create_app
from tests.test_web_controls import setup
from tests.test_web_service import make


def test_hall_now_and_looking_back():
    svc, client, _ = setup(110)                       # node 7 held from 101 to 121
    now = client.get("/api/hall").json()
    assert now["live"] and now["minute"] == 110 and [h["node"] for h in now["held"]] == [7]
    back = client.get("/api/hall?at=95").json()
    assert not back["live"] and back["minute"] == 95 and back["held"] == []
    assert client.get("/api/hall?at=105").json()["held"][0]["node"] == 7
    assert client.get("/api/hall?at=500").json()["minute"] == 110     # never ahead of now
    assert client.get("/api/hall?span=2y").status_code == 400


def test_timeline_peaks_hot_nodes_per_bucket():
    svc, _ = make(110)
    grid = svc.src.store.grids[config.TARGET]
    grid[:, :] = 40.0
    grid[:3, 80] = 80.0                               # three hot nodes for one minute
    tl = TestClient(create_app(svc)).get("/api/hall?span=1h").json()["timeline"]
    assert tl["step_min"] == 1 and len(tl["peaks"]) == 60
    assert tl["peaks"][80 - tl["start_minute"]] == 3 and max(tl["peaks"]) == 3
    six = svc.hall(span="6h")["timeline"]
    assert six["step_min"] == 5 and max(p for p in six["peaks"] if p is not None) == 3
    assert np.isfinite(svc._hot_days[0][0][:111]).all()           # cached up to now
