"""Baselines: persistence predicts no change, trend carries on the recent rate."""
import numpy as np

from cassandra.ml.baselines import persistence, threshold_alert, trend
from cassandra.ml.features import FEATURE_NAMES


def features(temp_d5):
    X = np.zeros((len(temp_d5), len(FEATURE_NAMES)), np.float32)
    X[:, FEATURE_NAMES.index("temp_d5")] = temp_d5
    return X


def test_persistence_predicts_no_change():
    assert (persistence(features([1.0, -2.0]), 10) == 0).all()


def test_trend_carries_on_the_last_five_minutes():
    # +2.5 C over 5 min = 0.5 C/min, so +5 C after 10 min; a gap falls back to no change
    pred = trend(features([2.5, -1.0, np.nan]), 10)
    np.testing.assert_allclose(pred, [5.0, -2.0, 0.0])


def test_threshold_alert_ignores_missing_readings():
    assert threshold_alert(np.array([74.9, 75.0, np.nan]), 75).tolist() == [False, True, False]
