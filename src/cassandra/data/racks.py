"""Where each node sits in the room, and per-rack summaries over time.

Layout from the dataset authors (ExaData repository,
``documentation/racks_spatial_distribution.md``): 49 racks of 20 nodes, rack ``r`` holding
nodes ``20r`` to ``20r + 19``, lower node numbers lower in the rack. Node IDs in M100 ExaData
are anonymised (Borghesi et al., 2023) and the layout uses the same anonymised IDs. Checked
against the data: for 90% of nodes the node with the most similar inlet-air temperature is
in the same rack (issue #98).
"""
from __future__ import annotations

import numpy as np

from cassandra import config

NODES_PER_RACK = 20
N_RACKS = config.N_NODES // NODES_PER_RACK
# (X, Y) position of each rack in the room, rack 0 first. Three rows: Y = 2, 6, 10.
RACK_XY = [
    (21, 2), (20, 2), (19, 2), (18, 2), (17, 2), (16, 2), (15, 2), (14, 2), (13, 2), (12, 2),
    (11, 2), (10, 2), (9, 2), (8, 2), (7, 2), (6, 2), (5, 2), (4, 2),
    (20, 6), (19, 6), (18, 6), (17, 6), (16, 6), (15, 6), (14, 6), (12, 6), (11, 6), (10, 6),
    (9, 6), (7, 6), (6, 6), (5, 6), (4, 6),
    (20, 10), (19, 10), (18, 10), (17, 10), (16, 10), (15, 10), (14, 10), (13, 10), (12, 10),
    (11, 10), (10, 10), (9, 10), (7, 10), (6, 10), (5, 10), (4, 10),
]


def rack_of(nodes) -> np.ndarray:
    return np.asarray(nodes) // NODES_PER_RACK


def height(nodes) -> np.ndarray:
    """Position in the rack, 0 at the bottom."""
    return np.asarray(nodes) % NODES_PER_RACK


def row_neighbours(rack: int) -> list[int]:
    """Racks directly beside this one in the same row (X one apart, same Y)."""
    x, y = RACK_XY[rack]
    return [r for r, (xr, yr) in enumerate(RACK_XY) if yr == y and abs(xr - x) == 1]


class RackSummary:
    """Per-rack sums, counts and two largest values of a metric, minute by minute.

    Built once for the whole timeline so features can take "the rest of the rack" without
    reading every node again. Arrays have shape (N_RACKS, n_minutes).
    """

    def __init__(self, store, metric: str, block: int = 20_000):
        n = store.n_minutes
        self.sum = np.zeros((N_RACKS, n), np.float32)
        self.count = np.zeros((N_RACKS, n), np.float32)
        self.top1 = np.full((N_RACKS, n), np.nan, np.float32)
        self.top2 = np.full((N_RACKS, n), np.nan, np.float32)
        for lo in range(0, n, block):
            hi = min(lo + block, n)
            g = store.window(metric, lo, hi).reshape(N_RACKS, NODES_PER_RACK, hi - lo)
            known = np.isfinite(g)
            self.sum[:, lo:hi] = np.where(known, g, 0).sum(1)
            self.count[:, lo:hi] = known.sum(1)
            s = np.sort(np.where(known, g, -np.inf), axis=1)
            t1, t2 = s[:, -1], s[:, -2]
            self.top1[:, lo:hi] = np.where(np.isfinite(t1), t1, np.nan)
            self.top2[:, lo:hi] = np.where(np.isfinite(t2), t2, np.nan)

    def _at(self, arr, racks, minutes):
        inside = (minutes >= 0) & (minutes < arr.shape[1])
        out = np.full(minutes.shape, np.nan, np.float32)
        out[inside] = arr[racks[inside], minutes[inside]]
        return out

    def others_mean(self, nodes, minutes, own):
        """Mean of the other nodes in each node's rack (own reading left out if known)."""
        racks = rack_of(nodes)
        s, c = self._at(self.sum, racks, minutes), self._at(self.count, racks, minutes)
        known = np.isfinite(own)
        s = s - np.where(known, own, 0)
        c = c - known
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(c > 0, s / c, np.nan).astype(np.float32)

    def others_max(self, nodes, minutes, own):
        """Largest reading among the other nodes in each node's rack."""
        racks = rack_of(nodes)
        t1, t2 = self._at(self.top1, racks, minutes), self._at(self.top2, racks, minutes)
        return np.where(np.isfinite(own) & (own == t1), t2, t1).astype(np.float32)

    def row_mean(self, nodes, minutes):
        """Mean over all nodes of the racks beside each node's rack in its row."""
        nb = ROW_NEIGHBOURS[rack_of(nodes)]  # (samples, 2), -1 where there is no neighbour
        s = np.zeros(minutes.shape, np.float32)
        c = np.zeros(minutes.shape, np.float32)
        for k in range(nb.shape[1]):
            has = nb[:, k] >= 0
            if has.any():
                s[has] += self._at(self.sum, nb[has, k], minutes[has])
                c[has] += self._at(self.count, nb[has, k], minutes[has])
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(c > 0, s / c, np.nan).astype(np.float32)


ROW_NEIGHBOURS = np.array([(row_neighbours(r) + [-1, -1])[:2] for r in range(N_RACKS)])
