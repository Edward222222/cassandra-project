"""The current-inputs version must be the extra-inputs matrix with the extra columns left out."""
import numpy as np

from cassandra.ml.extra_inputs import N_BASE, cols
from cassandra.ml.features import EXTRA_FEATURES, FEATURE_NAMES


def test_versions_differ_only_by_the_extra_columns():
    X = np.arange(4 * (len(FEATURE_NAMES) + len(EXTRA_FEATURES)), dtype=np.float32).reshape(4, -1)
    assert N_BASE == len(FEATURE_NAMES)
    np.testing.assert_array_equal(cols(X, "current"), X[:, :len(FEATURE_NAMES)])
    assert cols(X, "extra") is X
