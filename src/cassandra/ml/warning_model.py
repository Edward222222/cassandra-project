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

from sklearn.ensemble import HistGradientBoostingClassifier

from cassandra import config
from cassandra.ml import targets
from cassandra.ml.forecasters import SEED
from cassandra.ml.sampling import sample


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


def dataset(store, builder, period, n, rng, warm_share):
    """Features and crossing labels for up to ``n`` node-minutes below 75 C."""
    nodes, minutes = sample(store, period, n, rng, warm_share)
    now = store.values(config.TARGET, nodes, minutes)
    below = now < config.THRESHOLD_C
    nodes, minutes = nodes[below], minutes[below]
    X = builder.build(nodes, minutes)
    ys = {h: targets.will_cross(store, nodes, minutes, h) for h in config.HORIZONS_MIN}
    return X, ys

