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

The same comparison runs for the rack and neighbour inputs (#99,
``features.RACK_FEATURES``) with ``--inputs rack``, writing ``reports/rack_features.*``,
and for the job inputs (#122, ``features.JOB_FEATURES``) with ``--inputs job``, writing
``reports/job_inputs.*``.

Usage:  python -m cassandra.ml.extra_inputs [--inputs extra|rack|job]
"""
from __future__ import annotations

import argparse
import json

import numpy as np

from cassandra import config
from cassandra.data.job_features import JobInfo
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import FOLDS, NODE_CHUNK, H, counts, pct, pool
from cassandra.ml.features import (
    EXTRA_FEATURES,
    EXTRA_METRICS,
    FEATURE_NAMES,
    JOB_FEATURES,
    RACK_FEATURES,
    FeatureBuilder,
    load_job_age,
    never_seen,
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


SPECS = {
    "extra": {"metrics": EXTRA_METRICS, "builder": {"extra": True}, "features": EXTRA_FEATURES,
              "stem": "extra_inputs",
              "title": "Extra inputs: other GPUs, GPU memory temperature, GPU power and clock",
              "noun": "extra", "heading": "Extra inputs"},
    "rack": {"metrics": [], "builder": {"rack": True}, "features": RACK_FEATURES,
             "stem": "rack_features", "title": "Rack and neighbour inputs",
             "noun": "rack", "heading": "Rack inputs"},
    "job": {"metrics": [], "builder": lambda: {"job_info": JobInfo()},
            "features": JOB_FEATURES, "stem": "job_inputs",
            "title": "Job inputs: what each job asked for, and its sibling jobs",
            "noun": "job", "heading": "Job inputs"},
}


def run(inputs: str = "extra") -> dict:
    spec = SPECS[inputs]
    store = GridStore(metrics=config.METRICS + spec["metrics"])
    kwargs = spec["builder"]() if callable(spec["builder"]) else spec["builder"]
    builder = FeatureBuilder(store, load_job_age(store), **kwargs)
    gbm_settings = model_store.info(f"gbm_h{H}")["settings"]
    warn_settings = model_store.info(f"warn_h{H}")["settings"]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "inputs": inputs, "extra_features": spec["features"], "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0

    for name, a, b, c in FOLDS:
        train = Period(name, store.minute(a), store.minute(b))
        models = {}
        rng = np.random.default_rng(SEED)
        X, _, ys = dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
        rng = np.random.default_rng(SEED)
        Xw, yw = warning_model.dataset(store, builder, train, N_TRAIN, rng, 0.5, LEVEL_C)
        blank = never_seen(X, Xw)
        X[:, blank] = 0
        Xw[:, blank] = 0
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
            Xb[:, blank] = 0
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
        fold = {"days": days, "inputs_never_seen": [builder.names[i] for i in blank],
                "versions": {}}
        if "Gpu0_power_usage" in store.metrics:
            cover = np.isfinite(store.window("Gpu0_power_usage", start, stop))[mask].mean()
            fold["gpu_power_coverage"] = float(cover)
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
    spec = SPECS[r.get("inputs", "extra")]
    noun = spec["noun"]
    power = all("gpu_power_coverage" in f for f in r["folds"].values())
    cur, ext = r["pooled"]["current"]["chosen"], r["pooled"]["extra"]["chosen"]
    lines = [
        f"# {spec['title']}",
        "",
        "Same four folds as `cross_validation.md`, 15 minutes ahead at "
        f"{r['level_c']} C ({r['total_days']:.0f} days checked). Two versions trained on the "
        "same samples with the same settings: the current inputs, and the current inputs "
        f"plus {len(r['extra_features'])} {noun}. Seed {r['seed']}, code at commit "
        f"{r['commit']}. The test period is not used.",
        "",
        f"![Pooled warnings with and without the {noun} inputs]({spec['stem']}.png)",
        "",
        "## Warning classifier, pooled",
        "",
        "| Inputs | Threshold | Events | Events warned | Warned early | Alarms right | "
        "False alarms per day |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, s in (("current", cur), (f"current + {noun}", ext)):
        lines.append(f"| {label} | {s['threshold']:.2f} | {s['events']:,} | "
                     f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                     f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    cov_head = " GPU power known |" if power else ""
    lines += ["", "## Each fold", "",
              f"| Fold |{cov_head} Forecast error, current (C) | "
              f"Forecast error, + {noun} (C) | Events warned, current | Events warned, + {noun} | "
              f"Alarms right, current | Alarms right, + {noun} |",
              "|---|" + ("---|" if power else "") + "---|---|---|---|---|---|"]
    pc, pe = r["pooled"]["current"]["per_fold"], r["pooled"]["extra"]["per_fold"]
    for n, f in r["folds"].items():
        fc, fe = f["versions"]["current"]["forecast"], f["versions"]["extra"]["forecast"]
        known = f" {pct(f['gpu_power_coverage'])} |" if power else ""
        lines.append(f"| {n} |{known} {fc['error_c']:.3f} | "
                     f"{fe['error_c']:.3f} | {pct(pc[n]['warned_share'])} | "
                     f"{pct(pe[n]['warned_share'])} | {pct(pc[n]['precision'])} | "
                     f"{pct(pe[n]['precision'])} |")
    lines += ["", "Each fold is scored at its version's pooled threshold.", "",
              f"## {spec['heading']}", "", "| Input | Meaning |", "|---|---|"]
    lines += [f"| `{k}` | {d} |" for k, d in r["extra_features"].items()]
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = {"current": ("#2a6f97", "current inputs"),
             "extra": ("#e07a1f", f"current + {SPECS[r.get('inputs', 'extra')]['noun']} inputs")}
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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", choices=list(SPECS), default="extra")
    inputs = parser.parse_args(argv).inputs
    stem = SPECS[inputs]["stem"]
    r = run(inputs)
    slim = {**r, "folds": {n: {**f, "versions": {v: {"forecast": q["forecast"]}
                                                  for v, q in f["versions"].items()}}
                           for n, f in r["folds"].items()}}
    (REPORTS / f"{stem}.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / f"{stem}.md").write_text(markdown(r))
    chart(r, REPORTS / f"{stem}.png")
    print((REPORTS / f"{stem}.md").read_text())


if __name__ == "__main__":
    main()
