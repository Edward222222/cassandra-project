"""The cooling-setup input must mark minutes after the change, and nothing else."""
import numpy as np

from cassandra.ml.cooling_change import with_flag


def test_flag_marks_minutes_after_the_change():
    X = np.zeros((4, 3), np.float32)
    out = with_flag(X, np.array([8, 9, 10, 11]), change_min=10)
    assert out.shape == (4, 4)
    assert out[:, -1].tolist() == [0, 0, 1, 1]
    np.testing.assert_array_equal(out[:, :3], X)
