"""Room layout and per-rack summaries."""
import numpy as np

from cassandra import config
from cassandra.data import racks


class Store:
    def __init__(self, grid):
        self.grid = grid
        self.n_minutes = grid.shape[1]

    def window(self, metric, lo, hi):
        return self.grid[:, lo:hi]


def test_layout():
    assert len(racks.RACK_XY) == racks.N_RACKS == 49
    assert racks.rack_of([0, 19, 20, 979]).tolist() == [0, 0, 1, 48]
    assert racks.height([0, 19, 20]).tolist() == [0, 19, 0]
    assert racks.row_neighbours(0) == [1]
    assert racks.row_neighbours(13) == [12, 14]
    assert racks.row_neighbours(24) == [23]      # gap in the middle row at X = 13


def test_rest_of_rack_leaves_out_the_node_itself():
    g = np.full((config.N_NODES, 3), np.nan, np.float32)
    g[0:4, 1] = [50, 60, 70, 80]                 # four known nodes in rack 0
    g[20:22, 1] = [40, 44]                       # rack 1, beside rack 0
    s = racks.RackSummary(Store(g), "x", block=2)
    nodes, mins = np.array([0, 3, 5]), np.array([1, 1, 1])
    own = g[nodes, mins]
    np.testing.assert_allclose(s.others_mean(nodes, mins, own), [70, 60, 65])
    np.testing.assert_allclose(s.others_max(nodes, mins, own), [80, 70, 80])
    np.testing.assert_allclose(s.row_mean(nodes, mins), [42, 42, 42])
    assert np.isnan(s.others_mean(np.array([0]), np.array([0]), np.array([np.nan]))[0])
