"""Chronological data split, as minute ranges on the joined timeline.

Every period is a half-open range [start, stop) of minute indexes. A sample at
minute t belongs to a period only if its whole look-back window *and* its
furthest target (t + max horizon) fall inside that period, so no label ever
reaches across into the next period.
"""
from __future__ import annotations

from dataclasses import dataclass

from cassandra import config

LOOKBACK_MIN = 30  # furthest past reading any feature uses


@dataclass(frozen=True)
class Period:
    name: str
    start: int  # first minute (inclusive)
    stop: int   # last minute (exclusive)

    def sample_range(self, horizon: int = max(config.HORIZONS_MIN)) -> range:
        """Minutes that can be used as samples without touching another period."""
        return range(self.start + LOOKBACK_MIN, self.stop - horizon)


def periods(store) -> dict[str, Period]:
    """The four periods used by the project, on ``store``'s timeline."""
    train0, val0 = store.minute(config.TRAIN_START), store.minute(config.VAL_START)
    test0, test1 = store.minute(config.TEST_START), store.minute(config.TEST_END)
    return {
        "train_tune": Period("train_tune", train0, val0),   # fit models while tuning
        "tune": Period("tune", val0, test0),                # choose settings / alarm level
        "train_final": Period("train_final", train0, test0),  # refit with settings fixed
        "test": Period("test", test0, test1),               # never seen; replayed in the app
    }
