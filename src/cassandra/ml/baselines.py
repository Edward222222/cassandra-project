"""Baselines every model has to beat.

* Persistence: the temperature stays as it is (a predicted change of zero).
* Trend: the temperature keeps changing at the rate it changed over the last
  5 minutes.
* Threshold alert: today's alert fires once the GPU reaches 75 C, so it never
  warns in advance. A lower early-warning level (e.g. 70 C) is the simplest way
  to get a warning before the crossing, and is the fair baseline for warnings.
"""
from __future__ import annotations

import numpy as np

from cassandra.ml.features import FEATURE_NAMES

TREND_WINDOW_MIN = 5
_TEMP_D5 = FEATURE_NAMES.index(f"temp_d{TREND_WINDOW_MIN}")


def persistence(X: np.ndarray, horizon: int) -> np.ndarray:
    """Predicted change in temperature: none."""
    return np.zeros(len(X), dtype=np.float32)


def trend(X: np.ndarray, horizon: int) -> np.ndarray:
    """Predicted change: the last 5 minutes' rate carried on for ``horizon`` minutes.

    Where the 5-minute change is unknown (a gap in the readings) it falls back to
    persistence.
    """
    rate = X[:, _TEMP_D5] / TREND_WINDOW_MIN
    return np.nan_to_num(rate * horizon, nan=0.0).astype(np.float32)


def threshold_alert(temp: np.ndarray, level: float) -> np.ndarray:
    """True where the temperature is at or above ``level`` (missing readings never alert)."""
    return np.nan_to_num(temp, nan=-np.inf) >= level
