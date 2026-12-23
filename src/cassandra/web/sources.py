"""Everything the dashboard reads, loaded once when the server starts (#127).

- the one-minute grids of every sensor the dashboard shows;
- the final models' predictions for each node-minute: the chance of reaching 75 C within
  5, 10 and 15 minutes, and the forecast change in temperature;
- every job start with its job-start risk and QoS;
- which job ran on each node each minute, and each job's (pseudonymised) details;
- GPU clock speed and power for the four GPUs (Ganglia);
- node health from Nagios every 15 minutes: drained nodes and failing checks;
- the machine room: power meters and PUE, the two liquid cooling loops, the six room air
  units and the outdoor weather, one row per minute (#132).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.replay import inputs

HORIZONS = (5, 10, 15)
MODEL = "Final models, trained 1 Oct 2021 to 10 Jan 2022"
SHOWN = config.METRICS + config.EXTRA_IPMI
GANGLIA = config.GANGLIA_METRICS
JOB_COLUMNS = ["job", "num_nodes", "gpus_per_node", "time_limit_min", "qos", "partition",
               "start_min", "end_min"]


@dataclass
class Sources:
    store: object                      # GridStore, or anything with the same reading methods
    pred_start: int                    # timeline minute of column 0 of every prediction array
    warn: dict[int, np.ndarray]        # horizon -> (nodes, minutes) chance of reaching 75 C
    change: dict[int, np.ndarray]      # horizon -> (nodes, minutes) forecast change, C
    starts: pd.DataFrame               # node, minute, risk, qos of every job start
    job_index: np.ndarray | None = None   # (nodes, minutes) row in jobs, -1 when idle
    jobs: pd.DataFrame | None = None      # one row per job: JOB_COLUMNS
    nagios: pd.DataFrame | None = None    # minute, node, check, value, drained (not-OK rows)
    facility: pd.DataFrame | None = None  # indexed by timeline minute; one column per measure
    model: str = MODEL

    def __post_init__(self):
        self.out_keys, self.out_sets = nagios_out(self.nagios)

    def out_of_service(self, minute: int) -> set[int]:
        """Nodes Nagios shows as drained or down at its latest check (within 15 minutes)."""
        i = np.searchsorted(self.out_keys, minute, side="right") - 1
        if i < 0 or minute - self.out_keys[i] >= 15:
            return set()
        return self.out_sets[i]

    @property
    def pred_stop(self) -> int:
        return self.pred_start + self.warn[15].shape[1]

    def has_predictions(self, minute: int) -> bool:
        return self.pred_start <= minute < self.pred_stop

    @classmethod
    def load(cls) -> Sources:
        store = GridStore(metrics=SHOWN + GANGLIA)
        start, _ = inputs.window(store, "test")
        folder = config.processed_dir() / "final_test"
        warn = {h: np.load(folder / f"warn_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        change = {h: np.load(folder / f"gbm_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        starts = pd.read_parquet(inputs.cache_dir() / "test_job_starts.parquet",
                                 columns=["node", "minute", "risk", "qos"])
        jf = config.processed_dir() / "job_features"
        job_index = np.load(jf / "job_index.npy", mmap_mode="r")
        jobs = pd.read_parquet(jf / "job_attrs.parquet", columns=JOB_COLUMNS)
        return cls(store, start, warn, change, starts, job_index, jobs, load_nagios(store),
                   load_facility(store))


def nagios_out(nagios: pd.DataFrame | None) -> tuple[np.ndarray, list[set[int]]]:
    """For each Nagios check time, the nodes drained or failing ping (out of service)."""
    if nagios is None:
        return np.array([], dtype=np.int64), []
    bad = nagios[nagios["drained"] | ((nagios["check"] == "alive::ping") & (nagios["value"] != 0))]
    keys = np.sort(nagios["minute"].unique())
    groups = {k: set(g["node"].astype(int)) for k, g in bad.groupby("minute")}
    return keys, [groups.get(k, set()) for k in keys]


def load_facility(store) -> pd.DataFrame | None:
    folder = config.processed_dir() / "facility"
    files = sorted(folder.glob("*.parquet")) if folder.exists() else []
    if not files:
        return None
    df = pd.concat([pd.read_parquet(f) for f in files]).sort_index()
    df.index = ((df.index - store.start) // pd.Timedelta(minutes=1)).astype(int)
    df.index.name = "minute"
    return df[df.index >= 0]


def load_nagios(store) -> pd.DataFrame | None:
    folder = config.processed_dir() / "nagios"
    files = sorted(folder.glob("*.parquet")) if folder.exists() else []
    parts = [pd.read_parquet(f) for f in files]
    if not parts:
        return None
    df = pd.concat(parts, ignore_index=True)
    df["minute"] = ((df["timestamp"] - store.start) // pd.Timedelta(minutes=1)).astype("int64")
    return df.drop(columns="timestamp").sort_values("minute", kind="stable").reset_index(drop=True)
