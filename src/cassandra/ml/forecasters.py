"""Candidate temperature forecasters.

Each model predicts the *change* in GPU temperature h minutes ahead from the 29
features. Persistence (a change of zero) is the bar every model has to beat.

* Ridge regression: tests whether simple, linear relationships are enough.
  Missing sensors are filled with the training median and inputs are scaled.
* Histogram gradient boosting: learns non-linear interactions (e.g. a power step
  on an already-warm node) and handles missing sensors natively.

A small set of settings per model is compared on the tuning days; the best is
then refitted on all training data.
"""
from __future__ import annotations

from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED = 42


def ridge(alpha: float = 1.0):
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=alpha))


def gbm(learning_rate: float = 0.1, max_leaf_nodes: int = 31):
    return HistGradientBoostingRegressor(
        max_iter=400, learning_rate=learning_rate, max_leaf_nodes=max_leaf_nodes,
        l2_regularization=1.0, early_stopping=True, validation_fraction=0.1,
        random_state=SEED,
    )


CANDIDATES = {
    "ridge": {
        "alpha=1": lambda: ridge(1.0),
        "alpha=10": lambda: ridge(10.0),
    },
    "gbm": {
        "lr=0.1,leaves=31": lambda: gbm(0.1, 31),
        "lr=0.05,leaves=63": lambda: gbm(0.05, 63),
    },
}
