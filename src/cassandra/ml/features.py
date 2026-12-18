"""What the models see: features built only from readings at or before each minute.

A sample is one (node, minute t). Every feature uses readings from minutes <= t,
the same information a live system would have at that moment. Job context comes
from jobs that had already *started* by t; nothing about a job's future (its end
time, or jobs not yet started) is used.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore

TEMP_LAGS = (1, 2, 5, 10, 15, 30)
POWER_LAGS = (1, 2, 5, 10, 15)
IDLE = np.iinfo(np.uint16).max  # "no job running" in the job-age grid
UNKNOWN = IDLE - 1  # job table missing or incomplete: whether a job runs is not known

# name -> plain-English description (used in reports/features.md)
FEATURES: dict[str, str] = {
    "temp": "GPU 0 temperature now (C)",
    **{f"temp_d{k}": f"Change in GPU temperature over the last {k} min" for k in TEMP_LAGS},
    "temp_mean5": "Average GPU temperature over the last 5 min",
    "temp_std5": "Variability of GPU temperature over the last 5 min",
    "temp_max30": "Highest GPU temperature in the last 30 min",
    "power": "Node power now (W)",
    **{f"power_d{k}": f"Change in node power over the last {k} min" for k in POWER_LAGS},
    "power_mean5": "Average node power over the last 5 min",
    "cpu_power": "CPU 0 power now (W)",
    "cpu_power_d5": "Change in CPU power over the last 5 min",
    "fan": "Fan 0 speed now (RPM)",
    "fan_d5": "Change in fan speed over the last 5 min",
    "ambient": "Air temperature at the node inlet (C)",
    "vdd_temp": "CPU voltage-regulator temperature (C)",
    "vdd_temp_d5": "Change in voltage-regulator temperature over the last 5 min",
    "cpu_temp": "CPU 0 core temperature (C); often missing",
    "job_running": "1 if a job is running on the node now",
    "job_age": "Minutes since the current job started (capped at 1 day)",
    "hour_sin": "Time of day (sine)",
    "hour_cos": "Time of day (cosine)",
}
FEATURE_NAMES = list(FEATURES)

# Extra inputs tested in #100, added after the columns above when ``extra=True``.
OTHER_GPUS = ("gpu1_core_temp", "gpu3_core_temp", "gpu4_core_temp")
EXTRA_FEATURES: dict[str, str] = {
    "other_gpu_max": "Hottest of the node's other three GPUs now (C)",
    "other_gpu_mean": "Average of the node's other three GPUs now (C)",
    "other_gpu_max_d5": "Change in the hottest other GPU over the last 5 min",
    "mem_temp": "GPU 0 memory temperature now (C)",
    "mem_temp_d5": "Change in GPU 0 memory temperature over the last 5 min",
    "gpu_power": "GPU 0 power now (W)",
    "gpu_power_d1": "Change in GPU 0 power over the last 1 min",
    "gpu_power_d5": "Change in GPU 0 power over the last 5 min",
    "gpu_power_mean5": "Average GPU 0 power over the last 5 min",
    "gpu_clock": "GPU 0 clock speed now (MHz)",
    "gpu_clock_d5": "Change in GPU 0 clock speed over the last 5 min",
    "gpus_power": "Power of all four GPUs together now (W)",
}
EXTRA_METRICS = [*OTHER_GPUS, "gpu0_mem_temp", *config.GANGLIA_METRICS]

# Job inputs tested in #122 (``cassandra.data.job_features``), added after any other columns
# when the builder is given a JobInfo. All known when the job starts.
JOB_FEATURES: dict[str, str] = {
    "jobs_on_node": "Number of jobs running on the node now",
    "job_nodes": "Nodes the current job asked for",
    "job_gpus_per_node": "GPUs per node the current job asked for",
    "job_time_limit": "Time limit the current job asked for (min)",
    "job_partition": "Partition the current job was submitted to (code)",
    "job_qos": "Quality-of-service level of the current job (code)",
    "job_in_array": "1 if the current job is part of a job array",
    "job_siblings_peak": "Mean hottest GPU 0 reading of the job's finished array siblings (C)",
    "job_siblings_hot": "Share of the job's finished array siblings that reached 75 C",
}

# Rack and neighbour inputs tested in #99 (room layout in ``cassandra.data.racks``), added
# after any other columns when ``rack=True``.
RACK_FEATURES: dict[str, str] = {
    "rack_temp_mean": "Average GPU 0 temperature of the other nodes in the rack now (C)",
    "rack_temp_max": "Hottest GPU 0 among the other nodes in the rack now (C)",
    "rack_temp_d5": "Change in the rack's average GPU 0 temperature over the last 5 min",
    "rack_power_mean": "Average power of the other nodes in the rack now (W)",
    "above_temp": "GPU 0 temperature of the node directly above (C)",
    "below_temp": "GPU 0 temperature of the node directly below (C)",
    "row_temp_mean": "Average GPU 0 temperature of the racks beside this one in the row (C)",
    "height": "Position in the rack (0 = bottom, 19 = top)",
}


def job_age_grid(job_nodes: pd.DataFrame, n_minutes: int) -> np.ndarray:
    """(N_NODES, minutes) uint16: minutes since the running job started, IDLE if none.

    Only start times are used to fill the grid forward; a job's end time only marks
    where to stop, which at minute t a live system also knows (the job is still running).
    """
    age = np.full((config.N_NODES, n_minutes), IDLE, dtype=np.uint16)
    jn = job_nodes[(job_nodes["end_min"] > job_nodes["start_min"])
                   & (job_nodes["end_min"] > 0) & (job_nodes["start_min"] < n_minutes)]
    jn = jn.sort_values("start_min")  # later jobs overwrite earlier ones on shared nodes
    for node, start, end in zip(jn["node"].to_numpy(), jn["start_min"].to_numpy(),
                                jn["end_min"].to_numpy(), strict=True):
        lo, hi = max(start, 0), min(end, n_minutes)
        age[node, lo:hi] = np.minimum(np.arange(lo - start, hi - start), 1440)
    return age


def job_age_path():
    return config.processed_dir() / "grids" / "job_age.npy"


def load_job_age(store: GridStore) -> np.ndarray:
    """Job-age grid for ``store``'s timeline, built from the job list on first use."""
    from cassandra.data.job_grid import job_nodes_path

    path = job_age_path()
    if not path.exists():
        jn = pd.read_parquet(job_nodes_path(), columns=["node", "start_min", "end_min"])
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, job_age_grid(jn, store.n_minutes))
    return np.load(path, mmap_mode="r")


