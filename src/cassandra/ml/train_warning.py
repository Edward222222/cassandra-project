"""Tune and train the warning classifier.

1. Fit each candidate setting on ``train_tune`` (October to December 2021) and keep
   the one with the best average precision on a uniform sample of the tuning days.
2. Score the chosen model on every node-minute of the tuning days (1-10 January
   2022) at a range of probability thresholds, and pick the alarm threshold with
   the best balance of events warned and alarms that were right (F1).
3. Draw the trade-off chart against the baselines in ``evaluation_tune.json``.
4. Refit on ``train_final`` (1 October 2021 to 10 January 2022) and save each model
   with its settings and threshold.

The test period is not touched. Results: ``reports/warning_tuning.md``,
``reports/warning_curve.json`` and ``reports/warning_tradeoff.png``.

Usage:  python -m cassandra.ml.train_warning
"""
from __future__ import annotations

import json

import numpy as np
from sklearn.metrics import average_precision_score

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import N_TRAIN, N_TUNE, git_commit
from cassandra.ml.warning_model import CANDIDATES, choose_threshold, dataset, threshold_curve

NODE_CHUNK = 49
REPORTS = config.REPO_ROOT / "reports"


def predict_proba_block(builder, models: dict, start: int, stop: int) -> dict:
    """{h: (nodes, minutes) probability of crossing} for every node-minute in [start, stop)."""
    n_min = stop - start
    out = {h: np.full((config.N_NODES, n_min), np.nan, np.float32) for h in models}
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        X = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
        for h, model in models.items():
            out[h][nodes] = model.predict_proba(X)[:, 1].reshape(len(nodes), n_min)
        print(f"predicted nodes {lo}-{nodes[-1]}", flush=True)
    return out


