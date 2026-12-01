"""Tune and train the temperature forecasters.

1. Fit every candidate setting on ``train_tune`` (October to December 2021).
2. Score each on ``tune`` (1-10 January 2022, uniform sample) against persistence.
3. Keep the best setting per model family, refit it on ``train_final``
   (1 October 2021 to 10 January 2022) and save it with its hash and settings.

The test period is not touched here. Results go to ``reports/forecasters_tuning.md``.

Usage:  python -m cassandra.ml.train_forecasters
"""
from __future__ import annotations

import time

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store, targets
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.sampling import sample
from cassandra.ml.split import periods

N_TRAIN = 500_000
N_TUNE = 300_000
HOT_C = 70.0  # "hot regime": future temperature at or above 70 C


def git_commit() -> str:
    """Short hash of the checked-out commit, read from .git without running git."""
    git = config.REPO_ROOT / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            ref_file = git / ref
            if ref_file.exists():
                return ref_file.read_text().strip()[:7]
            for line in (git / "packed-refs").read_text().splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0][:7]
            return "unknown"
        return head[:7]
    except OSError:
        return "unknown"


def mae(pred, y, mask=None):
    err = np.abs(pred - y)
    return float(err[mask].mean() if mask is not None else err.mean())


def dataset(store, builder, period, n, rng, warm_share):
    nodes, minutes = sample(store, period, n, rng, warm_share)
    X = builder.build(nodes, minutes)
    now = X[:, 0]
    ys = {h: targets.temp_change(store, nodes, minutes, h) for h in config.HORIZONS_MIN}
    return X, now, ys


def main() -> None:
    rng = np.random.default_rng(SEED)
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)

    X_tr, _, y_tr = dataset(store, builder, p["train_tune"], N_TRAIN, rng, warm_share=0.5)
    X_tu, now_tu, y_tu = dataset(store, builder, p["tune"], N_TUNE, rng, warm_share=0.0)
    X_fin, _, y_fin = dataset(store, builder, p["train_final"], N_TRAIN, rng, warm_share=0.5)

    commit = git_commit()
    lines = [
        "# Forecaster tuning",
        "",
        f"Fitted on {N_TRAIN:,} node-minutes from train_tune (half drawn from warm minutes, "
        f">= 60 C) and scored on {N_TUNE:,} uniformly sampled node-minutes from the tuning days "
        "(1-10 January 2022). Error = mean absolute error of the predicted GPU temperature, in C. "
        f"Hot = the actual temperature h minutes ahead is at least {HOT_C:.0f} C. "
        f"Seed {SEED}, code at commit {commit}. The test period is not used.",
        "",
    ]
    for h in config.HORIZONS_MIN:
        hot = (now_tu + y_tu[h]) >= HOT_C
        rows = [("persistence", "no change", mae(0, y_tu[h]), mae(0, y_tu[h], hot), 0.0)]
        best = {}
        for family, settings in CANDIDATES.items():
            for label, make in settings.items():
                t0 = time.time()
                model = make().fit(X_tr, y_tr[h])
                pred = model.predict(X_tu)
                score = (mae(pred, y_tu[h]), mae(pred, y_tu[h], hot))
                rows.append((family, label, *score, time.time() - t0))
                if family not in best or score[0] < best[family][1]:
                    best[family] = (label, score[0])
                print(f"h={h} {family} {label}: {score[0]:.3f} / hot {score[1]:.3f}", flush=True)

        for family, (label, _) in best.items():
            model = CANDIDATES[family][label]().fit(X_fin, y_fin[h])
            model_store.save(model, f"{family}_h{h}", {
                "family": family, "settings": label, "horizon_min": h,
                "trained_on": "train_final", "samples": N_TRAIN, "seed": SEED, "commit": commit,
            })

        chosen = {(f, lab) for f, (lab, _) in best.items()}
        lines += [f"## {h} minutes ahead", "",
                  f"Hot share of tuning samples: {hot.mean() * 100:.2f}%.", "",
                  "| Model | Settings | Error (C) | Error when hot (C) | Fit time (s) | Chosen |",
                  "|---|---|---|---|---|---|"]
        for family, label, err, err_hot, secs in rows:
            mark = "yes" if (family, label) in chosen else ""
            lines.append(f"| {family} | {label} | {err:.3f} | {err_hot:.3f} | {secs:.0f} "
                         f"| {mark} |")
        lines.append("")

    out = config.REPO_ROOT / "reports" / "forecasters_tuning.md"
    out.write_text("\n".join(lines))
    print(out.read_text())


if __name__ == "__main__":
    main()
