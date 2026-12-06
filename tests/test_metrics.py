"""Scoring: accuracy overall and when hot, and warnings against threshold events."""
import numpy as np

from cassandra.ml.metrics import accuracy, mae, warning_scores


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


def block():
    """Two nodes, 60 minutes; node 0 crosses 75 C at minute 30 after a quiet spell."""
    temp = np.full((2, 60), 60.0)
    temp[0, 30:35] = 80.0
    return temp


def test_event_warned_with_lead_time_and_correct_alarm():
    temp, warn = block(), np.zeros((2, 60), bool)
    warn[0, 22:30] = True  # first warning 8 minutes before the crossing
    res = warning_scores(warn, temp, horizon=10)
    assert res["events"] == 1 and res["warned"] == 1
    assert res["median_lead_min"] == 8
    assert res["warned_early_share"] == 1.0
    assert res["alarms"] == 1 and res["precision"] == 1.0


def test_late_warning_misses_and_false_alarm_counts():
    temp, warn = block(), np.zeros((2, 60), bool)
    warn[0, 15:17] = True   # 15 min before: outside the 10-minute window, and never followed
    warn[1, 40:43] = True   # node 1 never gets hot: a false alarm
    res = warning_scores(warn, temp, horizon=10)
    assert res["warned"] == 0
    assert res["alarms"] == 2 and res["correct_alarms"] == 0
    assert res["false_alarms_per_day"] == 2 / (60 / 1440)


def test_warnings_while_hot_and_events_at_block_start_are_ignored():
    temp, warn = block(), np.zeros((2, 60), bool)
    temp[1, 3:6] = 80.0     # crossing in the first 10 minutes: no full window, not counted
    warn[0, 30:35] = True   # "warning" while already hot is not a warning
    res = warning_scores(warn, temp, horizon=10)
    assert res["events"] == 1 and res["alarms"] == 0


def test_threshold_alert_at_75_never_warns_in_advance():
    temp = block()
    res = warning_scores(temp >= 75, temp, horizon=10)
    assert res["warned"] == 0 and res["alarms"] == 0


def test_events_follow_the_level():
    temp = block()                           # node 0 at 80 C from minute 30
    temp[1, 40:43] = 76.0                    # node 1 reaches 76 C only
    assert warning_scores(np.zeros((2, 60), bool), temp, 10)["events"] == 2
    assert warning_scores(np.zeros((2, 60), bool), temp, 10, level=78)["events"] == 1
