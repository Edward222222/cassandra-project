"""Choose which node-minutes to train on.

Hot periods are rare (a node crosses 75 C in well under 1% of minutes), so a
uniform sample would teach the models mostly about idle, steady nodes. Training
samples are therefore drawn half uniformly and half from minutes when the GPU is
already warm (>= 60 C). Tuning and test samples are always uniform, so the
results reflect how often things really happen.
"""
from __future__ import annotations

import numpy as np

from cassandra import config

WARM_C = 60.0


def sample(store, period, n: int, rng, warm_share: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """``n`` (node, minute) pairs from ``period``, temperature known now and at every horizon."""
    r = period.sample_range()
    n_warm = int(n * warm_share)
    chosen_nodes, chosen_minutes = [], []
    need = {"uniform": n - n_warm, "warm": n_warm}
    while need["uniform"] > 0 or need["warm"] > 0:
        nodes = rng.integers(0, config.N_NODES, n * 4)
        minutes = rng.integers(r.start, r.stop, n * 4)
        now = store.values(config.TARGET, nodes, minutes)
        valid = np.isfinite(now)
        for h in config.HORIZONS_MIN:  # every target must exist, not just the furthest
            valid &= np.isfinite(store.values(config.TARGET, nodes, minutes + h))
        half = np.arange(len(nodes)) < len(nodes) // 2  # separate draws, so no pair is reused
        for kind, mask in (("uniform", valid & half), ("warm", valid & ~half & (now >= WARM_C))):
            idx = np.flatnonzero(mask)[: need[kind]]
            chosen_nodes.append(nodes[idx])
            chosen_minutes.append(minutes[idx])
            need[kind] -= len(idx)
    return np.concatenate(chosen_nodes), np.concatenate(chosen_minutes)
