"""Cross-validation: folds respect time order and pooling adds counts, not percentages."""
from cassandra import config
from cassandra.ml.cross_validation import FOLDS, counts, pool


def test_every_fold_checks_on_later_unseen_data_and_never_the_test_period():
    for _, train_start, check_start, check_stop in FOLDS:
        assert train_start < check_start < check_stop
        assert check_stop <= config.TEST_START


def test_pooling_adds_counts():
    a = counts({"events": 10, "warned": 9, "warned_early_share": 0.5, "alarms": 20,
                "correct_alarms": 15})
    b = counts({"events": 90, "warned": 45, "warned_early_share": 0.2, "alarms": 80,
                "correct_alarms": 40})
    p = pool([a, b], days=10)
    assert p["events"] == 100 and p["warned_share"] == 0.54      # not the mean of 90% and 50%
    assert p["warned_early_share"] == (5 + 18) / 100
    assert p["precision"] == 55 / 100
    assert p["false_alarms_per_day"] == (5 + 40) / 10
