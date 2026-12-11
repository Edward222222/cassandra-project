"""Bring the Ganglia GPU power and clock grids into the processed-data folder.

The raw Ganglia files are 23 GB for the seven months (one reading per GPU every ~10 s),
too large to move between machines. ``scripts/reduce_ganglia.py`` is run where the
archives were extracted and averages each file into the same one-minute (node, minute)
grid as ``cassandra.data.grid``, stored compressed as float16 (power to within 0.125 W,
clock to within 0.5 MHz). This module turns those files into the float32 ``.npy`` grids
the rest of the pipeline reads. With the raw files at hand, ``python -m cassandra.data.grid
--metrics Gpu0_power_usage ...`` builds the same grids directly.

Usage:  python -m cassandra.data.ganglia <folder holding grids_ganglia/<metric>/<YY-MM>.npz>
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from cassandra import config
from cassandra.data.grid import grid_path


def install(src: Path, metrics=None, months=None) -> list[str]:
    """Copy each reduced grid into place as float32; returns one line per grid."""
    lines = []
    for metric in metrics or config.GANGLIA_METRICS:
        for month in months or config.MONTHS:
            f = Path(src) / metric / f"{month}.npz"
            if not f.exists():
                lines.append(f"{month} {metric}: missing")
                continue
            grid = np.load(f)["grid"].astype(np.float32)
            expected = (config.N_NODES, config.month_minutes(month))
            if grid.shape != expected:
                raise ValueError(f"{f}: shape {grid.shape}, expected {expected}")
            out = grid_path(metric, month)
            out.parent.mkdir(parents=True, exist_ok=True)
            np.save(out, grid)
            lines.append(f"{month} {metric:17s} {np.isfinite(grid).mean() * 100:5.1f}% "
                         "minutes covered")
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("src", type=Path)
    args = parser.parse_args(argv)
    print("\n".join(install(args.src / "grids_ganglia" if (args.src / "grids_ganglia").exists()
                            else args.src)))


if __name__ == "__main__":
    main()
