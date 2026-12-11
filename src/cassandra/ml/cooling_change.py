"""Does training across the 29 November 2021 cooling change hurt?

Room cooling changed on 29 November 2021: the air conditioners' supply air rose from about
14 to 19.5 C, and node inlet air from about 19 to 22 C, around 11:00 UTC. October and most
of November come from the old setup; the tuning and test days from the new one. Three
versions of the warning classifier and the forecaster are compared, 15 minutes ahead at 75 C:

- ``all``: trained from 1 October, as now.
- ``after``: trained only on data after the change.
- ``flag``: trained from 1 October with one extra input saying which cooling setup a minute
  belongs to (1 after the change). The checked periods are all after it.

Inlet air temperature (``ambient``) is already an input in every version, so the room's
supply air temperature, which moved with it, is not added separately.

Two folds, both after the change, so each version can be checked on the same unseen days:
train up to 17 December and check 17-31 December; train up to 1 January and check 1-10
January. Each version samples the same number of node-minutes with the same seed and
settings. Counts are added up across the folds and the threshold chosen on the pooled
results. The test period is not touched.

Usage:  python -m cassandra.ml.cooling_change
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import NODE_CHUNK, H, counts, pct, pool
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import accuracy
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit
from cassandra.ml.warning_model import THRESHOLDS

CHANGE = pd.Timestamp("2021-11-29 11:00", tz="UTC")
TRAIN_START = pd.Timestamp("2021-10-01", tz="UTC")
FOLDS = (  # name, check start, check stop (training ends where checking starts)
    ("late December", pd.Timestamp("2021-12-17", tz="UTC"), pd.Timestamp("2022-01-01", tz="UTC")),
    ("1-10 January", pd.Timestamp("2022-01-01", tz="UTC"), config.TEST_START),
)
VERSIONS = ("all", "after", "flag")
LABELS = {"all": "trained from 1 October (now)", "after": "trained after the change only",
          "flag": "from 1 October + cooling-setup input"}
LEVEL_C = config.THRESHOLD_C
REPORTS = config.REPO_ROOT / "reports"


def with_flag(X: np.ndarray, minutes: np.ndarray, change_min: int) -> np.ndarray:
    """Add the cooling-setup input: 1 for minutes after the change, 0 before."""
    return np.column_stack([X, (np.asarray(minutes) >= change_min).astype(np.float32)])


def sample(store, builder, version, train_start, train_stop, change_min, kind):
    """Training rows for one version; the sampled minutes are returned for the flag."""
    start = change_min if version == "after" else train_start
    period = Period(version, start, train_stop)
    rng = np.random.default_rng(SEED)
    keep = {}
    orig = builder.build

    def build(nodes, minutes):  # record which minutes were sampled, for the flag
        keep["minutes"] = np.asarray(minutes)
        return orig(nodes, minutes)

    builder.build = build
    try:
        if kind == "gbm":
            X, _, ys = dataset(store, builder, period, N_TRAIN, rng, warm_share=0.5)
            y = ys[H]
        else:
            X, yw = warning_model.dataset(store, builder, period, N_TRAIN, rng, 0.5, LEVEL_C)
            y = yw[H]
    finally:
        builder.build = orig
    if version == "flag":
        X = with_flag(X, keep["minutes"], change_min)
    return X, y


def run() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    change_min = store.minute(CHANGE)
    gbm_settings = model_store.info(f"gbm_h{H}")["settings"]
    warn_settings = model_store.info(f"warn_h{H}")["settings"]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "change": str(CHANGE), "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0

    for name, a, b in FOLDS:
        train_start, train_stop = store.minute(TRAIN_START), store.minute(a)
        models, n_rows = {}, {}
        for v in VERSIONS:
            X, y = sample(store, builder, v, train_start, train_stop, change_min, "gbm")
            models[("gbm", v)] = CANDIDATES["gbm"][gbm_settings]().fit(X, y)
            X, y = sample(store, builder, v, train_start, train_stop, change_min, "warn")
            models[("warn", v)] = warning_model.CANDIDATES[warn_settings]().fit(X, y)
            n_rows[v] = len(X)
        print(f"{name}: fitted", flush=True)

        start, stop = store.minute(a) + LOOKBACK_MIN, store.minute(b)
        n_min = stop - start
        out = {k: np.full((config.N_NODES, n_min), np.nan, np.float32) for k in models}
        minutes = np.arange(start, stop)
        for lo in range(0, config.N_NODES, NODE_CHUNK):
            nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
            mins = np.tile(minutes, len(nodes))
            Xb = builder.build(np.repeat(nodes, n_min), mins)
            Xf = with_flag(Xb, mins, change_min)
            for (kind, v), m in models.items():
                X = Xf if v == "flag" else Xb
                pred = m.predict(X) if kind == "gbm" else m.predict_proba(X)[:, 1]
                out[(kind, v)][nodes] = pred.reshape(len(nodes), n_min)
        print(f"{name}: predicted", flush=True)

        temp = store.window(config.TARGET, start, stop)
        known = np.isfinite(temp)
        days = n_min / 1440
        total_days += days
        future = np.full_like(temp, np.nan)
        future[:, :-H] = temp[:, H:]
        mask = known & np.isfinite(future)
        change = (future - temp)[mask]
        fold = {"days": days, "warning_rows": n_rows,
                "persistence_error_c": float(np.abs(change).mean()), "versions": {}}
        for v in VERSIONS:
            curve = warning_model.threshold_curve(out[("warn", v)], temp, H, level=LEVEL_C)
            for q in curve:
                curves[v][q["threshold"]].append(counts(q))
            fold["versions"][v] = {
                "forecast": accuracy(out[("gbm", v)][mask], change, temp[mask]),
                "curve": curve}
        res["folds"][name] = fold

    res["pooled"] = {}
    for v in VERSIONS:
        pooled = [{"threshold": t, **pool(p, total_days)} for t, p in curves[v].items()]
        chosen = max(pooled, key=lambda p: (p["f1"], -p["threshold"]))
        per_fold = {n: next(q for q in f["versions"][v]["curve"]
                            if q["threshold"] == chosen["threshold"])
                    for n, f in res["folds"].items()}
        res["pooled"][v] = {"curve": pooled, "chosen": chosen, "per_fold": per_fold}
    res["total_days"] = total_days
    return res


def markdown(r: dict) -> str:
    lines = [
        "# Cooling change on 29 November 2021",
        "",
        f"Three versions compared 15 minutes ahead at {r['level_c']} C on "
        f"{r['total_days']:.0f} days after the change (17 December to 10 January), in two folds. "
        f"Same number of samples, settings and seed in each. Seed {r['seed']}, code at commit "
        f"{r['commit']}. The test period is not used.",
        "",
        "![Pooled warnings for the three versions](cooling_change.png)",
        "",
        "## Warning classifier, pooled",
        "",
        "| Version | Threshold | Events | Events warned | Warned early | Alarms right | "
        "False alarms per day |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in VERSIONS:
        s = r["pooled"][v]["chosen"]
        lines.append(f"| {LABELS[v]} | {s['threshold']:.2f} | {s['events']:,} | "
                     f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                     f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Each fold", "",
              "| Fold | Version | Forecast error (C) | Persistence (C) | Events warned | "
              "Alarms right |", "|---|---|---|---|---|---|"]
    for n, f in r["folds"].items():
        for v in VERSIONS:
            fc = f["versions"][v]["forecast"]
            q = r["pooled"][v]["per_fold"][n]
            lines.append(f"| {n} | {LABELS[v]} | {fc['error_c']:.3f} | "
                         f"{f['persistence_error_c']:.3f} | {pct(q['warned_share'])} | "
                         f"{pct(q['precision'])} |")
    lines += ["", "Each fold is scored at its version's pooled threshold.", ""]
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"all": "#2a6f97", "after": "#e07a1f", "flag": "#5a9e4b"}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for v in VERSIONS:
        q = r["pooled"][v]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colours[v], label=LABELS[v])
        c = q["chosen"]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec=colours[v], mew=2)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Threshold events warned in time (%)")
    ax.set_ylabel("Alarms that were right (%)")
    ax.set_title(f"Warnings 15 minutes ahead at {r['level_c']} C, 17 Dec to 10 Jan")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = run()
    slim = {**r, "folds": {n: {**f, "versions": {v: {"forecast": q["forecast"]}
                                                  for v, q in f["versions"].items()}}
                           for n, f in r["folds"].items()}}
    (REPORTS / "cooling_change.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / "cooling_change.md").write_text(markdown(r))
    chart(r, REPORTS / "cooling_change.png")
    print((REPORTS / "cooling_change.md").read_text())


if __name__ == "__main__":
    main()
