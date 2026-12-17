"""Project configuration: where the data lives, the time grid and the data split.

The raw M100 ExaData archives are never stored in the repository. Point
``CASSANDRA_RAW`` at the folder that holds the extracted ``year_month=YY-MM``
folders, and optionally ``CASSANDRA_PROCESSED`` at a fast local disk for the
processed grids (they are regenerable, so they never go in git).
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]

# Months used by the project, oldest first (YY-MM, as in the archive folder names)
MONTHS = ["21-09", "21-10", "21-11", "21-12", "22-01", "22-02", "22-03"]

# Experiment #120 only: a year earlier, October 2020 to March 2021, for more training data.
# April to August 2021 were not downloaded; on a timeline that spans them they read as
# missing. March 2021 holds only 4 days of readings.
EARLY_MONTHS = ["20-10", "20-11", "20-12", "21-01", "21-02", "21-03"]
NO_DATA_MONTHS = ["21-04", "21-05", "21-06", "21-07", "21-08"]

# Node-level IPMI sensors used by the forecaster
METRICS = [
    "gpu0_core_temp",  # the quantity we forecast
    "total_power",
    "p0_power",
    "p0_core0_temp",
    "p0_vdd_temp",
    "fan0_0",
    "ambient",
]
TARGET = "gpu0_core_temp"

# Extra inputs tested in #100. The node's other GPUs (IPMI numbers them 0, 1, 3, 4) and
# GPU 0's memory temperature, plus each GPU's power use and clock speed from Ganglia, which
# numbers the same four GPUs 0-3. Matching by per-node correlation of power with temperature
# (reports/extra_inputs.md): Ganglia Gpu0 = IPMI gpu0, Gpu1 = gpu1, Gpu2 = gpu3, Gpu3 = gpu4.
EXTRA_IPMI = ["gpu1_core_temp", "gpu3_core_temp", "gpu4_core_temp", "gpu0_mem_temp"]
GANGLIA_METRICS = [f"Gpu{g}_{m}" for m in ("power_usage", "sm_clock") for g in range(4)]
N_NODES = 980  # node ids 0-979

# Warning level. The hottest ~1% of GPU readings, just below the ~76-77 C that GPUs are held
# at in this data, with a margin below NVIDIA's V100 limits (thermal qualification 80 C, maximum
# operating 83 C, slowdown 87 C). Stricter levels were tested: reports/threshold_study.md.
THRESHOLD_C = 75
HORIZONS_MIN = (5, 10, 15)  # forecast horizons, minutes ahead

# Chronological split: never random, never tuned on the test months.
#  - tuning:  train on TRAIN_START..VAL_START, choose settings on VAL_START..TEST_START
#  - final:   retrain on TRAIN_START..TEST_START with those settings fixed
#  - test:    TEST_START..TEST_END, never seen; replayed in the web app. Marking starts after
#             the 12 January 2027 deadline, so "now minus 5 years" always lands in test data.
TRAIN_START = pd.Timestamp("2021-10-01", tz="UTC")
VAL_START = pd.Timestamp("2022-01-01", tz="UTC")
TEST_START = pd.Timestamp("2022-01-11", tz="UTC")
TEST_END = pd.Timestamp("2022-04-01", tz="UTC")


def raw_dir() -> Path:
    """Folder holding the extracted ``year_month=YY-MM`` folders."""
    env = os.environ.get("CASSANDRA_RAW")
    candidates = [Path(env)] if env else [
        Path.home() / "Downloads" / "m100",
        REPO_ROOT / "data" / "raw",
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(
        "M100 data not found. Set CASSANDRA_RAW to the folder containing year_month=YY-MM folders."
    )


def processed_dir() -> Path:
    """Folder for regenerable processed data (default: data/processed, ignored by git)."""
    return Path(os.environ.get("CASSANDRA_PROCESSED", REPO_ROOT / "data" / "processed"))


def plugin(metric: str) -> str:
    return "ganglia_pub" if metric in GANGLIA_METRICS else "ipmi_pub"


def metric_file(month: str, metric: str) -> Path:
    return (raw_dir() / f"year_month={month}" / f"plugin={plugin(metric)}"
            / f"metric={metric}" / "a_0.parquet")


def job_file(month: str) -> Path:
    return (raw_dir() / f"year_month={month}" / "plugin=job_table"
            / "metric=job_info_marconi100" / "a_0.parquet")


def month_start(month: str) -> pd.Timestamp:
    return pd.Timestamp(f"20{month}-01", tz="UTC")


def month_minutes(month: str) -> int:
    start = month_start(month)
    return int(((start + pd.offsets.MonthBegin(1)) - start) / pd.Timedelta(minutes=1))
