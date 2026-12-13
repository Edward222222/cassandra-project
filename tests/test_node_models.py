"""Node profiles, groups and split models."""
import numpy as np
from sklearn.linear_model import LogisticRegression

from cassandra import config
from cassandra.ml.node_models import fit_split, groups_from, node_profile


class Store:
    def __init__(self, grid):
        self.grid = grid

    def window(self, metric, lo, hi):
        return self.grid[:, lo:hi]


def test_profile_mean_and_hot_share():
    g = np.full((config.N_NODES, 4), 50.0, np.float32)
    g[0] = [70, 80, np.nan, 60]
    p = node_profile(Store(g), 0, 4, block=3)
    np.testing.assert_allclose(p[0], [70, 2 / 3], rtol=1e-6)
    np.testing.assert_allclose(p[1], [50, 0])


def test_groups_are_quartiles_and_missing_nodes_join_the_middle():
    prof = np.column_stack([np.arange(8, dtype=np.float32), np.zeros(8)])
    prof[7, 0] = np.nan
    g = groups_from(prof)
    assert g[:7].tolist() == sorted(g[:7].tolist()) and set(g.tolist()) <= {0, 1, 2, 3}
    assert g[7] == groups_from(prof)[3]


def test_split_falls_back_when_a_part_cannot_be_trained():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(600, 2))
    y = (X[:, 0] > 0).astype(int)
    part = np.r_[np.zeros(400, int), np.ones(150, int), np.full(50, 2)]
    y[400:550] = 0                                    # part 1: one class only
    models = fit_split(LogisticRegression, X, y, part, classifier=True)
    assert models[0] is not None and models[1] is None and models[2] is None
    y2 = y.copy()
    y2[:400] = 0
    y2[:5] = 1                                        # part 0: only 5 crossings
    assert fit_split(LogisticRegression, X, y2, part, classifier=True)[0] is None
    X[:400, 1] = np.nan                               # part 0: an input never seen
    assert fit_split(LogisticRegression, X, y, part, classifier=True)[0] is None
