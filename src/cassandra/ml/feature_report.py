"""Check what the models will see before any training: ``reports/features.md``.

For each period: how many samples there are and how often a node crosses 75 C
within each horizon. For each feature: its meaning, how often it is missing, and
its typical value in training versus test, so any shift between the two is
visible up front.

Usage:  python -m cassandra.ml.feature_report
"""
from __future__ import annotations

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import targets
from cassandra.ml.features import FEATURE_NAMES, FEATURES, FeatureBuilder, load_job_age
from cassandra.ml.split import periods

SAMPLE = 200_000
SEED = 42


def sample(period, n, rng):
    r = period.sample_range()
    return rng.integers(0, config.N_NODES, n), rng.integers(r.start, r.stop, n)


def main() -> None:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)
    rng = np.random.default_rng(SEED)

    lines = ["# Features and labels", "",
             "Generated from a random sample of node-minutes in each period. A crossing means",
             f"the node is below {config.THRESHOLD_C} C now and reaches it within the horizon.", "",
             "| Period | Dates | Node-minutes | Crossing within 5 min | 10 min | 15 min |",
             "|---|---|---|---|---|---|"]
    stats = {}
    for name in ["train_final", "tune", "test"]:
        per = p[name]
        nodes, minutes = sample(per, SAMPLE, rng)
        rates = [targets.will_cross(store, nodes, minutes, h).mean() * 100
                 for h in config.HORIZONS_MIN]
        first, last = store.timestamp(per.start), store.timestamp(per.stop - 1)
        lines.append(f"| {name} | {first:%d %b %Y} to {last:%d %b %Y} | "
                     f"{(per.stop - per.start) * config.N_NODES:,} | "
                     + " | ".join(f"{r:.2f}%" for r in rates) + " |")
        if name in ("train_final", "test"):
            stats[name] = builder.build(nodes, minutes)

    tr, te = stats["train_final"], stats["test"]
    lines += ["", f"## The {len(FEATURE_NAMES)} features", "",
              "All use readings at or before the sample minute only.", "",
              "| Feature | Meaning | Missing (train) | Median (train) | Median (test) |",
              "|---|---|---|---|---|"]
    for i, name in enumerate(FEATURE_NAMES):
        miss = np.isnan(tr[:, i]).mean() * 100
        med_tr = np.nanmedian(tr[:, i]) if miss < 100 else float("nan")
        med_te = np.nanmedian(te[:, i])
        lines.append(f"| `{name}` | {FEATURES[name]} | {miss:.1f}% | {med_tr:.2f} | {med_te:.2f} |")

    out = config.REPO_ROOT / "reports" / "features.md"
    out.write_text("\n".join(lines) + "\n")
    print(out.read_text())


if __name__ == "__main__":
    main()
