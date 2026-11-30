"""Summarise the processed grids: coverage, hot readings and threshold events per month.

Writes ``reports/data_summary.md`` so the dataset can be checked at a glance
before any model is trained.

Usage:  python -m cassandra.data.summary
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.grid import grid_path

QUIET_MIN = 10  # an alert only counts as new after 10 minutes below the threshold


def alert_starts(hot: np.ndarray, quiet: int = QUIET_MIN) -> np.ndarray:
    """True where a node is hot now and was not hot in the previous ``quiet`` minutes."""
    recent = np.zeros_like(hot)
    for k in range(1, quiet + 1):
        recent[:, k:] |= hot[:, :-k]
    return hot & ~recent


def split_of(month: str) -> str:
    start = config.month_start(month)
    end = start + pd.offsets.MonthBegin(1)
    parts = []
    if start < config.VAL_START:
        parts.append("train")
    if start < config.TEST_START and end > config.VAL_START:
        parts.append("tuning")
    if end > config.TEST_START:
        parts.append("test")
    return " + ".join(parts)


def summarise() -> str:
    lines = [
        "# Dataset summary",
        "",
        "One-minute grids built from M100 ExaData (980 nodes). Coverage = share of node-minutes",
        "with at least one reading. Hot = GPU 0 at or above "
        f"{config.THRESHOLD_C} C. Events = threshold crossings after "
        f"{QUIET_MIN} quiet minutes (what today's alert would fire on).",
        "",
        "| Month | Split | GPU temp coverage | Lowest metric coverage | Hot minutes | "
        "Nodes reaching 75 C | Threshold events |",
        "|---|---|---|---|---|---|---|",
    ]
    for month in config.MONTHS:
        temp = np.load(grid_path(config.TARGET, month), mmap_mode="r")
        temp = np.asarray(temp)
        cover = {m: float(np.isfinite(np.load(grid_path(m, month), mmap_mode="r")).mean())
                 for m in config.METRICS}
        worst = min(cover, key=cover.get)
        hot = np.nan_to_num(temp, nan=0) >= config.THRESHOLD_C
        events = int(alert_starts(hot).sum())
        lines.append(
            f"| 20{month} | {split_of(month)} | {cover[config.TARGET] * 100:.1f}% | "
            f"{worst} {cover[worst] * 100:.1f}% | {hot.mean() * 100:.2f}% | "
            f"{int(hot.any(axis=1).sum())} | {events:,} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    out = config.REPO_ROOT / "reports" / "data_summary.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(summarise())
    print(out.read_text())


if __name__ == "__main__":
    main()
