"""Job tables: parsing, pseudonymisation and alignment with the minute grid."""
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cassandra import config
from cassandra.data import job_grid, jobs
from cassandra.data.pseudonymise import Pseudonymiser

KEY_A = bytes(range(32))
KEY_B = bytes(range(1, 33))


@pytest.mark.parametrize("text, expected", [
    ("[675]", [675]),
    ("[359, 436]", [359, 436]),
    ("[12-14,20]", [12, 13, 14, 20]),
    (None, []),
    (float("nan"), []),
])
def test_parse_nodes(text, expected):
    assert jobs.parse_nodes(text) == expected


@pytest.mark.parametrize("text, minutes", [
    ("30", 30), ("6:00", 6), ("6:40:00", 400), ("1-12:00:00", 2160), ("UNLIMITED", None),
])
def test_parse_time_limit(text, minutes):
    got = jobs.parse_time_limit(text)
    assert (np.isnan(got) if minutes is None else got == minutes)


def test_pseudonyms_are_stable_keyed_and_unlinkable():
    ids = pd.Series([1167, 41, 1167])
    a, b = Pseudonymiser(KEY_A), Pseudonymiser(KEY_B)
    users = a.user(ids)
    assert users[0] == users[2] != users[1]          # same person -> same pseudonym
    assert a.user(ids).tolist() == users.tolist()    # deterministic under one key
    assert set(b.user(ids)).isdisjoint(users)        # a different key unlinks everything
    assert a.user(ids)[0] != a.job(ids)[0]           # user 1167 and job 1167 differ
    assert all(u.startswith("u_") and "1167" not in u for u in users)


def test_short_key_is_rejected():
    with pytest.raises(ValueError):
        Pseudonymiser(b"too short")


@pytest.fixture
def raw_jobs(tmp_path, monkeypatch):
    (tmp_path / "raw").mkdir()
    monkeypatch.setenv("CASSANDRA_RAW", str(tmp_path / "raw"))
    t = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731
    table = pa.table({
        "job_id": pa.array([5866218, 2459560], pa.uint32()),
        "user_id": pa.array([1234, 1733], pa.uint32()),
        "group_id": pa.array([25200, 25200], pa.uint32()),   # identifier that must be dropped
        "job_state": ["COMPLETED", "CANCELLED"],
        "partition": ["1", "1"],
        "qos": ["1", "1"],
        "submit_time": pa.array([t("2022-03-01 00:00"), t("2022-03-01 00:05")],
                                pa.timestamp("ms", tz="UTC")),
        "start_time": pa.array([t("2022-03-01 00:10"), t("2022-03-01 00:06")],
                               pa.timestamp("ms", tz="UTC")),
        "end_time": pa.array([t("2022-03-01 00:20"), t("2022-03-01 00:06")],
                             pa.timestamp("ms", tz="UTC")),
        "time_limit_str": ["30", "6:00"],
        "num_nodes": pa.array([2, 1], pa.uint16()),
        "nodes": ["[3, 4]", None],
        "tres_per_node": ["gres:gpu:4", "gres:gpu:1"],
        "array_job_id": pa.array([5866218, 7777001], pa.uint32()),  # array id is a job id too
    })
    path = config.job_file("22-03")
    path.parent.mkdir(parents=True)
    pq.write_table(table, path)
    return table


def test_no_raw_identifiers_in_output(raw_jobs):
    out = jobs.build(months=["22-03"], pseudonymiser=Pseudonymiser(KEY_A))
    assert list(out.columns) == jobs.OUTPUT_COLUMNS
    assert "user_id" not in out and "job_id" not in out and "group_id" not in out
    text = out.astype(str).to_string()
    for raw in ["5866218", "2459560", "1234", "1733", "25200", "7777001"]:
        assert raw not in text, f"raw identifier {raw} leaked into processed data"


def test_jobs_align_to_grid(raw_jobs, monkeypatch):
    monkeypatch.setattr(config, "N_NODES", 6)
    out = jobs.build(months=["22-03"], pseudonymiser=Pseudonymiser(KEY_A))

    class Store:  # just the timeline, no sensor files needed
        start = config.month_start("22-03")
        n_minutes = 60

    jn = job_grid.job_nodes(out, Store)
    assert len(jn) == 2                               # one job on two nodes; the other never ran
    assert set(jn["node"]) == {3, 4}
    assert jn["start_min"].tolist() == [10, 10] and jn["end_min"].tolist() == [20, 20]
    busy = job_grid.busy_grid(jn, 60)
    assert busy[3, 10:20].all() and not busy[3, 20:].any() and not busy[0].any()


def test_job_request_and_array_are_kept_without_raw_ids(raw_jobs):
    out = jobs.build(months=["22-03"], pseudonymiser=Pseudonymiser(KEY_A))
    assert out["gpus_per_node"].tolist() == [4, 1]
    assert out.loc[0, "array"] == out.loc[0, "job"]     # not in an array: its own id
    assert out.loc[1, "array"] != out.loc[1, "job"]
