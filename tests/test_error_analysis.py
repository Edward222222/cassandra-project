"""Error analysis helpers: repeat alarms, event outcomes and binned errors."""
import numpy as np

from cassandra.ml.error_analysis import alarm_episodes, binned_error, event_outcomes, reaches_hot
from cassandra.ml.metrics import warning_scores


def test_cooldown_merges_repeat_alarms():
    warn = np.zeros((1, 60), bool)
    warn[0, [5, 6, 10, 30]] = True          # runs start at 5, 10 and 30
    assert alarm_episodes(warn, 0).sum() == 3
    assert np.flatnonzero(alarm_episodes(warn, 10)).tolist() == [5, 30]  # 10 is a repeat
    assert np.flatnonzero(alarm_episodes(warn, 30)).tolist() == [5]


def test_reaches_hot_looks_ahead_only():
    hot = np.zeros((1, 30), bool)
    hot[0, 20] = True
    out = reaches_hot(hot, np.array([0, 0, 0]), np.array([5, 19, 20]), 15)
    assert out.tolist() == [True, True, False]


def test_event_outcomes_match_warning_scores():
    rng = np.random.default_rng(0)
    temp = rng.uniform(60, 80, (5, 300))
    warn = rng.random((5, 300)) < 0.2
    en, ec, warned, lead = event_outcomes(warn, temp, 10)
    s = warning_scores(warn, temp, 10)
    assert len(en) == s["events"] and warned.sum() == s["warned"]
    assert np.median(lead[warned]) == s["median_lead_min"]


def test_binned_error():
    err = np.array([1.0, 2.0, 3.0, 4.0])
    rows = binned_error(err, np.array([10, 20, 30, 40]), ((0, 25, "low"), (25, 50, "high")))
    assert rows[0] == {"bin": "low", "share": 0.5, "error_c": 1.5}
    assert rows[1]["error_c"] == 3.5
