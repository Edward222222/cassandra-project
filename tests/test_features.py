"""Features may only use the past; targets may only use the future."""
import numpy as np
import pandas as pd

from cassandra import config
from cassandra.ml import targets
from cassandra.ml.features import (
    EXTRA_FEATURES,
    EXTRA_METRICS,
    FEATURE_NAMES,
    IDLE,
    RACK_FEATURES,
    FeatureBuilder,
    job_age_grid,
)


class FakeStore:
    """Same interface as GridStore, backed by small in-memory arrays."""

    def __init__(self, n_nodes=3, n_minutes=120, seed=0):
        rng = np.random.default_rng(seed)
        self.start = pd.Timestamp("2022-01-01", tz="UTC")
        self.n_minutes = n_minutes
        self.grids = {m: (40 + rng.normal(0, 3, (n_nodes, n_minutes))).astype(np.float32)
                      for m in config.METRICS + EXTRA_METRICS}

    def values(self, metric, nodes, minutes):
        nodes, minutes = np.asarray(nodes), np.asarray(minutes)
        out = np.full(minutes.shape, np.nan, np.float32)
        ok = (minutes >= 0) & (minutes < self.n_minutes)
        out[ok] = self.grids[metric][nodes[ok], minutes[ok]]
        return out

    def window(self, metric, start, stop):
        return self.grids[metric][:, start:stop]


def test_feature_matrix_matches_feature_names():
    X = FeatureBuilder(FakeStore()).build(np.array([0, 1]), np.array([40, 60]))
    assert X.shape == (2, len(FEATURE_NAMES))


def test_features_never_use_future_readings():
    store = FakeStore()
    nodes, minutes = np.array([0, 1, 2]), np.array([40, 50, 60])
    before = FeatureBuilder(store).build(nodes, minutes)
    for grid in store.grids.values():
        grid[:, 61:] = 999.0                # rewrite everything after the latest sample
    after = FeatureBuilder(store).build(nodes, minutes)
    np.testing.assert_array_equal(before, after)


def test_future_jobs_are_invisible(monkeypatch):
    monkeypatch.setattr(config, "N_NODES", 3)
    jn = pd.DataFrame({"node": [1], "start_min": [50], "end_min": [90]})
    age = job_age_grid(jn, 120)
    assert age[1, 49] == IDLE and age[1, 50] == 0 and age[1, 55] == 5 and age[1, 90] == IDLE
    store = FakeStore()
    X = FeatureBuilder(store, age).build(np.array([1, 1]), np.array([45, 55]))
    running = X[:, FEATURE_NAMES.index("job_running")]
    assert running.tolist() == [0.0, 1.0]   # at minute 45 the job has not started yet


def test_targets_look_only_ahead():
    store = FakeStore()
    t = store.grids[config.TARGET]
    t[0, :] = 60.0
    t[0, 70] = 80.0
    nodes = np.array([0, 0, 0])
    minutes = np.array([50, 60, 70])
    np.testing.assert_array_equal(targets.temp_change(store, nodes, minutes, 10), [0.0, 20, -20])
    # 50: crossing is 20 min away; 60: within 10 min; 70: already hot, so no warning needed
    assert targets.will_cross(store, nodes, minutes, 10).tolist() == [0, 1, 0]


def test_crossing_label_edges():
    """Counts a crossing exactly h minutes ahead, not h + 1, and never one in the past."""
    store = FakeStore()
    t = store.grids[config.TARGET]
    t[1, :] = 60.0
    t[1, 80] = 75.0                 # reaches the threshold exactly at minute 80
    nodes = np.array([1, 1, 1, 1])
    minutes = np.array([69, 70, 79, 81])
    # 69: 11 min away (outside 10); 70: exactly 10 min; 79: 1 min; 81: the crossing is past
    assert targets.will_cross(store, nodes, minutes, 10).tolist() == [0, 1, 1, 0]
    t[1, 75] = np.nan                # a gap in the readings does not hide a later crossing
    assert targets.will_cross(store, nodes[1:2], minutes[1:2], 10).tolist() == [1]


def test_crossing_label_at_another_level():
    """A study can move the threshold: 76 C counts at 75 C but not at 78 C."""
    store = FakeStore()
    t = store.grids[config.TARGET]
    t[2, :] = 60.0
    t[2, 50] = 76.0
    t[2, 60] = 79.0
    nodes, minutes = np.array([2, 2]), np.array([45, 55])
    assert targets.will_cross(store, nodes, minutes, 10).tolist() == [1, 1]
    assert targets.will_cross(store, nodes, minutes, 10, level=78).tolist() == [0, 1]


