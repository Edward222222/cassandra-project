"""Do extra inputs help? The node's other GPUs, GPU 0 memory temperature, GPU power and clock.

Same four time-ordered folds as the cross-validation (#112), 15 minutes ahead at 75 C.
In each fold two versions are trained on the same sampled node-minutes, with the same
settings and seed: the current inputs, and the current inputs plus the extra ones
(``features.EXTRA_FEATURES``). The extra columns are added after the current ones, so the
current version is the same feature matrix with those columns left out. Both are scored
on the same unseen month: forecast error, and the warning classifier's events warned and
alarms right, added up across folds with the threshold chosen on the pooled results.

The test period (11 January to 31 March 2022) is not touched. Results go to
``reports/extra_inputs.md``, ``.json`` and ``.png``.

Usage:  python -m cassandra.ml.extra_inputs
"""
from __future__ import annotations

import json

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import FOLDS, NODE_CHUNK, H, counts, pct, pool
from cassandra.ml.features import (
    EXTRA_FEATURES,
    EXTRA_METRICS,
    FEATURE_NAMES,
    FeatureBuilder,
    load_job_age,
)
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import accuracy
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit
from cassandra.ml.warning_model import THRESHOLDS

LEVEL_C = config.THRESHOLD_C
REPORTS = config.REPO_ROOT / "reports"
N_BASE = len(FEATURE_NAMES)
VERSIONS = ("current", "extra")


def cols(X: np.ndarray, version: str) -> np.ndarray:
    return X[:, :N_BASE] if version == "current" else X


def run() -> dict:
    store = GridStore(metrics=config.METRICS + EXTRA_METRICS)
    builder = FeatureBuilder(store, load_job_age(store), extra=True)
    gbm_settings = model_store.info(f"gbm_h{H}")["settings"]
    warn_settings = model_store.info(f"warn_h{H}")["settings"]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "extra_features": EXTRA_FEATURES, "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0

    for name, a, b, c in FOLDS:
        train = Period(name, store.minute(a), store.minute(b))
        models = {}
        rng = np.random.default_rng(SEED)
        X, _, ys = dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
        rng = np.random.default_rng(SEED)
        Xw, yw = warning_model.dataset(store, builder, train, N_TRAIN, rng, 0.5, LEVEL_C)
        for v in VERSIONS:
            models[("gbm", v)] = CANDIDATES["gbm"][gbm_settings]().fit(cols(X, v), ys[H])
            models[("warn", v)] = warning_model.CANDIDATES[warn_settings]().fit(
                cols(Xw, v), yw[H])
        print(f"{name}: fitted", flush=True)

        start, stop = store.minute(b) + LOOKBACK_MIN, store.minute(c)
        n_min = stop - start
        out = {k: np.full((config.N_NODES, n_min), np.nan, np.float32) for k in models}
        minutes = np.arange(start, stop)
        for lo in range(0, config.N_NODES, NODE_CHUNK):
            nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
            Xb = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
            for (kind, v), m in models.items():
                pred = (m.predict(cols(Xb, v)) if kind == "gbm"
                        else m.predict_proba(cols(Xb, v))[:, 1])
                out[(kind, v)][nodes] = pred.reshape(len(nodes), n_min)
        print(f"{name}: predicted", flush=True)

        temp = store.window(config.TARGET, start, stop)
        known = np.isfinite(temp)
        days = n_min / 1440
        total_days += days
        future = np.full_like(temp, np.nan)
        future[:, :-H] = temp[:, H:]
        mask = known & np.isfinite(future)
        cover = np.isfinite(store.window("Gpu0_power_usage", start, stop))[mask].mean()
        fold = {"days": days, "gpu_power_coverage": float(cover), "versions": {}}
        for v in VERSIONS:
            curve = warning_model.threshold_curve(out[("warn", v)], temp, H, level=LEVEL_C)
            for q in curve:
                curves[v][q["threshold"]].append(counts(q))
            fold["versions"][v] = {
                "forecast": accuracy(out[("gbm", v)][mask], (future - temp)[mask], temp[mask]),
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
    cur, ext = r["pooled"]["current"]["chosen"], r["pooled"]["extra"]["chosen"]
    lines = [
        "# Extra inputs: other GPUs, GPU memory temperature, GPU power and clock",
        "",
        "Same four folds as `cross_validation.md`, 15 minutes ahead at "
        f"{r['level_c']} C ({r['total_days']:.0f} days checked). Two versions trained on the "
        "same samples with the same settings: the current inputs, and the current inputs "
        f"plus {len(r['extra_features'])} extra. Seed {r['seed']}, code at commit "
        f"{r['commit']}. The test period is not used.",
        "",
        "![Pooled warnings with and without the extra inputs](extra_inputs.png)",
        "",
        "## Warning classifier, pooled",
        "",
        "| Inputs | Threshold | Events | Events warned | Warned early | Alarms right | "
        "False alarms per day |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, s in (("current", cur), ("current + extra", ext)):
        lines.append(f"| {label} | {s['threshold']:.2f} | {s['events']:,} | "
                     f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                     f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Each fold", "",
              "| Fold | GPU power known | Forecast error, current (C) | "
              "Forecast error, + extra (C) | Events warned, current | Events warned, + extra | "
              "Alarms right, current | Alarms right, + extra |",
              "|---|---|---|---|---|---|---|---|"]
    pc, pe = r["pooled"]["current"]["per_fold"], r["pooled"]["extra"]["per_fold"]
    for n, f in r["folds"].items():
        fc, fe = f["versions"]["current"]["forecast"], f["versions"]["extra"]["forecast"]
        lines.append(f"| {n} | {pct(f['gpu_power_coverage'])} | {fc['error_c']:.3f} | "
                     f"{fe['error_c']:.3f} | {pct(pc[n]['warned_share'])} | "
                     f"{pct(pe[n]['warned_share'])} | {pct(pc[n]['precision'])} | "
                     f"{pct(pe[n]['precision'])} |")
    lines += ["", "Each fold is scored at its version's pooled threshold.", "",
              "## Extra inputs", "", "| Input | Meaning |", "|---|---|"]
    lines += [f"| `{k}` | {d} |" for k, d in r["extra_features"].items()]
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = {"current": ("#2a6f97", "current inputs"),
             "extra": ("#e07a1f", "current + extra inputs")}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for v, (colour, label) in style.items():
        q = r["pooled"][v]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colour, label=label)
        c = q["chosen"]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec=colour, mew=2)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Threshold events warned in time (%)")
    ax.set_ylabel("Alarms that were right (%)")
    ax.set_title(f"Warnings 15 minutes ahead at {r['level_c']} C, pooled over four folds")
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
    (REPORTS / "extra_inputs.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / "extra_inputs.md").write_text(markdown(r))
    chart(r, REPORTS / "extra_inputs.png")
    print((REPORTS / "extra_inputs.md").read_text())


if __name__ == "__main__":
    main()
