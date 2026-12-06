"""What the models predict: the future, h minutes after each sample.

* ``temp_change``: GPU temperature at t + h minus temperature at t. Predicting the
  change rather than the level makes "no change" (persistence) the natural baseline
  and makes models less sensitive to the warmer room from December onwards.
* ``will_cross``: 1 if the node is below 75 C at t and reaches 75 C at any minute in
  (t, t + h]. This is the warning question the rule layer acts on.
"""
from __future__ import annotations

import numpy as np

from cassandra import config


def temp_change(store, nodes, minutes, horizon: int) -> np.ndarray:
    now = store.values(config.TARGET, nodes, minutes)
    return store.values(config.TARGET, nodes, np.asarray(minutes) + horizon) - now


def will_cross(store, nodes, minutes, horizon: int, level: float | None = None) -> np.ndarray:
    """1 where the node is below ``level`` (default 75 C) now and reaches it within ``horizon``."""
    level = config.THRESHOLD_C if level is None else level
    minutes = np.asarray(minutes)
    now = store.values(config.TARGET, nodes, minutes)
    ahead = np.stack([store.values(config.TARGET, nodes, minutes + k)
                      for k in range(1, horizon + 1)])
    reaches = (np.nan_to_num(ahead, nan=-np.inf) >= level).any(axis=0)
    return (reaches & (np.nan_to_num(now, nan=np.inf) < level)).astype(np.int8)
