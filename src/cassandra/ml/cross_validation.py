"""Time-series cross-validation: firmer comparisons than one ten-day tuning window.

The tuning days (1-10 January 2022) hold too few events at stricter thresholds
(43 at 78 C, 16 at 80 C) to compare choices reliably. Here each fold trains fresh
models on earlier months and checks them on a later month they have not seen:

    fold 1: train September 2021            -> check October 2021
    fold 2: train October 2021              -> check November 2021
    fold 3: train October-November 2021     -> check December 2021
    fold 4: train October-December 2021     -> check 1-10 January 2022

Training starts in October where possible (the decision in #111); fold 1 has only
September before it. In each fold the 15-minute warning classifier is trained for
75, 78 and 80 C and the gradient-boosting forecast for 75 C, with the settings already
chosen. Warning counts are added up across folds (pooled) for every probability
threshold, and the threshold and level are judged on the pooled results. Folds 1-2
check before the 29 November 2021 cooling change, folds 3-4 after it. Fold models are
only used for scoring; the final model is trained once, later (#103).

The test period (11 January to 31 March 2022) is not touched. Results go to
``reports/cross_validation.md``, ``.json`` and ``.png``.

Usage:  python -m cassandra.ml.cross_validation
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import baselines, model_store, warning_model
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import accuracy, warning_scores
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit
from cassandra.ml.warning_model import THRESHOLDS, f1

H = 15
LEVELS_C = (75, 78, 80)
BASELINE_GAP_C = 5
NODE_CHUNK = 49
REPORTS = config.REPO_ROOT / "reports"
COOLING_CHANGE = pd.Timestamp("2021-11-29", tz="UTC")
COUNTS = ("events", "warned", "alarms", "correct_alarms")


def ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


FOLDS = (  # name, train start, check start, check stop
    ("fold 1", ts("2021-09-01"), ts("2021-10-01"), ts("2021-11-01")),
    ("fold 2", ts("2021-10-01"), ts("2021-11-01"), ts("2021-12-01")),
    ("fold 3", ts("2021-10-01"), ts("2021-12-01"), ts("2022-01-01")),
    ("fold 4", ts("2021-10-01"), ts("2022-01-01"), config.TEST_START),
)


def counts(s: dict) -> dict:
    """The additive parts of a ``warning_scores`` result, for pooling across folds."""
    early = round(s["warned_early_share"] * s["events"]) if s["events"] else 0
    return {**{k: s[k] for k in COUNTS}, "warned_early": early,
            "false_alarms": s["alarms"] - s["correct_alarms"]}


def pool(parts: list[dict], days: float) -> dict:
    """Shares from summed counts: events warned, warned early, alarms right, false alarms/day."""
    tot = {k: sum(p[k] for p in parts) for k in parts[0]}
    ev, al = tot["events"], tot["alarms"]
    warned = tot["warned"] / ev if ev else float("nan")
    precision = tot["correct_alarms"] / al if al else float("nan")
    return {**tot, "warned_share": warned, "warned_early_share":
            tot["warned_early"] / ev if ev else float("nan"),
            "precision": precision, "false_alarms_per_day": tot["false_alarms"] / days,
            "f1": f1(precision, warned)}


def run() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    gbm_settings = model_store.info(f"gbm_h{H}")["settings"]
    warn_settings = model_store.info(f"warn_h{H}")["settings"]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "folds": {}}
    curves = {lv: {t: [] for t in THRESHOLDS} for lv in LEVELS_C}
    base_parts = {lv: [] for lv in LEVELS_C}
    total_days = 0.0

    for name, a, b, c in FOLDS:
        train = Period(name, store.minute(a), store.minute(b))
        models = {}
        rng = np.random.default_rng(SEED)
        X, _, ys = dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
        models["gbm"] = CANDIDATES["gbm"][gbm_settings]().fit(X, ys[H])
        for lv in LEVELS_C:
            rng = np.random.default_rng(SEED)
            X, ys = warning_model.dataset(store, builder, train, N_TRAIN, rng, 0.5, lv)
            models[lv] = warning_model.CANDIDATES[warn_settings]().fit(X, ys[H])
        print(f"{name}: fitted", flush=True)

        start, stop = store.minute(b) + LOOKBACK_MIN, store.minute(c)
        n_min = stop - start
        out = {k: np.full((config.N_NODES, n_min), np.nan, np.float32) for k in models}
        minutes = np.arange(start, stop)
        for lo in range(0, config.N_NODES, NODE_CHUNK):
            nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
            Xb = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
            for k, m in models.items():
                pred = m.predict(Xb) if k == "gbm" else m.predict_proba(Xb)[:, 1]
                out[k][nodes] = pred.reshape(len(nodes), n_min)
        print(f"{name}: predicted", flush=True)

        temp = store.window(config.TARGET, start, stop)
        known = np.isfinite(temp)
        days = n_min / 1440
        total_days += days
        future = np.full_like(temp, np.nan)
        future[:, :-H] = temp[:, H:]
        mask = known & np.isfinite(future)
        fold = {"train": f"{a:%Y-%m-%d} to {b - pd.Timedelta(days=1):%Y-%m-%d}",
                "check": f"{b:%Y-%m-%d} to {c - pd.Timedelta(days=1):%Y-%m-%d}",
                "after_cooling_change": bool(b >= COOLING_CHANGE), "days": days,
                "forecast": accuracy(out["gbm"][mask], (future - temp)[mask], temp[mask]),
                "persistence": accuracy(np.zeros(int(mask.sum())), (future - temp)[mask],
                                        temp[mask]),
                "levels": {}}
        for lv in LEVELS_C:
            curve = warning_model.threshold_curve(out[lv], temp, H, level=lv)
            for q in curve:
                curves[lv][q["threshold"]].append(counts(q))
            base = warning_scores(baselines.threshold_alert(temp, lv - BASELINE_GAP_C) & known,
                                  temp, H, level=lv)
            base_parts[lv].append(counts(base))
            fold["levels"][str(lv)] = {"curve": curve, "baseline": base}
        res["folds"][name] = fold

    res["pooled"] = {}
    for lv in LEVELS_C:
        pooled_curve = [{"threshold": t, **pool(parts, total_days)}
                        for t, parts in curves[lv].items()]
        chosen = max(pooled_curve, key=lambda p: (p["f1"], -p["threshold"]))
        # each fold scored at the pooled choice, to see whether it holds month by month
        per_fold = {name: next(q for q in f["levels"][str(lv)]["curve"]
                               if q["threshold"] == chosen["threshold"])
                    for name, f in res["folds"].items()}
        res["pooled"][str(lv)] = {"curve": pooled_curve, "chosen": chosen, "per_fold": per_fold,
                                  "baseline": pool(base_parts[lv], total_days)}
    res["total_days"] = total_days
    return res


def pct(x) -> str:
    return "-" if x != x else f"{x * 100:.1f}%"


def markdown(r: dict) -> str:
    lines = [
        "# Time-series cross-validation",
        "",
        "Four folds, each training fresh models on earlier months and checking them on a "
        "later month they have not seen. Warning classifier 15 minutes ahead at 75, 78 and "
        "80 C, settings as already chosen; counts are added up across folds "
        f"({r['total_days']:.0f} days checked in all) and the alarm threshold is chosen on "
        "the pooled results by F1. "
        f"Baseline: a simple alert {BASELINE_GAP_C} C below each level. Seed {r['seed']}, code "
        f"at commit {r['commit']}. The test period is not used.",
        "",
        "![Pooled warnings at each level](cross_validation.png)",
        "",
        "## Folds",
        "",
        "| Fold | Train | Check | After cooling change | Forecast error (C) | "
        "Persistence error (C) |",
        "|---|---|---|---|---|---|",
    ]
    for name, f in r["folds"].items():
        lines.append(f"| {name} | {f['train']} | {f['check']} | "
                     f"{'yes' if f['after_cooling_change'] else 'no'} | "
                     f"{f['forecast']['error_c']:.3f} | {f['persistence']['error_c']:.3f} |")
    lines += ["", "## Pooled warnings, 15 minutes ahead", "",
              "| Level | Events | Warned by | Events warned | Warned early | Alarms right | "
              "False alarms per day |", "|---|---|---|---|---|---|---|"]
    for lv, q in r["pooled"].items():
        c, b = q["chosen"], q["baseline"]
        for label, s in ((f"classifier (p >= {c['threshold']:.2f})", c),
                         (f"alert at {int(lv) - BASELINE_GAP_C} C", b)):
            lines.append(f"| {lv} C | {s['events']:,} | {label} | {pct(s['warned_share'])} | "
                         f"{pct(s['warned_early_share'])} | {pct(s['precision'])} | "
                         f"{s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Each fold at the pooled threshold", "",
              "| Level | Fold | Events | Events warned | Alarms right | False alarms per day |",
              "|---|---|---|---|---|---|"]
    for lv, q in r["pooled"].items():
        for name, s in q["per_fold"].items():
            lines.append(f"| {lv} C | {name} | {s['events']:,} | {pct(s['warned_share'])} | "
                         f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"75": "#2a6f97", "78": "#e07a1f", "80": "#c1121f"}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for lv, q in r["pooled"].items():
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colours[lv],
                label=f"{lv} C classifier ({q['chosen']['events']:,} events)")
        c, b = q["chosen"], q["baseline"]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec=colours[lv], mew=2)
        ax.plot(b["warned_share"] * 100, b["precision"] * 100, "s", ms=6, mfc="white",
                mec=colours[lv], label=f"alert at {int(lv) - BASELINE_GAP_C} C")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Threshold events warned in time (%)")
    ax.set_ylabel("Alarms that were right (%)")
    ax.set_title("Warnings 15 minutes ahead, pooled over four folds")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = run()
    slim = {**r, "folds": {n: {**f, "levels": {lv: {"baseline": q["baseline"]}
                                                for lv, q in f["levels"].items()}}
                           for n, f in r["folds"].items()}}
    (REPORTS / "cross_validation.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / "cross_validation.md").write_text(markdown(r))
    chart(r, REPORTS / "cross_validation.png")
    print((REPORTS / "cross_validation.md").read_text())


if __name__ == "__main__":
    main()