def chart(curves: dict, chosen: dict, path) -> None:
    """Events warned against alarm precision: the classifier's curve and the baselines."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    base = json.loads((REPORTS / "evaluation_tune.json").read_text())["horizons"]
    marks = {"alert at 70 C": "s", "alert at 72 C": "D", "gbm forecast": "^",
             "trend forecast": "v"}
    fig, axes = plt.subplots(1, len(curves), figsize=(4.2 * len(curves), 4), sharey=True)
    for ax, (h, curve) in zip(np.atleast_1d(axes), curves.items(), strict=True):
        pts = [p for p in curve if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color="#2a6f97", label="warning classifier")
        c = chosen[h]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec="#c1121f", mew=2, label="chosen threshold")
        ax.annotate(f"p >= {c['threshold']:.2f}", (c["warned_share"] * 100, c["precision"] * 100),
                    xytext=(-10, -16), textcoords="offset points", ha="right", fontsize=8,
                    color="#c1121f")
        for name, m in marks.items():
            w = base[str(h)]["warnings"][name]
            if w["alarms"]:
                ax.plot(w["warned_share"] * 100, w["precision"] * 100, m, color="#555",
                        ms=6, mfc="white", label=name)
        ax.set_title(f"{h} minutes ahead")
        ax.set_xlabel("Threshold events warned in time (%)")
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        ax.grid(alpha=0.3)
    np.atleast_1d(axes)[0].set_ylabel("Alarms that were right (%)")
    np.atleast_1d(axes)[-1].legend(loc="lower left", fontsize=7, frameon=False)
    fig.suptitle("Warnings on the tuning days (1-10 January 2022)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    rng = np.random.default_rng(SEED)
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    p = periods(store)
    commit = git_commit()

    X_tr, y_tr = dataset(store, builder, p["train_tune"], N_TRAIN, rng, warm_share=0.5)
    X_tu, y_tu = dataset(store, builder, p["tune"], N_TUNE, rng, warm_share=0.0)

    ap, chosen_settings, tuned = {}, {}, {}
    for h in config.HORIZONS_MIN:
        best = None
        for label, make in CANDIDATES.items():
            model = make().fit(X_tr, y_tr[h])
            score = average_precision_score(y_tu[h], model.predict_proba(X_tu)[:, 1])
            ap[h, label] = score
            print(f"h={h} {label}: average precision {score:.3f}", flush=True)
            if best is None or score > best[1]:
                best = (label, score, model)
        chosen_settings[h], tuned[h] = best[0], best[2]

    start, stop = p["tune"].start + LOOKBACK_MIN, p["tune"].stop
    probs = predict_proba_block(builder, tuned, start, stop)
    temp = store.window(config.TARGET, start, stop)  # never reaches into the test period
    curves = {h: threshold_curve(probs[h], temp, h) for h in config.HORIZONS_MIN}
    chosen = {h: choose_threshold(c) for h, c in curves.items()}

    X_fin, y_fin = dataset(store, builder, p["train_final"], N_TRAIN, rng, warm_share=0.5)
    for h in config.HORIZONS_MIN:
        model = CANDIDATES[chosen_settings[h]]().fit(X_fin, y_fin[h])
        model_store.save(model, f"warn_h{h}", {
            "family": "warning classifier", "settings": chosen_settings[h],
            "threshold": chosen[h]["threshold"], "horizon_min": h,
            "trained_on": "train_final", "samples": int(len(y_fin[h])), "seed": SEED,
            "commit": commit,
        })

    (REPORTS / "warning_curve.json").write_text(json.dumps(
        {"commit": commit, "seed": SEED, "curves": {str(h): c for h, c in curves.items()}},
        indent=2) + "\n")
    chart(curves, chosen, REPORTS / "warning_tradeoff.png")

    lines = [
        "# Warning classifier tuning",
        "",
        f"Trained on {N_TRAIN:,} node-minutes from 1 October to 31 December 2021 (half from "
        "warm minutes, >= 60 C), keeping only minutes below 75 C; label = reaches 75 C within "
        "h minutes. Settings chosen by average precision on a uniform sample of the tuning "
        "days; alarm threshold chosen on every node-minute of the tuning days by F1 of "
        "events warned and alarms that were right. "
        f"Seed {SEED}, code at commit {commit}. The test period is not used.",
        "",
        "## Settings",
        "",
        "| Horizon | " + " | ".join(f"Average precision, {lab}" for lab in CANDIDATES)
        + " | Chosen |",
        "|---|" + "---|" * len(CANDIDATES) + "---|",
    ]
    for h in config.HORIZONS_MIN:
        lines.append(f"| {h} min | " + " | ".join(f"{ap[h, lab]:.3f}" for lab in CANDIDATES)
                     + f" | {chosen_settings[h]} |")
    lines += ["", "## Alarm threshold", "",
              "![Trade-off between events warned and alarm precision](warning_tradeoff.png)", ""]
    for h in config.HORIZONS_MIN:
        lines += [f"### {h} minutes ahead", "",
                  "| Threshold | Events warned | Warned early | Median lead (min) | Alarms | "
                  "Precision | False alarms per day | F1 |",
                  "|---|---|---|---|---|---|---|---|"]
        for q in curves[h]:
            mark = " **(chosen)**" if q["threshold"] == chosen[h]["threshold"] else ""
            prec = f"{q['precision'] * 100:.1f}%" if q["alarms"] else "-"
            lead = f"{q['median_lead_min']:.0f}" if q["warned"] else "-"
            lines.append(
                f"| {q['threshold']:.2f}{mark} | {q['warned_share'] * 100:.1f}% | "
                f"{q['warned_early_share'] * 100:.1f}% | {lead} | {q['alarms']:,} | {prec} | "
                f"{q['false_alarms_per_day']:.0f} | {q['f1']:.3f} |")
        lines.append("")
    (REPORTS / "warning_tuning.md").write_text("\n".join(lines))
    print((REPORTS / "warning_tuning.md").read_text())


if __name__ == "__main__":
    main()
