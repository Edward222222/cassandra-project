"""Training samples: every target must exist, and warm minutes are oversampled."""
import numpy as np

from cassandra import config
from cassandra.ml.sampling import WARM_C, sample
from cassandra.ml.split import Period


class Store:
    def __init__(self):
        rng = np.random.default_rng(0)
        self.t = rng.uniform(30, 80, (config.N_NODES, 400)).astype(np.float32)
        self.t[:, ::7] = np.nan  # gaps, so some candidate targets are missing

    def values(self, metric, nodes, minutes):
        return self.t[nodes, minutes]


def test_all_targets_exist_and_warm_share_is_met():
    store, rng = Store(), np.random.default_rng(1)
    nodes, minutes = sample(store, Period("p", 0, 400), 2000, rng, warm_share=0.5)
    assert len(nodes) == 2000
    for h in config.HORIZONS_MIN:
        assert np.isfinite(store.t[nodes, minutes + h]).all()
    assert (store.t[nodes, minutes] >= WARM_C).mean() >= 0.5
