"""Everything the dashboard reads, loaded once when the server starts (#127).

- the one-minute grids of every sensor the dashboard shows;
- the final models' predictions for each node-minute: the chance of reaching 75 C within
  5, 10 and 15 minutes, and the forecast change in temperature;
- every job start with its job-start risk and QoS.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.replay import inputs

HORIZONS = (5, 10, 15)
MODEL = "Final models, trained 1 Oct 2021 to 10 Jan 2022"
SHOWN = config.METRICS + config.EXTRA_IPMI


@dataclass
class Sources:
    store: object                      # GridStore, or anything with the same reading methods
    pred_start: int                    # timeline minute of column 0 of every prediction array
    warn: dict[int, np.ndarray]        # horizon -> (nodes, minutes) chance of reaching 75 C
    change: dict[int, np.ndarray]      # horizon -> (nodes, minutes) forecast change, C
    starts: pd.DataFrame               # node, minute, risk, qos of every job start
    model: str = MODEL

    @property
    def pred_stop(self) -> int:
        return self.pred_start + self.warn[15].shape[1]

    def has_predictions(self, minute: int) -> bool:
        return self.pred_start <= minute < self.pred_stop

    @classmethod
    def load(cls) -> Sources:
        store = GridStore(metrics=SHOWN)
        start, _ = inputs.window(store, "test")
        folder = config.processed_dir() / "final_test"
        warn = {h: np.load(folder / f"warn_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        change = {h: np.load(folder / f"gbm_h{h}.npy", mmap_mode="r") for h in HORIZONS}
        starts = pd.read_parquet(inputs.cache_dir() / "test_job_starts.parquet",
                                 columns=["node", "minute", "risk", "qos"])
        return cls(store, start, warn, change, starts)
