"""Read the monthly minute grids as one continuous timeline.

Models need history that can cross a month boundary (a forecast at 00:05 on
1 January uses readings from 31 December), so ``GridStore`` joins the monthly
files into a single minute index starting at the first month. Grids are
memory-mapped, so only the cells that are actually read are loaded.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.grid import grid_path


class GridStore:
    def __init__(self, metrics=None, months=None):
        self.metrics = list(metrics or config.METRICS)
        self.months = list(months or config.MONTHS)
        self.start = config.month_start(self.months[0])
        sizes = [config.month_minutes(m) for m in self.months]
        self.offsets = np.concatenate([[0], np.cumsum(sizes)])  # minute where each month starts
        self.n_minutes = int(self.offsets[-1])
        self._grids = {
            metric: [self._load(metric, m) for m in self.months] for metric in self.metrics
        }

    @staticmethod
    def _load(metric: str, month: str):
        """Memory-mapped grid; None for a month known to have no data (read as missing)."""
        if month in config.NO_DATA_MONTHS and not grid_path(metric, month).exists():
            return None
        return np.load(grid_path(metric, month), mmap_mode="r")

    def minute(self, ts) -> int:
        """Minute index of a timestamp on the joined timeline (naive times are taken as UTC)."""
        ts = pd.Timestamp(ts)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return int((ts - self.start) / pd.Timedelta(minutes=1))

    def timestamp(self, minute: int) -> pd.Timestamp:
        return self.start + pd.Timedelta(minutes=int(minute))

    def values(self, metric: str, nodes: np.ndarray, minutes: np.ndarray) -> np.ndarray:
        """Readings at (node, minute) pairs; NaN outside the timeline or where missing."""
        nodes = np.asarray(nodes)
        minutes = np.asarray(minutes)
        out = np.full(minutes.shape, np.nan, dtype=np.float32)
        inside = (minutes >= 0) & (minutes < self.n_minutes)
        month_idx = np.searchsorted(self.offsets, minutes, side="right") - 1
        for i, grid in enumerate(self._grids[metric]):
            sel = inside & (month_idx == i)
            if sel.any() and grid is not None:
                out[sel] = grid[nodes[sel], minutes[sel] - self.offsets[i]]
        return out

    def rows(self, metric: str, nodes, start: int, stop: int, step: int = 1) -> np.ndarray:
        """Readings of a few nodes over a long span, every ``step`` minutes: (nodes, minutes).
        Much faster than ``values`` for this shape, as each node's readings are stored together."""
        nodes = np.asarray(nodes)
        parts = []
        keep = np.arange(start, stop, step)
        for i, grid in enumerate(self._grids[metric]):
            sel = keep[(keep >= self.offsets[i]) & (keep < self.offsets[i + 1])]
            if not sel.size:
                continue
            if grid is None:
                parts.append(np.full((len(nodes), sel.size), np.nan, np.float32))
                continue
            a, b = sel[0] - self.offsets[i], sel[-1] - self.offsets[i] + 1
            parts.append(np.asarray(grid[nodes, a:b])[:, ::step].astype(np.float32))
        return np.concatenate(parts, axis=1) if parts else np.empty((len(nodes), 0), np.float32)

    def window(self, metric: str, start: int, stop: int) -> np.ndarray:
        """Contiguous (N_NODES, stop - start) block of readings, joined across months."""
        parts = []
        for i, grid in enumerate(self._grids[metric]):
            lo, hi = max(start, self.offsets[i]), min(stop, self.offsets[i + 1])
            if lo < hi:
                parts.append(np.full((config.N_NODES, hi - lo), np.nan, np.float32)
                             if grid is None
                             else np.asarray(grid[:, lo - self.offsets[i]:hi - self.offsets[i]]))
        return np.concatenate(parts, axis=1) if parts else np.empty((config.N_NODES, 0), np.float32)
