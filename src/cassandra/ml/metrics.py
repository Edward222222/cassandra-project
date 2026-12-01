"""How models are scored: forecast accuracy and warning quality.

Accuracy is the mean absolute error of the predicted temperature, overall and
when the node is hot. Warning quality asks the operational question: of the
threshold events today's alert fires on, how many did a model warn about in
time, how early, and how many of its alarms were false.
"""
from __future__ import annotations

import numpy as np

HOT_C = 70.0  # "hot": the actual temperature h minutes ahead is at least 70 C


def mae(pred, y, mask=None) -> float:
    """Mean absolute error, optionally only where ``mask`` is True (NaN if nothing selected)."""
    err = np.abs(np.asarray(pred, dtype=np.float64) - np.asarray(y, dtype=np.float64))
    if mask is not None:
        err = err[mask]
    return float(err.mean()) if err.size else float("nan")


def accuracy(pred_change, true_change, now, hot_c: float = HOT_C) -> dict:
    """Error in C overall and when the future temperature is at least ``hot_c``."""
    hot = (np.asarray(now) + np.asarray(true_change)) >= hot_c
    return {
        "error_c": mae(pred_change, true_change),
        "error_hot_c": mae(pred_change, true_change, hot),
        "hot_share": float(hot.mean()),
        "samples": int(len(hot)),
    }
