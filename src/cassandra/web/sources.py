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

import json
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
    reference: dict | None = None         # training-month input statistics (demo packs)
    pack: dict | None = None              # set when running on a demo pack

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
        """The full processed data, or a demo pack if the processed folder holds one."""
        if (config.processed_dir() / PACK_FILE).exists():
            return cls.load_pack(config.processed_dir())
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

    @classmethod
    def load_pack(cls, folder) -> Sources:
        """A demo pack: every source cut to a window of a few days, on the usual timeline."""
        info = json.loads((folder / PACK_FILE).read_text())
        lo, hi = info["start_minute"], info["stop_minute"]
        store = GridStore.from_pack(folder, SHOWN + GANGLIA, lo, hi)
        pf = folder / "final_test"
        warn = {h: np.load(pf / f"warn_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        change = {h: np.load(pf / f"gbm_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        starts = pd.read_parquet(folder / "replay" / "test_job_starts.parquet",
                                 columns=["node", "minute", "risk", "qos"])
        jf = folder / "job_features"
        job_index = OffsetColumns(np.load(jf / "job_index.npy", mmap_mode="r"), lo)
        jobs = pd.read_parquet(jf / "job_attrs.parquet", columns=JOB_COLUMNS)
        ref = folder / "model" / "drift_reference.json"
        src = cls(store, info["pred_start_minute"], warn, change, starts, job_index, jobs,
                  load_nagios(store), load_facility(store))
        src.reference = json.loads(ref.read_text()) if ref.exists() else None
        src.pack = info
        return src


PACK_FILE = "pack.json"


class OffsetColumns:
    """A (nodes, minutes) array that holds only minutes [first, first + width) of the
    timeline but is indexed by timeline minute, like the full array. Minutes it does not hold
    read as ``fill`` (-1: no job)."""

    def __init__(self, data: np.ndarray, first: int, fill: int = -1):
        self.data, self.first, self.fill = data, int(first), fill
        self.shape = (data.shape[0], self.first + data.shape[1])

    def __getitem__(self, key):
        rows, cols = key
        width = self.data.shape[1]
        if isinstance(cols, slice):
            a, b, step = cols.indices(self.shape[1])
            want = np.arange(a, b, step)
        else:
            want = np.asarray(cols)
        local = want - self.first
        ok = (local >= 0) & (local < width)
        picked = self.data[rows, np.clip(local, 0, width - 1)]
        out = np.where(ok, picked, self.fill)
        return out.item() if np.ndim(out) == 0 else out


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
