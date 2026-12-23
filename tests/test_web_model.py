"""Model and system health (#134)."""
import numpy as np

from cassandra import config
from tests.test_web_service import make


def test_model_view_has_card_live_rates_calibration_and_system():
    svc, _ = make(130)
    out = svc.model()
    assert out["card"]["horizons_min"] == [5, 10, 15] and out["card"]["inputs"]
    assert out["card"]["retrained_while_running"] is False
    assert set(out["live"]) == {"today", "7d"}
    assert out["system"]["decisions_stored"] >= 0 and out["system"]["rules_lag_min"] == 0
    assert set(out["system"]["sensors"]) == {"GPU temperature", "node power", "fan speed",
                                             "inlet air"}


def test_calibration_counts_only_minutes_whose_outcome_is_known():
    svc, _ = make(130)
    grid = svc.src.store.grids[config.TARGET]
    grid[:, :] = 40.0
    grid[7, 110:] = 80.0                         # node 7 reaches 75 C at minute 110
    svc.src.warn[15][:, :] = 0.0
    svc.src.warn[15][7, 95:115] = 0.9
    cal = svc._calibration(130)
    top = cal["bands"][-1]
    assert top["n"] == 20 and top["observed"] == 1.0      # 95-114: all reached 75 within 15
    low = cal["bands"][0]
    assert low["observed"] < 0.01
    assert cal["to"] == svc.when(115)                     # 130 - 15: later outcomes unknown


def test_drift_compares_against_the_training_months_only():
    svc, _ = make(130)
    svc._reference = {"gpu0_core_temp": {"edges": list(np.linspace(30, 80, 11)),
                                         "quartiles": [40.0, 50.0, 60.0]}}
    rows = {r["metric"]: r for r in svc._drift(130)}
    assert rows["gpu0_core_temp"]["psi"] is not None
    assert rows["total_power"]["psi"] is None                 # no reference: not judged