def never_seen(*Xs: np.ndarray) -> np.ndarray:
    """Columns that are missing in every row of any of the training sets.

    Gradient-boosted trees cannot be built on such a column (for example, no job in a fold's
    training months had finished array siblings). Callers set these columns to 0 in training
    and scoring alike, which leaves the model unchanged everywhere else."""
    return np.flatnonzero(np.logical_or.reduce([np.isnan(X).all(axis=0) for X in Xs]))


class FeatureBuilder:
    def __init__(self, store: GridStore, job_age: np.ndarray | None = None, extra: bool = False,
                 rack: bool = False, job_info=None):
        self.store = store
        self.job_age = job_age
        self.extra = extra
        self.rack = rack
        self.job_info = job_info
        self._summaries = None
        self.names = (FEATURE_NAMES + (list(EXTRA_FEATURES) if extra else [])
                      + (list(RACK_FEATURES) if rack else [])
                      + (list(JOB_FEATURES) if job_info is not None else []))

    def _v(self, metric, nodes, minutes, back=0):
        return self.store.values(metric, nodes, minutes - back)

    def build(self, nodes: np.ndarray, minutes: np.ndarray) -> np.ndarray:
        """Float32 matrix (samples, len(FEATURE_NAMES)); NaN marks a missing sensor."""
        nodes, minutes = np.asarray(nodes), np.asarray(minutes)
        v, tgt = self._v, config.TARGET
        temp = v(tgt, nodes, minutes)
        cols = [temp] + [temp - v(tgt, nodes, minutes, k) for k in TEMP_LAGS]
        last5 = np.stack([v(tgt, nodes, minutes, k) for k in range(5)])
        last30 = np.stack([v(tgt, nodes, minutes, k) for k in range(31)])
        power = v("total_power", nodes, minutes)
        p5 = np.stack([v("total_power", nodes, minutes, k) for k in range(5)])
        with warnings.catch_warnings():  # all-missing windows give NaN, which is intended
            warnings.simplefilter("ignore", RuntimeWarning)
            cols += [np.nanmean(last5, 0), np.nanstd(last5, 0), np.nanmax(last30, 0)]
            cols += [power] + [power - v("total_power", nodes, minutes, k) for k in POWER_LAGS]
            cols.append(np.nanmean(p5, 0))
        for metric in ("p0_power", "fan0_0"):
            now = v(metric, nodes, minutes)
            cols += [now, now - v(metric, nodes, minutes, 5)]
        cols.append(v("ambient", nodes, minutes))
        vdd = v("p0_vdd_temp", nodes, minutes)
        cols += [vdd, vdd - v("p0_vdd_temp", nodes, minutes, 5)]
        cols.append(v("p0_core0_temp", nodes, minutes))

        if self.job_age is not None:
            age = self.job_age[nodes, minutes].astype(np.float32)
            running = (age != IDLE).astype(np.float32)
            unknown = age == UNKNOWN
            running[unknown] = np.nan
            cols += [running, np.where(running == 1, age, np.nan).astype(np.float32)]
        else:
            cols += [np.full(len(nodes), np.nan, np.float32)] * 2

        minute_of_day = (self.store.start.hour * 60 + self.store.start.minute + minutes) % 1440
        angle = minute_of_day / 1440 * 2 * np.pi
        cols += [np.sin(angle).astype(np.float32), np.cos(angle).astype(np.float32)]
        if self.extra:
            cols += self._extra(nodes, minutes)
        if self.rack:
            cols += self._rack(nodes, minutes, temp, power)
        if self.job_info is not None:
            cols += list(self.job_info.values(nodes, minutes).T)
        return np.column_stack(cols).astype(np.float32)

    def _rack(self, nodes, minutes, temp, power) -> list[np.ndarray]:
        from cassandra.data import racks

        if self._summaries is None:  # built once per store, for the whole timeline
            self._summaries = {m: racks.RackSummary(self.store, m)
                               for m in (config.TARGET, "total_power")}
        t, p = self._summaries[config.TARGET], self._summaries["total_power"]
        tgt = config.TARGET
        h = racks.height(nodes)
        above = np.where(h < racks.NODES_PER_RACK - 1, nodes + 1, -1)
        below = np.where(h > 0, nodes - 1, -1)

        def node_temp(other):
            out = np.full(minutes.shape, np.nan, np.float32)
            ok = other >= 0
            out[ok] = self._v(tgt, other[ok], minutes[ok])
            return out

        rack_now = t.others_mean(nodes, minutes, temp)
        rack_then = t.others_mean(nodes, minutes - 5, self._v(tgt, nodes, minutes, 5))
        return [rack_now, t.others_max(nodes, minutes, temp), rack_now - rack_then,
                p.others_mean(nodes, minutes, power), node_temp(above), node_temp(below),
                t.row_mean(nodes, minutes),
                h.astype(np.float32)]

    def _extra(self, nodes, minutes) -> list[np.ndarray]:
        v = self._v
        others = np.stack([v(m, nodes, minutes) for m in OTHER_GPUS])
        others5 = np.stack([v(m, nodes, minutes, 5) for m in OTHER_GPUS])
        mem = v("gpu0_mem_temp", nodes, minutes)
        pw = v("Gpu0_power_usage", nodes, minutes)
        pw5 = np.stack([v("Gpu0_power_usage", nodes, minutes, k) for k in range(5)])
        clock = v("Gpu0_sm_clock", nodes, minutes)
        gpus = np.stack([v(f"Gpu{g}_power_usage", nodes, minutes) for g in range(4)])
        with warnings.catch_warnings():  # all-missing gives NaN, which is intended
            warnings.simplefilter("ignore", RuntimeWarning)
            omax = np.nanmax(others, 0)
            return [omax, np.nanmean(others, 0), omax - np.nanmax(others5, 0),
                    mem, mem - v("gpu0_mem_temp", nodes, minutes, 5),
                    pw, pw - v("Gpu0_power_usage", nodes, minutes, 1),
                    pw - v("Gpu0_power_usage", nodes, minutes, 5), np.nanmean(pw5, 0),
                    clock, clock - v("Gpu0_sm_clock", nodes, minutes, 5),
                    gpus.sum(0)]  # NaN if any GPU's reading is missing
