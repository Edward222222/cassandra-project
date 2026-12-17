"""The dataset builder must put each reading in the right node/minute cell."""
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cassandra import config
from cassandra.data import grid
from cassandra.data.store import GridStore


@pytest.fixture
def raw(tmp_path, monkeypatch):
    """A tiny raw-data folder with three nodes, in the same layout as M100 ExaData."""
    (tmp_path / "raw").mkdir()
    monkeypatch.setenv("CASSANDRA_RAW", str(tmp_path / "raw"))
    monkeypatch.setenv("CASSANDRA_PROCESSED", str(tmp_path / "processed"))
    monkeypatch.setattr(config, "N_NODES", 3)

    def write(month, rows, metric="gpu0_core_temp"):
        path = config.metric_file(month, metric)
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pa.table({
            "timestamp": pa.array([pd.Timestamp(t, tz="UTC") for t, _, _ in rows],
                                  type=pa.timestamp("ms", tz="UTC")),
            "value": pa.array([v for _, v, _ in rows], type=pa.int32()),
            "node": pa.array([n for _, _, n in rows], type=pa.string()),
        })
        pq.write_table(table, path, row_group_size=2)  # several row groups, to test streaming

    return write


def test_minute_means_gaps_and_filtering(raw):
    raw("22-03", [
        ("2022-03-01 00:00:00", 40, "0"),
        ("2022-03-01 00:00:20", 50, "0"),   # same minute -> mean 45
        ("2022-03-01 00:02:40", 70, "2"),
        ("2022-02-28 23:59:40", 99, "1"),   # belongs to February: ignored
        ("2022-03-01 00:01:00", 60, "7"),   # unknown node: ignored
    ])
    g = grid.build_month("gpu0_core_temp", "22-03")
    assert g.shape == (3, 31 * 1440)
    assert g[0, 0] == 45
    assert g[2, 2] == 70
    assert np.isnan(g[1]).all()       # node 1 had no valid readings
    assert np.isnan(g[0, 1])          # gaps stay missing, never zero


def test_store_joins_months(raw):
    raw("22-02", [("2022-02-28 23:59:30", 60, "1")])
    raw("22-03", [("2022-03-01 00:00:10", 62, "1")])
    grid.main(["--metrics", "gpu0_core_temp", "--months", "22-02", "22-03"])

    store = GridStore(metrics=["gpu0_core_temp"], months=["22-02", "22-03"])
    last_feb = store.minute("2022-02-28 23:59")
    assert store.minute("2022-03-01 00:00") == last_feb + 1
    vals = store.values("gpu0_core_temp", np.array([1, 1]), np.array([last_feb, last_feb + 1]))
    assert list(vals) == [60, 62]
    block = store.window("gpu0_core_temp", last_feb, last_feb + 2)
    assert block.shape == (3, 2)
    assert list(block[1]) == [60, 62]
    # outside the timeline is missing, not an error
    assert np.isnan(store.values("gpu0_core_temp", np.array([1]), np.array([-5])))[0]


def test_ganglia_metrics_read_from_their_own_plugin(raw):
    assert config.metric_file("22-03", "Gpu0_power_usage").parent.parent.name == \
        "plugin=ganglia_pub"
    assert config.metric_file("22-03", "gpu1_core_temp").parent.parent.name == "plugin=ipmi_pub"
    raw("22-03", [("2022-03-01 00:00:05", 200, "1"), ("2022-03-01 00:00:15", 210, "1")],
        metric="Gpu0_power_usage")
    g = grid.build_month("Gpu0_power_usage", "22-03")
    assert g[1, 0] == 205


def test_reduced_ganglia_grids_install_as_float32(raw, tmp_path):
    from cassandra.data import ganglia

    n_min = config.month_minutes("22-03")
    src = tmp_path / "grids_ganglia" / "Gpu0_sm_clock"
    src.mkdir(parents=True)
    g = np.full((3, n_min), np.nan, np.float16)
    g[0, 0] = 1350
    np.savez_compressed(src / "22-03.npz", grid=g)
    lines = ganglia.install(tmp_path / "grids_ganglia", ["Gpu0_sm_clock"], ["22-03", "22-02"])
    out = np.load(grid.grid_path("Gpu0_sm_clock", "22-03"))
    assert out.dtype == np.float32 and out[0, 0] == 1350 and np.isnan(out[1, 0])
    assert lines[1] == "22-02 Gpu0_sm_clock: missing"


def test_months_without_data_read_as_missing(raw):
    raw("21-03", [("2021-03-31 23:59:10", 60, "1")])
    raw("21-09", [("2021-09-01 00:00:10", 55, "1")])
    for m in ("21-03", "21-09"):
        out = grid.grid_path("gpu0_core_temp", m)
        out.parent.mkdir(parents=True, exist_ok=True)
        np.save(out, grid.build_month("gpu0_core_temp", m))
    months = ["21-03", *config.NO_DATA_MONTHS, "21-09"]
    store = GridStore(metrics=["gpu0_core_temp"], months=months)
    last_march = store.minute("2021-03-31 23:59")
    sept = store.minute("2021-09-01 00:00")
    assert store.values("gpu0_core_temp", np.array([1, 1]), np.array([last_march, sept])).tolist() \
        == [60, 55]
    w = store.window("gpu0_core_temp", last_march, sept + 1)
    assert w.shape == (3, sept + 1 - last_march)
    assert np.isnan(w[:, 1:-1]).all() and w[1, 0] == 60 and w[1, -1] == 55
    with pytest.raises(FileNotFoundError):  # a month not declared empty must exist
        GridStore(metrics=["gpu0_core_temp"], months=["21-02", "21-03"])
