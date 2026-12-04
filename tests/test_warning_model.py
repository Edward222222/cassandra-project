"""Warning classifier: threshold curve and choice."""
import numpy as np

from cassandra.ml.warning_model import choose_threshold, f1, threshold_curve


def test_f1_handles_missing_values():
    assert f1(0.5, 0.5) == 0.5
    assert f1(float("nan"), 0.5) == 0.0
    assert f1(0.0, 1.0) == 0.0


def test_curve_trades_events_warned_against_false_alarms():
    temp = np.full((3, 60), 60.0)
    temp[0, 30:35] = 80.0                     # one crossing at minute 30 on node 0
    prob = np.full((3, 60), 0.05)
    prob[0, 24:30] = 0.6                      # confident just before the crossing
    prob[1, 40:42] = 0.3                      # a false alarm on node 1
    prob[2, 10] = np.nan                      # missing features never warn
    curve = {p["threshold"]: p for p in threshold_curve(prob, temp, 10, (0.04, 0.2, 0.5))}
    assert curve[0.04]["precision"] < 1               # warns everywhere: many false alarms
    assert curve[0.2]["warned"] == 1 and curve[0.2]["correct_alarms"] == 1
    assert curve[0.2]["alarms"] == 2                  # also the false alarm on node 1
    assert curve[0.5]["precision"] == 1.0 and curve[0.5]["warned"] == 1
    assert choose_threshold(list(curve.values()))["threshold"] == 0.5
