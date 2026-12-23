"""Read the monthly minute grids as one continuous timeline.

Models need history that can cross a month boundary (a forecast at 00:05 on
1 January uses readings from 31 December), so ``GridStore`` joins the monthly
files into a single minute index starting at the first month. Grids are
memory-mapped, so only the cells that are actually read are loaded.

A demo pack (``from_pack``) keeps the same timeline but holds a single segment of it, a
window of a few days; everything outside the window reads as missing.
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
        self.first_minute = 0
        self._grids = {
            metric: [self._load(metric, m) for m in self.months] for metric in self.metrics
        }

    @classmethod
    def from_pack(cls, folder, metrics, start: int, stop: int) -> GridStore:
        """A store over minutes [start, stop) of the usual timeline, read from a demo pack's
        ``grids/<metric>.npy`` files."""
        store = cls.__new__(cls)
        store.metrics = list(metrics)
        store.months = list(config.MONTHS)
        store.start = config.month_start(store.months[0])
        store.offsets = np.array([start, stop])
        store.first_minute, store.n_minutes = int(start), int(stop)
        store._grids = {m: [np.load(folder / "grids" / f"{m}.npy", mmap_mode="r")]
                        for m in store.metrics}
        return store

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
        keep = np.arange(start, stop, step)
        out = np.full((len(nodes), keep.size), np.nan, np.float32)
        for i, grid in enumerate(self._grids[metric]):
            inside = (keep >= self.offsets[i]) & (keep < self.offsets[i + 1])
            if not inside.any() or grid is None:
                continue
            sel = keep[inside]
            a, b = sel[0] - self.offsets[i], sel[-1] - self.offsets[i] + 1
            out[:, inside] = np.asarray(grid[nodes, a:b])[:, ::step]
        return out

    def window(self, metric: str, start: int, stop: int) -> np.ndarray:
        """Contiguous (N_NODES, stop - start) block of readings, joined across months; NaN
        for minutes the store does not hold."""
        out = np.full((config.N_NODES, max(0, stop - start)), np.nan, np.float32)
        for i, grid in enumerate(self._grids[metric]):
            lo, hi = max(start, self.offsets[i]), min(stop, self.offsets[i + 1])
            if lo < hi and grid is not None:
                out[:, lo - start:hi - start] = grid[:, lo - self.offsets[i]:hi - self.offsets[i]]
        return out
