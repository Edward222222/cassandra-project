"""Threshold study: is 75 C the right level to warn about?

75 C was set in Assessment 001 as roughly the 99th percentile of GPU readings.
NVIDIA's V100 limits are higher (thermal qualification 80 C, maximum operating
83 C, slowdown 87 C, shutdown 90 C), so this study asks how well warnings work if
the event is crossing a stricter level instead.

For each level it counts threshold events per month, retrains the warning
classifier on that level's crossing labels (same settings and sample size as
``train_warning``), chooses its alarm threshold on the tuning days by F1, and
scores it with the same metrics. A simple alert 5 C below the level is the
baseline, as the 70 C alert is for 75 C.

The test period is not touched. Results go to ``reports/threshold_study.md``,
``reports/threshold_study.json`` and ``reports/threshold_study.png``.

Usage:  python -m cassandra.ml.threshold_study
"""
from __future__ import annotations

import json

import numpy as np

from cassandra import config
from cassandra.data.grid import grid_path
from cassandra.data.store import GridStore
from cassandra.data.summary import alert_starts
from cassandra.ml import baselines, model_store, warning_model
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import SEED
from cassandra.ml.metrics import warning_scores
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import N_TRAIN, git_commit

LEVELS_C = (75, 78, 80)
BASELINE_GAP_C = 5
NODE_CHUNK = 49
REPORTS = config.REPO_ROOT / "reports"


def monthly_events(levels) -> dict:
    """{level: [events per month]} on the one-minute grids, as in ``data_summary.md``."""
    out = {lv: [] for lv in levels}
    for month in config.MONTHS:
        temp = np.nan_to_num(np.load(grid_path(config.TARGET, month)), nan=0.0)
        for lv in levels:
            out[lv].append(int(alert_starts(temp >= lv).sum()))
    return out


def study() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)
    settings = model_store.info(f"warn_h{max(config.HORIZONS_MIN)}")["settings"]

    models, positives = {}, {}
    for lv in LEVELS_C:
        rng = np.random.default_rng(SEED)  # the same draw for every level
        X, ys = warning_model.dataset(store, builder, p["train_tune"], N_TRAIN, rng, 0.5, lv)
        for h in config.HORIZONS_MIN:
            models[lv, h] = warning_model.CANDIDATES[settings]().fit(X, ys[h])
            positives[lv, h] = int(ys[h].sum())
            print(f"fitted level {lv} C, h={h}: {positives[lv, h]:,} positives", flush=True)

    start, stop = p["tune"].start + LOOKBACK_MIN, p["tune"].stop
    n_min = stop - start
    probs = {k: np.full((config.N_NODES, n_min), np.nan, np.float32) for k in models}
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        X = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
        for k, model in models.items():
            probs[k][nodes] = model.predict_proba(X)[:, 1].reshape(len(nodes), n_min)
        print(f"predicted nodes {lo}-{nodes[-1]}", flush=True)

    temp = store.window(config.TARGET, start, stop)  # never reaches into the test period
    known = np.isfinite(temp)
    results = {"commit": git_commit(), "seed": SEED, "settings": settings,
               "monthly_events": {str(k): v for k, v in monthly_events(LEVELS_C).items()},
               "levels": {}}
    for lv in LEVELS_C:
        per_h = {}
        for h in config.HORIZONS_MIN:
            curve = warning_model.threshold_curve(probs[lv, h], temp, h, level=lv)
            chosen = warning_model.choose_threshold(curve)
            base = warning_scores(baselines.threshold_alert(temp, lv - BASELINE_GAP_C) & known,
                                  temp, h, level=lv)
            per_h[str(h)] = {"training_positives": positives[lv, h], "chosen": chosen,
                             "curve": curve, "baseline": base}
        results["levels"][str(lv)] = per_h
    return results


def pct(x) -> str:
    return "-" if x != x else f"{x * 100:.1f}%"


def markdown(r: dict) -> str:
    months = [f"20{m}" for m in config.MONTHS]
    lines = [
        "# Threshold study",
        "",
        "Is 75 C the right level to warn about? NVIDIA's V100 limits: thermal qualification "
        "80 C, maximum operating 83 C, slowdown 87 C, shutdown 90 C. For each level the warning "
        f"classifier is retrained on that level's crossing labels ({r['settings']}, the same "
        "sample of 1 October to 31 December 2021), its alarm threshold is chosen on the tuning "
        "days (1-10 January 2022) by F1, and it is scored with the same metrics as "
        f"`evaluation_tune.md`. Baseline: a simple alert {BASELINE_GAP_C} C below the level. "
        f"Seed {r['seed']}, code at commit {r['commit']}. The test period is not used.",
        "",
        "![Warnings at each threshold, 15 minutes ahead](threshold_study.png)",
        "",
        "## Threshold events per month",
        "",
        "| Level | " + " | ".join(months) + " |",
        "|---|" + "---|" * len(months),
    ]
    for lv, ev in r["monthly_events"].items():
        lines.append(f"| {lv} C | " + " | ".join(f"{e:,}" for e in ev) + " |")
    lines += ["", "## Warnings, 15 minutes ahead", "",
              "| Level | Events (tuning days) | Training positives | Warned by | Events warned | "
              "Warned early | Alarms right | False alarms per day |",
              "|---|---|---|---|---|---|---|---|"]
    h = str(max(config.HORIZONS_MIN))
    for lv, per_h in r["levels"].items():
        c, b = per_h[h]["chosen"], per_h[h]["baseline"]
        for name, s in ((f"classifier (p >= {c['threshold']:.2f})", c),
                        (f"alert at {int(lv) - BASELINE_GAP_C} C", b)):
            lines.append(
                f"| {lv} C | {s['events']:,} | {per_h[h]['training_positives']:,} | {name} | "
                f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Classifier at every horizon", "",
              "| Level | Horizon | Threshold | Events warned | Warned early | Alarms right | "
              "False alarms per day | F1 |", "|---|---|---|---|---|---|---|---|"]
    for lv, per_h in r["levels"].items():
        for hh, q in per_h.items():
            c = q["chosen"]
            lines.append(f"| {lv} C | {hh} min | {c['threshold']:.2f} | {pct(c['warned_share'])} | "
                         f"{pct(c['warned_early_share'])} | {pct(c['precision'])} | "
                         f"{c['false_alarms_per_day']:.0f} | {c['f1']:.3f} |")
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    h = str(max(config.HORIZONS_MIN))
    colours = {"75": "#2a6f97", "78": "#e07a1f", "80": "#c1121f"}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for lv, per_h in r["levels"].items():
        q = per_h[h]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colours[lv],
                label=f"{lv} C classifier ({q['chosen']['events']:,} events)")
        c, b = q["chosen"], q["baseline"]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec=colours[lv], mew=2)
        if b["alarms"]:
            ax.plot(b["warned_share"] * 100, b["precision"] * 100, "s", ms=6, mfc="white",
                    mec=colours[lv], label=f"alert at {int(lv) - BASELINE_GAP_C} C")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Threshold events warned in time (%)")
    ax.set_ylabel("Alarms that were right (%)")
    ax.set_title("Warnings 15 minutes ahead at each threshold (tuning days)")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = study()
    slim = {**r, "levels": {lv: {h: {k: v for k, v in q.items() if k != "curve"}
                                 for h, q in per_h.items()} for lv, per_h in r["levels"].items()}}
    (REPORTS / "threshold_study.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / "threshold_study.md").write_text(markdown(r))
    chart(r, REPORTS / "threshold_study.png")
    print((REPORTS / "threshold_study.md").read_text())


if __name__ == "__main__":
    main()