def test_extra_inputs_add_named_columns_and_use_only_the_past():
    store = FakeStore()
    nodes, minutes = np.array([0, 1, 2]), np.array([40, 50, 60])
    b = FeatureBuilder(store, extra=True)
    before = b.build(nodes, minutes)
    assert before.shape == (3, len(FEATURE_NAMES) + len(EXTRA_FEATURES))
    assert b.names[-len(EXTRA_FEATURES):] == list(EXTRA_FEATURES)
    # the first columns are unchanged by adding extra inputs
    np.testing.assert_array_equal(before[:, :len(FEATURE_NAMES)],
                                  FeatureBuilder(store).build(nodes, minutes))
    for grid in store.grids.values():
        grid[:, 61:] = 999.0
    np.testing.assert_array_equal(before, FeatureBuilder(store, extra=True).build(nodes, minutes))


def test_extra_gpu_values():
    store = FakeStore()
    for m, val in (("gpu1_core_temp", 50), ("gpu3_core_temp", 70), ("gpu4_core_temp", 60)):
        store.grids[m][0, 40] = val
    for g in range(4):
        store.grids[f"Gpu{g}_power_usage"][0, 40] = 100 + g
    store.grids["Gpu2_power_usage"][1, 40] = np.nan
    X = FeatureBuilder(store, extra=True).build(np.array([0, 1]), np.array([40, 40]))
    col = {n: i for i, n in enumerate(FeatureBuilder(store, extra=True).names)}
    assert X[0, col["other_gpu_max"]] == 70 and X[0, col["other_gpu_mean"]] == 60
    assert X[0, col["gpus_power"]] == 406
    assert np.isnan(X[1, col["gpus_power"]])   # one GPU missing -> total unknown


def test_rack_inputs_add_named_columns_and_use_only_the_past():
    store = FakeStore(n_nodes=config.N_NODES)
    nodes, minutes = np.array([0, 1, 25]), np.array([40, 50, 60])
    b = FeatureBuilder(store, rack=True)
    before = b.build(nodes, minutes)
    assert before.shape == (3, len(FEATURE_NAMES) + len(RACK_FEATURES))
    assert b.names[-len(RACK_FEATURES):] == list(RACK_FEATURES)
    np.testing.assert_array_equal(before[:, :len(FEATURE_NAMES)],
                                  FeatureBuilder(store).build(nodes, minutes))
    for grid in store.grids.values():
        grid[:, 61:] = 999.0
    np.testing.assert_array_equal(before, FeatureBuilder(store, rack=True).build(nodes, minutes))
    assert before[2, -1] == 5                    # node 25 is sixth from the bottom of rack 1


def test_unknown_job_information_reads_as_missing():
    from cassandra.ml.features import UNKNOWN

    store = FakeStore()
    age = np.full((3, 100), IDLE, np.uint16)
    age[0, 40], age[1, 40] = 30, UNKNOWN
    X = FeatureBuilder(store, age).build(np.array([0, 1, 2]), np.array([40, 40, 40]))
    col = FEATURE_NAMES.index("job_age")
    running = X[:, col - 1]
    assert running[0] == 1 and np.isnan(running[1]) and running[2] == 0
    assert X[0, col] == 30 and np.isnan(X[1, col]) and np.isnan(X[2, col])


def test_job_inputs_come_after_the_current_columns():
    from cassandra.ml.features import JOB_FEATURES

    class Info:
        def values(self, nodes, minutes):
            return np.tile(np.arange(len(JOB_FEATURES), dtype=np.float32), (len(nodes), 1))

    store = FakeStore()
    b = FeatureBuilder(store, job_info=Info())
    X = b.build(np.array([0, 1]), np.array([40, 50]))
    assert b.names == FEATURE_NAMES + list(JOB_FEATURES)
    np.testing.assert_array_equal(X[:, :len(FEATURE_NAMES)],
                                  FeatureBuilder(store).build(np.array([0, 1]), np.array([40, 50])))
    assert X[0, len(FEATURE_NAMES):].tolist() == list(range(len(JOB_FEATURES)))


def test_never_seen_finds_columns_missing_in_every_row():
    from cassandra.ml.features import never_seen

    a = np.array([[1, np.nan, np.nan], [2, np.nan, 3]])
    b = np.array([[1, 2, np.nan]])
    assert never_seen(a).tolist() == [1]
    assert never_seen(a, b).tolist() == [1, 2]
