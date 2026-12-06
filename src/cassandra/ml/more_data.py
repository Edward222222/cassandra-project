"""Experiment: does adding September 2021 to the training data help?

Three versions of the training data, all scored on every node-minute of the tuning
days (1-10 January 2022) with the same models and settings:

* October to December 2021 (the current setup), 500,000 node-minutes;
* September to December 2021, the same 500,000 node-minutes spread over four months;
* September to December 2021, a third more node-minutes (667,000), so September adds
  data rather than replacing some of October to December.

September is patchy (about half its GPU readings are missing, including 14-22
September) and cool (0.07% of minutes at 75 C). For each version the gradient-boosting
forecast is scored on error and the warning classifier on warnings, with its alarm
threshold re-chosen on the tuning days as in ``train_warning``.

The test period is not touched. Results go to ``reports/more_data.md`` and
``reports/more_data.json``.

Usage:  python -m cassandra.ml.more_data
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import accuracy
from cassandra.ml.split import LOOKBACK_MIN, Period, periods
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit

NODE_CHUNK = 49
REPORTS = config.REPO_ROOT / "reports"
SEPTEMBER = pd.Timestamp("2021-09-01", tz="UTC")
VERSIONS = (  # name, training start, node-minutes sampled
    ("October to December (current)", config.TRAIN_START, N_TRAIN),
    ("September to December, same sample size", SEPTEMBER, N_TRAIN),
    ("September to December, a third more samples", SEPTEMBER, N_TRAIN * 4 // 3),
)


def fit_version(store, builder, train: Period, n: int) -> dict:
    """Gradient-boosting forecasters and warning classifiers, each on its own seeded sample."""
    models = {}
    rng = np.random.default_rng(SEED)
    X, _, ys = dataset(store, builder, train, n, rng, warm_share=0.5)
    for h in config.HORIZONS_MIN:
        settings = model_store.info(f"gbm_h{h}")["settings"]
        models["gbm", h] = CANDIDATES["gbm"][settings]().fit(X, ys[h])
    rng = np.random.default_rng(SEED)
    X, ys = warning_model.dataset(store, builder, train, n, rng, warm_share=0.5)
    for h in config.HORIZONS_MIN:
        settings = model_store.info(f"warn_h{h}")["settings"]
        models["warn", h] = warning_model.CANDIDATES[settings]().fit(X, ys[h])
    return models


def run() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)
    val0 = p["tune"].start
    fitted = {}
    for name, start, n in VERSIONS:
        fitted[name] = fit_version(store, builder, Period(name, store.minute(start), val0), n)
        print(f"fitted: {name}", flush=True)

    start, stop = p["tune"].start + LOOKBACK_MIN, p["tune"].stop
    n_min = stop - start
    out = {(v, k): np.full((config.N_NODES, n_min), np.nan, np.float32)
           for v in fitted for k in fitted[v]}
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        X = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
        for v, models in fitted.items():
            for (kind, h), model in models.items():
                pred = model.predict_proba(X)[:, 1] if kind == "warn" else model.predict(X)
                out[v, (kind, h)][nodes] = pred.reshape(len(nodes), n_min)
        print(f"predicted nodes {lo}-{nodes[-1]}", flush=True)

    temp = store.window(config.TARGET, start, stop)  # never reaches into the test period
    known = np.isfinite(temp)
    res = {"commit": git_commit(), "seed": SEED, "versions": {}}
    for name, train_start, n in VERSIONS:
        rows = {}
        for h in config.HORIZONS_MIN:
            future = np.full_like(temp, np.nan)
            future[:, :-h] = temp[:, h:]
            mask = known & np.isfinite(future)
            acc = accuracy(out[name, ("gbm", h)][mask], (future - temp)[mask], temp[mask])
            curve = warning_model.threshold_curve(out[name, ("warn", h)], temp, h)
            rows[str(h)] = {"forecast": acc, "warning": warning_model.choose_threshold(curve)}
        res["versions"][name] = {"training_start": f"{train_start:%Y-%m-%d}", "samples": n,
                                 "horizons": rows}
    return res


def pct(x) -> str:
    return "-" if x != x else f"{x * 100:.1f}%"


def markdown(r: dict) -> str:
    lines = [
        "# More training data: adding September 2021",
        "",
        "Gradient-boosting forecast and warning classifier (settings as in "
        "`forecasters_tuning.md` and `warning_tuning.md`) trained on three versions of the "
        "training data and scored on every node-minute of the tuning days (1-10 January 2022). "
        "The warning threshold is re-chosen for each version on the tuning days by F1. "
        "September 2021 is patchy (about half its GPU readings missing, including 14-22 "
        f"September) and cool. Seed {r['seed']}, code at commit {r['commit']}. The test period "
        "is not used.",
        "",
        "| Training data | Samples | Horizon | Forecast error (C) | Error when hot (C) | "
        "Warning threshold | Events warned | Warned early | Alarms right | False alarms per day |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, v in r["versions"].items():
        for h, q in v["horizons"].items():
            f, w = q["forecast"], q["warning"]
            lines.append(
                f"| {name} | {v['samples']:,} | {h} min | {f['error_c']:.3f} | "
                f"{f['error_hot_c']:.3f} | {w['threshold']:.2f} | {pct(w['warned_share'])} | "
                f"{pct(w['warned_early_share'])} | {pct(w['precision'])} | "
                f"{w['false_alarms_per_day']:.0f} |")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    r = run()
    (REPORTS / "more_data.json").write_text(json.dumps(r, indent=2) + "\n")
    (REPORTS / "more_data.md").write_text(markdown(r))
    print((REPORTS / "more_data.md").read_text())


if __name__ == "__main__":
    main()
