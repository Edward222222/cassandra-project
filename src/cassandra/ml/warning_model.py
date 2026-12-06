"""Warning classifier: will this GPU cross 75 C within the next h minutes?

The forecasters are trained to be right on average, so they rarely predict a jump
to 75 C and warn about few events (``reports/evaluation_tune.md``). This model is
trained on the warning question itself: the crossing labels from ``targets`` (1 if
the node is below 75 C now and reaches it within h minutes). It outputs a
probability; the rule layer warns when it is at or above a threshold chosen on the
tuning days.

Only minutes when the node is below 75 C are used: once it is hot, today's alert
already fires and there is nothing to warn about.
"""
from __future__ import annotations

import warnings

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

from cassandra import config
from cassandra.ml import targets
from cassandra.ml.forecasters import SEED
from cassandra.ml.metrics import warning_scores
from cassandra.ml.sampling import sample

THRESHOLDS = tuple(round(t, 2) for t in (0.02, 0.04, 0.06, 0.08, *np.arange(0.10, 0.951, 0.05)))


def classifier(learning_rate: float = 0.1, max_leaf_nodes: int = 31):
    return HistGradientBoostingClassifier(
        max_iter=400, learning_rate=learning_rate, max_leaf_nodes=max_leaf_nodes,
        l2_regularization=1.0, early_stopping=True, validation_fraction=0.1,
        random_state=SEED,
    )


CANDIDATES = {
    "lr=0.1,leaves=31": lambda: classifier(0.1, 31),
    "lr=0.05,leaves=63": lambda: classifier(0.05, 63),
}


def dataset(store, builder, period, n, rng, warm_share, level: float | None = None):
    """Features and crossing labels for up to ``n`` node-minutes below ``level`` (75 C)."""
    level = config.THRESHOLD_C if level is None else level
    nodes, minutes = sample(store, period, n, rng, warm_share)
    now = store.values(config.TARGET, nodes, minutes)
    below = now < level
    nodes, minutes = nodes[below], minutes[below]
    X = builder.build(nodes, minutes)
    ys = {h: targets.will_cross(store, nodes, minutes, h, level) for h in config.HORIZONS_MIN}
    return X, ys


def f1(precision: float, recall: float) -> float:
    if not precision or not recall or np.isnan(precision) or np.isnan(recall):
        return 0.0
    return 2 * precision * recall / (precision + recall)


def threshold_curve(prob: np.ndarray, temp: np.ndarray, horizon: int,
                    thresholds=THRESHOLDS, level: float = config.THRESHOLD_C) -> list[dict]:
    """Warning scores on a (nodes, minutes) block for each probability threshold.

    ``f1`` balances the share of events warned against the share of alarms that were
    right, so neither "warn about everything" nor "never warn" scores well.
    """
    curve = []
    known = np.isfinite(prob)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for t in thresholds:
            s = warning_scores(known & (np.nan_to_num(prob) >= t), temp, horizon, level=level)
            curve.append({"threshold": t, **s, "f1": f1(s["precision"], s["warned_share"])})
    return curve


def choose_threshold(curve: list[dict]) -> dict:
    """The point on the curve with the best F1 (the lower threshold wins a tie)."""
    return max(curve, key=lambda p: (p["f1"], -p["threshold"]))
