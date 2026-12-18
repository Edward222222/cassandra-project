"""The TCN must use only past readings, and scoring a whole series must equal scoring windows."""
import numpy as np
import pytest

torch = pytest.importorskip("torch")

from cassandra.ml.sequence_model import TCN, WINDOW, to_input  # noqa: E402


def test_scaled_inputs_mark_missing_readings():
    raw = np.array([[[10.0, np.nan, 30.0]], [[1.0, 2.0, np.nan]]]).transpose(1, 0, 2)[0]
    out = to_input(raw[None], np.array([20.0, 2.0]), np.array([10.0, 1.0]))[0]
    np.testing.assert_allclose(out[0], [-1, 0, 1])
    np.testing.assert_allclose(out[1], [-1, 0, 0])
    np.testing.assert_allclose(out[2:], [[0, 1, 0], [0, 0, 1]])


def test_whole_series_equals_separate_windows_and_ignores_the_future():
    torch.manual_seed(0)
    model = TCN(4).eval()
    x = torch.randn(1, 4, 80)
    with torch.no_grad():
        full = model(x)[0]
        for t in (WINDOW - 1, 50, 79):
            win = model(x[:, :, t - WINDOW + 1:t + 1])[0, -1]
            assert torch.allclose(full[t], win, atol=1e-5)
        changed = x.clone()
        changed[:, :, 61:] = 99.0
        assert torch.allclose(model(changed)[0, :61], full[:61], atol=1e-6)
