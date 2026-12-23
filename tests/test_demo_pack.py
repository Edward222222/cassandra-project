"""Demo packs (#138): the app on a few days of data, on the usual minute timeline."""
import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.web.clock import Clock
from cassandra.web.db import Database
from cassandra.web.service import MinuteService
from cassandra.web.sources import GANGLIA, JOB_COLUMNS, PACK_FILE, SHOWN, OffsetColumns, Sources
from tests.test_web_service import FixedNow

N = config.N_NODES
LO, HI = 250_000, 250_030                     # a 30-minute pack


def test_offset_columns_reads_by_timeline_minute():
    data = np.arange(2 * 5).reshape(2, 5)     # minutes 100-104
    a = OffsetColumns(data, 100)
    assert a.shape == (2, 105)
    assert a[1, 102] == 7 and a[0, 99] == -1 and a[0, 105] == -1
    assert a[:, 104].tolist() == [4, 9]
    assert a[0, 98:102].tolist() == [-1, -1, 0, 1]


def write_pack(folder):
    (folder / "grids").mkdir()
    for m in SHOWN + GANGLIA:
        g = np.full((N, HI - LO), 50.0, np.float32)
        g[:, -1] = 99.0 if m == config.TARGET else 50.0
        np.save(folder / "grids" / f"{m}.npy", g)
    (folder / "final_test").mkdir()
    for h in (5, 10, 15):
        np.save(folder / "final_test" / f"warn_h{h}.npy", np.zeros((N, HI - LO), np.float16))
        np.save(folder / "final_test" / f"gbm_h{h}.npy", np.zeros((N, HI - LO), np.float16))
    (folder / "job_features").mkdir()
    index = np.full((N, HI - LO), -1, np.int32)
    index[3, :] = 0
    np.save(folder / "job_features" / "job_index.npy", index)
    pd.DataFrame([dict.fromkeys(JOB_COLUMNS, 1.0) | {"job": "j1"}]).to_parquet(
        folder / "job_features" / "job_attrs.parquet")
    (folder / "replay").mkdir()
    pd.DataFrame({"node": [3], "minute": [LO + 1], "risk": [0.1], "qos": [1.0]}).to_parquet(
        folder / "replay" / "test_job_starts.parquet")
    (folder / "model").mkdir()
    (folder / "model" / "drift_reference.json").write_text(json.dumps({}))
    (folder / PACK_FILE).write_text(json.dumps(
        {"start_minute": LO, "stop_minute": HI, "pred_start_minute": LO}))


@pytest.fixture
def pack(tmp_path, monkeypatch):
    write_pack(tmp_path)
    monkeypatch.setenv("CASSANDRA_PROCESSED", str(tmp_path))
    return tmp_path


def service(at_minute):
    src = Sources.load()
    at = (src.store.timestamp(at_minute)).isoformat()
    return MinuteService(src, Clock(override=at, now=FixedNow(datetime(2027, 1, 1, tzinfo=UTC))),
                         Database())


def test_pack_store_reads_the_window_and_nothing_else(pack):
    store = GridStore.from_pack(pack, [config.TARGET], LO, HI)
    w = store.window(config.TARGET, LO - 2, LO + 2)
    assert np.isnan(w[:, :2]).all() and (w[:, 2:] == 50).all()
    assert store.n_minutes == HI and store.first_minute == LO
    start = config.month_start(config.MONTHS[0])                      # same timeline
    assert store.timestamp(LO) == start + pd.Timedelta(minutes=LO)


def test_app_runs_on_a_pack_and_says_what_it_covers(pack):
    assert service(LO - 10).status()["state"] == "before_data"
    svc = service(LO + 20)
    s = svc.status()
    assert s["state"] == "live" and s["pack"]["start"] == svc.when(LO)
    assert svc.fleet()["allocated"][3] == 1                         # job index offset
    end = service(HI + 5).status()
    assert end["state"] == "end_of_data" and end["last_reading"] == svc.when(HI - 1)
    assert svc.hall(at=0)["minute"] >= LO                           # look-back stays in it
    assert svc.model()["drift"][0]["psi"] is None                   # empty reference: no verdict
