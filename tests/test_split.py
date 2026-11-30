"""The split must keep tuning and test data out of training, by date."""
import pandas as pd

from cassandra import config
from cassandra.ml.split import LOOKBACK_MIN, periods


class Store:
    start = pd.Timestamp("2021-10-01", tz="UTC")

    def minute(self, ts):
        return int((pd.Timestamp(ts) - self.start) / pd.Timedelta(minutes=1))


def test_periods_are_ordered_and_disjoint():
    p = periods(Store())
    assert p["train_tune"].stop == p["tune"].start
    assert p["tune"].stop == p["test"].start == p["train_final"].stop
    assert p["train_final"].start == p["train_tune"].start


def test_no_sample_label_reaches_the_next_period():
    p = periods(Store())
    h = max(config.HORIZONS_MIN)
    for name in ["train_tune", "tune", "train_final"]:
        r = p[name].sample_range()
        assert r.start - LOOKBACK_MIN >= p[name].start
        assert r[-1] + h < p[name].stop          # furthest target still inside the period


def test_test_period_matches_config_dates():
    p, s = periods(Store()), Store()
    assert p["test"].start == s.minute(config.TEST_START)
    assert p["test"].stop == s.minute(config.TEST_END)
