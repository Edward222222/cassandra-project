"""Load the Slurm job tables and turn them into a pseudonymised job list.

Each monthly archive holds a job table (``plugin=job_table``) with one row per job:
when it was submitted, started and ended, which nodes it ran on, and who ran it.
Cassandra needs the timing and node columns to replay "hold the node" decisions
against real jobs. It does not need to know who ran a job, so identifiers are
replaced with keyed pseudonyms before anything is written to disk (see
``pseudonymise.py``), and every column the rule layer does not use is dropped.

Usage:  python -m cassandra.data.jobs
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cassandra import config
from cassandra.data.pseudonymise import Pseudonymiser

# Read only what is needed; everything else in the table (89 columns) is never loaded.
RAW_COLUMNS = [
    "job_id", "user_id", "job_state", "partition", "qos",
    "submit_time", "start_time", "end_time", "time_limit_str", "num_nodes", "nodes",
    "tres_per_node", "array_job_id",
]
OUTPUT_COLUMNS = [
    "job", "user", "job_state", "partition", "qos",
    "submit_time", "start_time", "end_time", "time_limit_min", "num_nodes", "nodes",
    "gpus_per_node", "array",
]
_GPUS = re.compile(r"gpu:(\d+)")

_NODE_TOKEN = re.compile(r"(\d+)(?:-(\d+))?")


def parse_nodes(text) -> list[int]:
    """'[12, 15]' or '[12-14,20]' -> [12, 15] / [12, 13, 14, 20]; missing -> []."""
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return []
    nodes: list[int] = []
    for lo, hi in _NODE_TOKEN.findall(str(text)):
        nodes.extend(range(int(lo), int(hi or lo) + 1))
    return nodes


def parse_gpus(text) -> float:
    """GPUs requested per node from 'gres:gpu:4' (largest if listed twice); none -> NaN."""
    found = _GPUS.findall(str(text)) if isinstance(text, str) else []
    return float(max(int(g) for g in found)) if found else np.nan


def parse_time_limit(text) -> float:
    """Slurm time limit ('30', '6:00', '6:40:00', '1-12:00:00') -> minutes; unknown -> NaN."""
    if not isinstance(text, str) or not text or text.upper() in {"UNLIMITED", "NONE"}:
        return np.nan
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, (m, s) = 0, parts
    else:
        h, m, s = 0, parts[0], 0
    return days * 1440 + h * 60 + m + s / 60


def load_raw(month: str) -> pd.DataFrame:
    """One month's job table, restricted to the columns Cassandra needs."""
    return pq.read_table(config.job_file(month), columns=RAW_COLUMNS).to_pandas()


def build(months=None, pseudonymiser: Pseudonymiser | None = None) -> pd.DataFrame:
    """Pseudonymised job list for the given months, with identifiers removed."""
    pseudo = pseudonymiser or Pseudonymiser.from_environment()
    frames = []
    for month in months or config.MONTHS:
        raw = load_raw(month)
        out = pd.DataFrame({
            "job": pseudo.job(raw["job_id"]),
            "user": pseudo.user(raw["user_id"]),
            "job_state": raw["job_state"],
            "partition": raw["partition"],
            "qos": raw["qos"],
            "submit_time": raw["submit_time"],
            "start_time": raw["start_time"],
            "end_time": raw["end_time"],
            "time_limit_min": raw["time_limit_str"].map(parse_time_limit),
            "num_nodes": raw["num_nodes"],
            "nodes": raw["nodes"].map(parse_nodes),
            "gpus_per_node": raw["tres_per_node"].map(parse_gpus),
            # job arrays share an array id; a job that is not in an array has its own
            "array": pseudo.job(raw["array_job_id"]),
        })
        frames.append(out)
        del raw  # raw identifiers never leave this function
    return pd.concat(frames, ignore_index=True)[OUTPUT_COLUMNS]


def jobs_path():
    return config.processed_dir() / "jobs" / "jobs.parquet"


def main() -> None:
    jobs = build()
    path = jobs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs.to_parquet(path, index=False)
    print(f"{len(jobs):,} jobs -> {path}")


if __name__ == "__main__":
    main()
