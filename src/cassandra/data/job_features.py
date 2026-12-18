"""What each job asked for, laid out per node and minute (issue #122).

Every value here is known when a job starts: its request (nodes, GPUs per node, time
limit, partition and QoS, as the job table records them at submission) and how hot
earlier, already finished jobs of the same job array ran. Nothing about who ran a job is
used. Where several jobs share a node, the most recently started one describes the node.

Built once per timeline and kept on disk:
- ``job_index.npy``: (nodes, minutes) int32, row in the job list of the job running, -1 idle.
- ``jobs_on_node.npy``: (nodes, minutes) uint8, number of jobs running.
- ``job_attrs.parquet``: one row per job with the request and sibling history.

Usage:  python -m cassandra.data.job_features
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data import jobs as job_table
from cassandra.data.job_grid import to_minutes
from cassandra.data.store import GridStore

HOT = config.THRESHOLD_C


def folder():
    return config.processed_dir() / "job_features"


def job_list(jobs: pd.DataFrame, store: GridStore) -> pd.DataFrame:
    """Jobs that ran on at least one node, with start and end as minute indexes."""
    ran = jobs[jobs["nodes"].map(len) > 0].reset_index(drop=True)
    return pd.DataFrame({
        "job": ran["job"], "array": ran["array"], "nodes": ran["nodes"],
        "start_min": to_minutes(ran["start_time"], store),
        "end_min": to_minutes(ran["end_time"], store),
        "num_nodes": ran["num_nodes"].astype("float32"),
        "gpus_per_node": ran["gpus_per_node"].astype("float32"),
        "time_limit_min": ran["time_limit_min"].astype("float32"),
        "partition": pd.to_numeric(ran["partition"], errors="coerce").astype("float32"),
        "qos": pd.to_numeric(ran["qos"], errors="coerce").astype("float32"),
    })


def index_grids(jl: pd.DataFrame, n_minutes: int, path=None) -> tuple[np.ndarray, np.ndarray]:
    """Running job per node-minute (most recently started wins) and how many are running.

    With ``path``, both grids are written straight to disk (they are over 1 GB together)."""
    shape = (config.N_NODES, n_minutes)
    if path is None:
        idx = np.full(shape, -1, np.int32)
        count = np.zeros(shape, np.uint8)
    else:
        idx = np.lib.format.open_memmap(path / "job_index.npy", "w+", np.int32, shape)
        idx[:] = -1
        count = np.lib.format.open_memmap(path / "jobs_on_node.npy", "w+", np.uint8, shape)
    rows = jl[["start_min", "end_min", "nodes"]].copy()
    rows["row"] = np.arange(len(jl))
    rows = rows.explode("nodes").dropna(subset=["nodes"])
    rows = rows[(rows["end_min"] > rows["start_min"]) & (rows["end_min"] > 0)
                & (rows["start_min"] < n_minutes)]
    rows = rows.sort_values("start_min", kind="stable")
    node = rows["nodes"].astype(int).to_numpy()
    s = np.clip(rows["start_min"].to_numpy(), 0, n_minutes)
    e = np.clip(rows["end_min"].to_numpy(), 0, n_minutes)
    r = rows["row"].to_numpy()
    ok = node < config.N_NODES
    for n, a, b, k in zip(node[ok], s[ok], e[ok], r[ok], strict=True):
        idx[n, a:b] = k
    for n in range(config.N_NODES):  # one node at a time keeps memory small
        sel = ok & (node == n)
        diff = np.zeros(n_minutes + 1, np.int32)
        np.add.at(diff, s[sel], 1)
        np.add.at(diff, e[sel], -1)
        count[n] = np.clip(np.cumsum(diff[:-1]), 0, 255)
    return idx, count


def job_peaks(store: GridStore, idx: np.ndarray, n_jobs: int, block: int = 20_000):
    """Hottest GPU 0 reading on any node while each job was the node's current job."""
    peak = np.full(n_jobs, -np.inf, np.float32)
    for lo in range(0, idx.shape[1], block):
        hi = min(lo + block, idx.shape[1])
        temp = store.window(config.TARGET, lo, hi)
        j = idx[:, lo:hi]
        ok = (j >= 0) & np.isfinite(temp)
        np.maximum.at(peak, j[ok], temp[ok])
    return np.where(np.isfinite(peak), peak, np.nan)


