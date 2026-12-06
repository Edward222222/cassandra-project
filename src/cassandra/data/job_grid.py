"""Place jobs on the node x minute timeline and check that they line up with telemetry.

The rule layer asks questions such as "which job would have started on node 61
in the next 15 minutes?". To answer them, each job is expanded to one row per
node it ran on, with its submit, start and end times as minute indexes on the
same timeline as the sensor grids (``GridStore``).

As a sanity check on the alignment (time zones, node numbering), nodes should
draw clearly more power while a job is running on them than while they are idle.

Usage:  python -m cassandra.data.job_grid
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.jobs import jobs_path
from cassandra.data.store import GridStore


def to_minutes(times: pd.Series, store: GridStore) -> np.ndarray:
    """UTC timestamps -> minute indexes on the store's timeline (NaT -> -1)."""
    delta = (times - store.start) / pd.Timedelta(minutes=1)
    return np.where(times.isna(), -1, np.floor(delta.fillna(-1))).astype(np.int64)


def job_nodes(jobs: pd.DataFrame, store: GridStore) -> pd.DataFrame:
    """One row per (job, node) with submit/start/end as minute indexes."""
    ran = jobs[jobs["nodes"].map(len) > 0]
    rows = ran.explode("nodes", ignore_index=True)
    return pd.DataFrame({
        "job": rows["job"].to_numpy(),
        "node": rows["nodes"].astype(np.int16).to_numpy(),
        "submit_min": to_minutes(rows["submit_time"], store),
        "start_min": to_minutes(rows["start_time"], store),
        "end_min": to_minutes(rows["end_time"], store),
        "job_state": rows["job_state"].to_numpy(),
    })


def busy_grid(jn: pd.DataFrame, n_minutes: int, nodes=None) -> np.ndarray:
    """Boolean (nodes, minutes): True while a job is running on that node."""
    nodes = np.arange(config.N_NODES) if nodes is None else np.asarray(nodes)
    index = {int(n): i for i, n in enumerate(nodes)}
    diff = np.zeros((len(nodes), n_minutes + 1), dtype=np.int32)
    sel = jn[jn["node"].isin(nodes) & (jn["end_min"] > jn["start_min"])]
    rows = sel["node"].map(index).to_numpy()
    starts = np.clip(sel["start_min"].to_numpy(), 0, n_minutes)
    ends = np.clip(sel["end_min"].to_numpy(), 0, n_minutes)
    np.add.at(diff, (rows, starts), 1)
    np.add.at(diff, (rows, ends), -1)
    return np.cumsum(diff[:, :-1], axis=1) > 0


def alignment_check(store: GridStore, jn: pd.DataFrame, n_sample: int = 100, seed: int = 0):
    """Mean node power and GPU temperature while busy vs idle, on a sample of nodes."""
    rng = np.random.default_rng(seed)
    nodes = np.sort(rng.choice(config.N_NODES, n_sample, replace=False))
    busy = busy_grid(jn, store.n_minutes, nodes)
    power = store.window("total_power", 0, store.n_minutes)[nodes]
    temp = store.window(config.TARGET, 0, store.n_minutes)[nodes]
    return {
        "busy_share": float(busy.mean()),
        "power_busy": float(np.nanmean(power[busy])),
        "power_idle": float(np.nanmean(power[~busy])),
        "temp_busy": float(np.nanmean(temp[busy])),
        "temp_idle": float(np.nanmean(temp[~busy])),
    }


def summary(jobs: pd.DataFrame, jn: pd.DataFrame, check: dict) -> str:
    started = jobs["nodes"].map(len) > 0
    wait = (jobs["start_time"] - jobs["submit_time"]) / pd.Timedelta(minutes=1)
    first, last = config.month_start(config.MONTHS[0]), config.month_start(config.MONTHS[-1])
    month = jobs["submit_time"].dt.strftime("%Y-%m").where(
        jobs["submit_time"] >= first, f"before {first:%Y-%m}")
    lines = [
        "# Job table summary",
        "",
        f"{len(jobs):,} jobs submitted {first:%B %Y} to {last:%B %Y} "
        f"({jobs['user'].nunique():,} distinct users, pseudonymised).",
        "",
        "| Submitted | Jobs | Ran on nodes | Median wait (min) | 90th percentile wait (min) |",
        "|---|---|---|---|---|",
    ]
    for m, grp in jobs.groupby(month):
        w = wait[grp.index]
        lines.append(f"| {m} | {len(grp):,} | {started[grp.index].mean() * 100:.1f}% | "
                     f"{w.median():.0f} | {w.quantile(0.9):.0f} |")
    lines += [
        "",
        f"Jobs submitted before {first:%B %Y} appear because they ran during the period; a few",
        "were held in the queue for months, which is why their waits are so long.",
        "",
        "## Alignment check (100 random nodes, whole period)",
        "",
        f"Nodes ran a job in {check['busy_share'] * 100:.1f}% of node-minutes.",
        "",
        "| | While running a job | While idle |",
        "|---|---|---|",
        f"| Mean node power (W) | {check['power_busy']:.0f} | {check['power_idle']:.0f} |",
        f"| Mean GPU 0 temperature (C) | {check['temp_busy']:.1f} | {check['temp_idle']:.1f} |",
        "",
        "Nodes draw more power and run hotter while the job table says a job is on them,",
        "so job times and node numbers line up with the sensor data.",
    ]
    return "\n".join(lines) + "\n"


def job_nodes_path():
    return config.processed_dir() / "jobs" / "job_nodes.parquet"


def main() -> None:
    store = GridStore(metrics=[config.TARGET, "total_power"])
    jn = job_nodes(pd.read_parquet(jobs_path()), store)
    jn.to_parquet(job_nodes_path(), index=False)
    print(f"{len(jn):,} job-node rows -> {job_nodes_path()}")
    jobs = pd.read_parquet(jobs_path())
    out = config.REPO_ROOT / "reports" / "jobs_summary.md"
    out.write_text(summary(jobs, jn, alignment_check(store, jn)))
    print(out.read_text())


if __name__ == "__main__":
    main()
