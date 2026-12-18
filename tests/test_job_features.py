"""Job inputs: request parsing, per-node layout, and sibling history using only the past."""
import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data import job_features as jf
from cassandra.data.jobs import parse_gpus


def test_parse_gpus():
    assert parse_gpus("gres:gpu:4") == 4
    assert parse_gpus("gres:gpu:4,gres:gpu:4") == 4
    assert parse_gpus("gres:gpu:0") == 0
    assert np.isnan(parse_gpus(None))


def jobs():
    return pd.DataFrame({
        "job": ["a", "b", "c", "d"], "array": ["x", "x", "x", "d"],
        "nodes": [[0], [0], [1], [1]],
        "start_min": [0, 10, 3, 5], "end_min": [10, 20, 8, 12],
    })


def test_most_recent_job_describes_the_node_and_jobs_are_counted():
    idx, count = jf.index_grids(jobs(), 25)
    assert idx[0, :10].tolist() == [0] * 10 and idx[0, 10:20].tolist() == [1] * 10
    assert idx[0, 20] == -1
    assert idx[1, 3:5].tolist() == [2, 2] and idx[1, 5:12].tolist() == [3] * 7
    assert count[1, 4] == 1 and count[1, 6] == 2 and count[1, 9] == 1
    assert idx.shape == (config.N_NODES, 25)


def test_siblings_use_only_jobs_finished_before_the_start():
    peak = np.array([80.0, 60.0, 70.0, 50.0], np.float32)
    h = jf.sibling_history(jobs(), peak)
    # a: nothing finished before it; b (starts 10): a (ended 10) and c (ended 8) done
    assert np.isnan(h.loc[0, "siblings_peak"])
    assert h.loc[1, "siblings_peak"] == 75 and h.loc[1, "siblings_hot"] == 0.5
    assert np.isnan(h.loc[2, "siblings_peak"])        # c starts at 3: no sibling done
    assert np.isnan(h.loc[3, "siblings_peak"])        # d is not in an array


def test_job_info_values(tmp_path):
    idx, count = jf.index_grids(jobs(), 25)
    np.save(tmp_path / "job_index.npy", idx)
    np.save(tmp_path / "jobs_on_node.npy", count)
    attrs = pd.DataFrame({c: np.arange(4, dtype=np.float32) + 10 * i
                          for i, c in enumerate(jf.ATTR_COLUMNS)})
    attrs.to_parquet(tmp_path / "job_attrs.parquet")
    v = jf.JobInfo(tmp_path).values([0, 0, 2], [15, 22, 5])
    assert v[0, 0] == 1 and v[0, 1:].tolist() == attrs.iloc[1].tolist()
    assert v[1, 0] == 0 and np.isnan(v[1, 1:]).all()   # idle
    assert v[2, 0] == 0
