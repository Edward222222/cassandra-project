"""Turn raw 20-second IPMI readings into one-minute grids, one month at a time.

Each metric has ~100-130 million readings per month. Loading a month at once
needs several GB of RAM, so the parquet file is streamed one row group at a
time and readings are averaged into (node, minute) cells with ``np.bincount``.

Output per metric and month: ``<processed>/grids/<metric>/<YY-MM>.npy``, a
float32 array of shape (N_NODES, minutes in month) holding the one-minute mean
reading, NaN where a node sent no reading in that minute.

Usage:  python -m cassandra.data.grid [--metrics M ...] [--months YY-MM ...]
"""
from __future__ import annotations

import argparse
import time

import numpy as np
import pyarrow.parquet as pq

from cassandra import config

_MIN_MS = 60_000
_FLUSH_EVERY = 10_000_000  # readings gathered before each bincount call


def _iter_readings(path):
    """Yield (timestamp_ms, value, node) arrays, one parquet row group at a time."""
    # Node ids are stored as strings; reading them as a dictionary means each
    # distinct id is parsed once per row group instead of once per reading.
    pf = pq.ParquetFile(path, read_dictionary=["node"])
    for i in range(pf.metadata.num_row_groups):
        tbl = pf.read_row_group(i, columns=["timestamp", "value", "node"])
        ts = tbl["timestamp"].to_numpy().astype("datetime64[ms]").astype(np.int64)
        val = tbl["value"].to_numpy(zero_copy_only=False).astype(np.float64)
        nodes = tbl["node"].combine_chunks()
        lookup = np.array([int(x) for x in nodes.dictionary.to_pylist()], dtype=np.int64)
        node = lookup[nodes.indices.to_numpy(zero_copy_only=False)]
        yield ts, val, node


def build_month(metric: str, month: str) -> np.ndarray:
    """One-minute mean grid (N_NODES, minutes) for one metric and month."""
    n_min = config.month_minutes(month)
    size = config.N_NODES * n_min
    sums = np.zeros(size, dtype=np.float64)
    counts = np.zeros(size, dtype=np.float64)
    start_ms = config.month_start(month).value // 1_000_000

    flat_parts, val_parts, pending = [], [], 0

    def flush():
        if flat_parts:
            flat = np.concatenate(flat_parts)
            sums[:] += np.bincount(flat, weights=np.concatenate(val_parts), minlength=size)
            counts[:] += np.bincount(flat, minlength=size)

    for ts, val, node in _iter_readings(config.metric_file(month, metric)):
        minute = (ts - start_ms) // _MIN_MS
        ok = ((minute >= 0) & (minute < n_min) & (node >= 0) & (node < config.N_NODES)
              & np.isfinite(val))
        flat_parts.append(node[ok] * n_min + minute[ok])
        val_parts.append(val[ok])
        pending += int(ok.sum())
        if pending >= _FLUSH_EVERY:
            flush()
            flat_parts, val_parts, pending = [], [], 0
    flush()

    with np.errstate(invalid="ignore", divide="ignore"):
        grid = (sums / counts).astype(np.float32)
    grid[counts == 0] = np.nan
    return grid.reshape(config.N_NODES, n_min)


def grid_path(metric: str, month: str):
    return config.processed_dir() / "grids" / metric / f"{month}.npy"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metrics", nargs="*", default=config.METRICS)
    parser.add_argument("--months", nargs="*", default=config.MONTHS)
    args = parser.parse_args(argv)
    for month in args.months:
        for metric in args.metrics:
            t0 = time.time()
            grid = build_month(metric, month)
            out = grid_path(metric, month)
            out.parent.mkdir(parents=True, exist_ok=True)
            np.save(out, grid)
            print(f"{month} {metric:15s} {np.isfinite(grid).mean() * 100:5.1f}% minutes covered "
                  f"({time.time() - t0:4.1f}s)")


if __name__ == "__main__":
    main()
