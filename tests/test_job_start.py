"""Scores at job start."""
import numpy as np

from cassandra.ml.job_start import scores_at


def test_perfect_and_useless_scores():
    y = np.array([0, 0, 0, 1, 1])
    good = scores_at(y, np.array([0.1, 0.2, 0.3, 0.8, 0.9]))
    assert good["roc_auc"] == 1 and good["average_precision"] == 1
    assert good["precision_at_80"] == 1 and good["hot_share"] == 0.4
    flat = scores_at(y, np.zeros(5))
    assert flat["roc_auc"] == 0.5 and abs(flat["average_precision"] - 0.4) < 1e-9
