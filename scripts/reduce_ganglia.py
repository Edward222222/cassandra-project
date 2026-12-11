"""Average the extracted Ganglia GPU files into one-minute grids, so they are small enough to
send. Same method as the project's IPMI grids (cassandra.data.grid): mean reading per node
(0-979) per minute, NaN where a node sent nothing. Output: grids_ganglia/<metric>/<YY-MM>.npz

Run from the m100 folder:  python reduce_ganglia.py
"""
import calendar
import os
import time

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

MONTHS = ["21-09", "21-10", "21-11", "21-12", "22-01", "22-02", "22-03"]
METRICS = [f"Gpu{g}_{m}" for m in ("power_usage", "sm_clock") for g in range(4)]
N_NODES = 980


def build(path, month):
    y, mo = 2000 + int(month[:2]), int(month[3:])
    n_min = calendar.monthrange(y, mo)[1] * 1440
    start = pd.Timestamp(f"{y}-{mo:02d}-01", tz="UTC").value // 1_000_000
    size = N_NODES * n_min
    sums = np.zeros(size)
    counts = np.zeros(size)
    pf = pq.ParquetFile(path, read_dictionary=["node"])
    for i in range(pf.metadata.num_row_groups):
        t = pf.read_row_group(i, columns=["timestamp", "value", "node"])
        ts = t["timestamp"].to_numpy().astype("datetime64[ms]").astype(np.int64)
        val = t["value"].to_numpy(zero_copy_only=False).astype(np.float64)
        n = t["node"].combine_chunks()
        lookup = np.array([int(x) for x in n.dictionary.to_pylist()], dtype=np.int64)
        node = lookup[n.indices.to_numpy(zero_copy_only=False)]
        minute = (ts - start) // 60_000
        ok = (minute >= 0) & (minute < n_min) & (node >= 0) & (node < N_NODES) & np.isfinite(val)
        idx = node[ok] * n_min + minute[ok]
        sums += np.bincount(idx, weights=val[ok], minlength=size)
        counts += np.bincount(idx, minlength=size)
    with np.errstate(invalid="ignore", divide="ignore"):
        grid = (sums / counts).astype(np.float32)
    grid[counts == 0] = np.nan
    return grid.reshape(N_NODES, n_min)


for month in MONTHS:
    for metric in METRICS:
        src = os.path.join(f"year_month={month}", "plugin=ganglia_pub", f"metric={metric}", "a_0.parquet")  # noqa: E501
        out = os.path.join("grids_ganglia", metric, f"{month}.npz")
        if not os.path.exists(src):
            print(f"{month} {metric}: not extracted, skipped")
            continue
        if os.path.exists(out):
            print(f"{month} {metric}: already done")
            continue
        t0 = time.time()
        grid = build(src, month)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        np.savez_compressed(out, grid=grid.astype(np.float16))
        print(f"{month} {metric}: {np.isfinite(grid).mean() * 100:.1f}% of minutes covered "
              f"({time.time() - t0:.0f}s, {os.path.getsize(out) / 1e6:.0f} MB)")
print("done")
