"""Score every model and baseline the same way on the tuning days (1-10 January 2022).

This is the single scoring tool for the project: each experiment is compared with
the table it writes. The test period is not touched; it is scored once, at the end.

* Models are refitted on ``train_tune`` with the settings chosen by
  ``train_forecasters`` (read from the model manifest) on the same seeded sample.
* Every node-minute of the tuning days is scored, not a sample, so warnings can be
  checked against the real threshold events.
* Accuracy: error in C overall and when hot. Warnings: a forecaster warns when its
  predicted temperature h minutes ahead reaches 75 C; the warning classifier warns
  when its probability of crossing reaches the threshold chosen by ``train_warning``;
  threshold baselines warn when the temperature now reaches a level.

Results go to ``reports/evaluation_tune.md`` and ``reports/evaluation_tune.json``.

Usage:  python -m cassandra.ml.evaluate
"""
from __future__ import annotations

import json
import time

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import baselines, model_store, warning_model
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import EARLY_MIN, HOT_C, accuracy, warning_scores
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit

FAMILIES = ("ridge", "gbm")
EARLY_LEVELS_C = (70, 72)  # lower alert levels used as early-warning baselines
NODE_CHUNK = 49


def fit_models(store, builder, p) -> dict:
    """{(family, h): (settings, model)} fitted on train_tune, same sample as the tuning run."""
    rng = np.random.default_rng(SEED)
    X, _, ys = dataset(store, builder, p["train_tune"], N_TRAIN, rng, warm_share=0.5)
    models = {}
    for h in config.HORIZONS_MIN:
        for family in FAMILIES:
            settings = model_store.info(f"{family}_h{h}")["settings"]
            models[family, h] = (settings, CANDIDATES[family][settings]().fit(X, ys[h]))
            print(f"fitted {family} h={h} ({settings})", flush=True)
    rng = np.random.default_rng(SEED)  # same sample as the warning tuning run
    X, ys = warning_model.dataset(store, builder, p["train_tune"], N_TRAIN, rng, warm_share=0.5)
    for h in config.HORIZONS_MIN:
        info = model_store.info(f"warn_h{h}")
        model = warning_model.CANDIDATES[info["settings"]]().fit(X, ys[h])
        models["warn", h] = (f"{info['settings']},p>={info['threshold']}", model,
                             info["threshold"])
        print(f"fitted warning classifier h={h} ({info['settings']})", flush=True)
    return models


def predict_block(store, builder, models, start: int, stop: int) -> dict:
    """{(name, h): (nodes, minutes) predicted change} for every node-minute in [start, stop)."""
    n_min = stop - start
    names = ["trend", *FAMILIES]
    out = {(n, h): np.full((config.N_NODES, n_min), np.nan, np.float32)
           for n in [*names, "warn"] for h in config.HORIZONS_MIN}
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        nn, mm = np.repeat(nodes, n_min), np.tile(minutes, len(nodes))
        X = builder.build(nn, mm)
        for h in config.HORIZONS_MIN:
            out["trend", h][nodes] = baselines.trend(X, h).reshape(len(nodes), n_min)
            for family in FAMILIES:
                pred = models[family, h][1].predict(X).astype(np.float32)
                out[family, h][nodes] = pred.reshape(len(nodes), n_min)
            prob = models["warn", h][1].predict_proba(X)[:, 1].astype(np.float32)
            out["warn", h][nodes] = prob.reshape(len(nodes), n_min)
        print(f"predicted nodes {lo}-{nodes[-1]}", flush=True)
    return out