def sibling_history(jl: pd.DataFrame, peak: np.ndarray) -> pd.DataFrame:
    """For each job: mean peak and share reaching HOT among its array's jobs that had
    finished before it started. NaN when there are none (most jobs are not in arrays)."""
    mean = np.full(len(jl), np.nan, np.float32)
    hot = np.full(len(jl), np.nan, np.float32)
    df = jl[["array", "start_min", "end_min"]].copy()
    df["peak"] = peak
    df["row"] = np.arange(len(jl))
    multi = df.groupby("array")["row"].transform("size") > 1
    for _, g in df[multi & df["array"].notna()].groupby("array"):
        done = g[np.isfinite(g["peak"])].sort_values("end_min")
        ends = done["end_min"].to_numpy()
        csum = np.cumsum(done["peak"].to_numpy())
        chot = np.cumsum(done["peak"].to_numpy() >= HOT)
        k = np.searchsorted(ends, g["start_min"].to_numpy(), side="right")
        has = k > 0
        rows = g["row"].to_numpy()[has]
        mean[rows] = csum[k[has] - 1] / k[has]
        hot[rows] = chot[k[has] - 1] / k[has]
    return pd.DataFrame({"siblings_peak": mean, "siblings_hot": hot})


class JobInfo:
    """Per node-minute job inputs, read from the files built by ``build``."""

    def __init__(self, path=None):
        path = path or folder()
        self.index = np.load(path / "job_index.npy", mmap_mode="r")
        self.count = np.load(path / "jobs_on_node.npy", mmap_mode="r")
        attrs = pd.read_parquet(path / "job_attrs.parquet")
        self.attrs = attrs[ATTR_COLUMNS].to_numpy(np.float32)

    def values(self, nodes, minutes) -> np.ndarray:
        """(samples, len(ATTR_COLUMNS) + 1): jobs on the node, then the current job's attrs."""
        nodes, minutes = np.asarray(nodes), np.asarray(minutes)
        out = np.full((len(nodes), len(ATTR_COLUMNS) + 1), np.nan, np.float32)
        inside = (minutes >= 0) & (minutes < self.index.shape[1])
        n, m = nodes[inside], minutes[inside]
        out[inside, 0] = self.count[n, m]
        j = self.index[n, m]
        has = j >= 0
        rows = np.flatnonzero(inside)[has]
        out[rows, 1:] = self.attrs[j[has]]
        return out


ATTR_COLUMNS = ["num_nodes", "gpus_per_node", "time_limit_min", "partition", "qos",
                "in_array", "siblings_peak", "siblings_hot"]


def build(store: GridStore | None = None, path=None) -> None:
    store = store or GridStore(metrics=[config.TARGET])
    path = path or folder()
    path.mkdir(parents=True, exist_ok=True)
    jl = job_list(job_table.build(store.months), store)
    idx, count = index_grids(jl, store.n_minutes, path)
    peak = job_peaks(store, idx, len(jl))
    attrs = pd.concat([jl.drop(columns=["nodes"]), sibling_history(jl, peak)], axis=1)
    attrs["in_array"] = (attrs["array"] != attrs["job"]).astype("float32")
    attrs["peak"] = peak
    idx.flush()
    count.flush()
    attrs.to_parquet(path / "job_attrs.parquet", index=False)
    print(f"{len(jl):,} jobs; {attrs['in_array'].mean():.1%} in job arrays; "
          f"{attrs['siblings_peak'].notna().mean():.1%} with finished siblings at start")


if __name__ == "__main__":
    build()
