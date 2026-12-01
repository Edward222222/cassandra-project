"""Scoring: accuracy overall and when hot."""
import numpy as np

from cassandra.ml.metrics import accuracy, mae


def test_mae_overall_and_masked():
    assert mae([1, 2, 3], [1, 1, 1]) == 1.0
    assert mae([1, 2, 3], [1, 1, 1], np.array([False, False, True])) == 2.0
    assert np.isnan(mae([1], [1], np.array([False])))


def test_accuracy_hot_means_hot_in_the_future():
    now = np.array([60.0, 68.0, 72.0])
    true = np.array([0.0, 3.0, -5.0])  # future: 60, 71 (hot), 67 (not hot)
    pred = np.array([1.0, 1.0, -1.0])
    res = accuracy(pred, true, now)
    assert res["error_hot_c"] == 2.0
    assert res["hot_share"] == 1 / 3
    assert res["error_c"] == (1 + 2 + 4) / 3