def evaluate() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)
    t0 = time.time()
    models = fit_models(store, builder, p)

    start, stop = p["tune"].start + LOOKBACK_MIN, p["tune"].stop
    preds = predict_block(store, builder, models, start, stop)
    temp = store.window(config.TARGET, start, stop)  # never reaches into the test period
    known = np.isfinite(temp)

    results = {
        "period": "tune (1-10 January 2022)",
        "commit": git_commit(), "seed": SEED, "train_samples": N_TRAIN,
        "settings": {f"{f}_h{h}": m[0] for (f, h), m in models.items()},
        "horizons": {},
    }
    for h in config.HORIZONS_MIN:
        future = np.full_like(temp, np.nan)
        future[:, :-h] = temp[:, h:]
        mask = known & np.isfinite(future)
        now, change = temp[mask], (future - temp)[mask]

        changes = {"persistence": np.zeros_like(temp),
                   **{name: preds[name, h] for name in ("trend", *FAMILIES)}}
        acc = {name: accuracy(c[mask], change, now) for name, c in changes.items()}

        warn = {"alert at 75 C (today)": baselines.threshold_alert(temp, config.THRESHOLD_C)}
        for level in EARLY_LEVELS_C:
            warn[f"alert at {level} C"] = baselines.threshold_alert(temp, level)
        for name in ("trend", *FAMILIES):
            warn[f"{name} forecast"] = known & (np.nan_to_num(temp + changes[name], nan=-np.inf)
                                                >= config.THRESHOLD_C)
        threshold = models["warn", h][2]
        warn[f"warning classifier (p >= {threshold:.2f})"] = known & (
            np.nan_to_num(preds["warn", h]) >= threshold)
        warns = {name: warning_scores(w, temp, h) for name, w in warn.items()}
        results["horizons"][str(h)] = {"accuracy": acc, "warnings": warns}
    results["run_seconds"] = round(time.time() - t0)
    return results


def _f(x, fmt="{:.3f}"):
    return "-" if x is None or (isinstance(x, float) and np.isnan(x)) else fmt.format(x)


def markdown(res: dict) -> str:
    lines = [
        "# Evaluation on the tuning days",
        "",
        "Every node-minute of 1-10 January 2022 (980 nodes). Models fitted on "
        f"{res['train_samples']:,} node-minutes from 1 October to 31 December 2021 with the "
        f"settings chosen in `forecasters_tuning.md`. Seed {res['seed']}, code at commit "
        f"{res['commit']}. The test period is not used.",
        "",
        f"* Error = mean absolute error of the predicted temperature (C). Hot = actual "
        f"temperature h minutes ahead at least {HOT_C:.0f} C.",
        "* Events = crossings of 75 C after 10 quiet minutes (what today's alert fires on). "
        "Warned = a warning came in the h minutes before the crossing; "
        f"early = at least {EARLY_MIN} minutes before.",
        "* Alarm = start of a run of warnings; correct if the node reaches 75 C within h "
        "minutes. False alarms are counted across the whole fleet per day.",
        "",
    ]
    for h, r in res["horizons"].items():
        lines += [f"## {h} minutes ahead", "", "### Accuracy", "",
                  "| Model | Error (C) | Error when hot (C) |", "|---|---|---|"]
        for name, a in r["accuracy"].items():
            lines.append(f"| {name} | {_f(a['error_c'])} | {_f(a['error_hot_c'])} |")
        first = next(iter(r["warnings"].values()))
        lines += ["", f"### Warnings ({first['events']:,} events)", "",
                  "| Warning from | Events warned | Warned early | Median lead (min) | "
                  "Alarms | Precision | False alarms per day |",
                  "|---|---|---|---|---|---|---|"]
        for name, w in r["warnings"].items():
            lines.append(
                f"| {name} | {_f(w['warned_share'] * 100, '{:.1f}%')} | "
                f"{_f(w['warned_early_share'] * 100, '{:.1f}%')} | "
                f"{_f(w['median_lead_min'], '{:.0f}')} | {w['alarms']:,} | "
                f"{_f(w['precision'] * 100 if w['alarms'] else float('nan'), '{:.1f}%')} | "
                f"{_f(w['false_alarms_per_day'], '{:.0f}')} |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    res = evaluate()
    out = config.REPO_ROOT / "reports"
    (out / "evaluation_tune.json").write_text(json.dumps(res, indent=2) + "\n")
    (out / "evaluation_tune.md").write_text(markdown(res))
    print((out / "evaluation_tune.md").read_text())


if __name__ == "__main__":
    main()
