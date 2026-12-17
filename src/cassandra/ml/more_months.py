"""Does a year of extra training data let the neural network catch up? (#120)

The temporal convolutional network (#102) caught up with gradient boosting as its training
data grew. This adds October 2020 to March 2021 (earlier than every checked period, so
nothing leaks) and trains for longer. Four versions on the same four folds as the
cross-validation, 15 minutes ahead at 75 C:

- gradient boosting, as now: trained on the fold's usual months, 500,000 node-minutes;
- gradient boosting + a year: trained from 1 October 2020 up to the same point;
- TCN, as now: the fold's usual months, 500,000 windows;
- TCN + a year: from 1 October 2020.

Both TCNs may train for up to 20 passes, stopping after 3 without improvement on the
held-out last 10% of their training period. April to August 2021 were not downloaded and
read as missing; samples are only drawn where readings exist.

Every version samples the same number of node-minutes (500,000), spread over more months
for "+ a year". In #102 the network improved from fold 1 to fold 4 with the same sample
count, so what helped was the span of months, not the count; a larger sample also did not
fit in this machine's memory. Windows are stored at half precision.

Counts are added up across folds and the threshold chosen on the pooled results. The test
period is not touched. Results go to ``reports/more_months.md``, ``.json`` and ``.png``.

Usage:  python -m cassandra.ml.more_months
"""
from __future__ import annotations

import gc
import json

import numpy as np
import pandas as pd
import torch

from cassandra import config
from cassandra.data import jobs as job_table
from cassandra.data.job_grid import job_nodes
from cassandra.data.store import GridStore
from cassandra.ml import model_store, sequence_model, warning_model
from cassandra.ml.cross_validation import FOLDS, H, counts, pct, pool
from cassandra.ml.features import IDLE, UNKNOWN, FeatureBuilder, job_age_grid
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, git_commit
from cassandra.ml.warning_model import THRESHOLDS

LEVEL_C = config.THRESHOLD_C
REPORTS = config.REPO_ROOT / "reports"
EXT_START = pd.Timestamp("2020-10-01", tz="UTC")
EXT_MONTHS = config.EARLY_MONTHS + config.NO_DATA_MONTHS + config.MONTHS
N_EXT = N_TRAIN
MAX_EPOCHS, PATIENCE = 20, 3
VERSIONS = ("gradient boosting", "gradient boosting + a year", "TCN", "TCN + a year")
NODE_CHUNK = 49
WINDOW_CHUNK = 100_000
MIN_BUSY = 0.5  # share of node-minutes with a job below which a job table is incomplete


def check_contiguous(months) -> None:
    starts = [config.month_start(m) for m in months]
    for a, b in zip(starts, starts[1:], strict=False):
        if a + pd.offsets.MonthBegin(1) != b:
            raise ValueError(f"months not contiguous at {a:%Y-%m} -> {b:%Y-%m}")


def job_age_for(store) -> np.ndarray:
    """Job-age grid on the extended timeline (built once, pseudonymised job list).

    Some 2020-21 job tables are incomplete: in November 2020 the job table has a job on
    only 28% of node-minutes, and node power is almost the same with and without one. An
    early month where fewer than half of the node-minutes have a job, or with no job table
    at all, is marked UNKNOWN, so the model sees "not known" rather than "idle".
    """
    path = config.processed_dir() / "grids" / f"job_age_from_{EXT_MONTHS[0]}.npy"
    if not path.exists():
        months = [m for m in config.EARLY_MONTHS + config.MONTHS if config.job_file(m).exists()]
        jn = job_nodes(job_table.build(months), store)
        age = job_age_grid(jn, store.n_minutes)
        for m in config.EARLY_MONTHS + config.NO_DATA_MONTHS:
            s = store.minute(config.month_start(m))
            e = s + config.month_minutes(m)
            if not config.job_file(m).exists() or (age[:, s:e] != IDLE).mean() < MIN_BUSY:
                age[:, s:e] = UNKNOWN
        np.save(path, age)
    return np.load(path, mmap_mode="r")


def unknown_job_months(job_age, store) -> list[str]:
    return [m for m in config.EARLY_MONTHS
            if job_age[0, store.minute(config.month_start(m))] == UNKNOWN]


def window_inputs(store, nodes, minutes, mean, std) -> np.ndarray:
    """TCN inputs for the sampled windows, built in chunks and kept at half precision."""
    n_ch = 2 * len(config.METRICS)
    out = np.empty((len(nodes), n_ch, sequence_model.WINDOW), np.float16)
    for lo in range(0, len(nodes), WINDOW_CHUNK):
        s = slice(lo, lo + WINDOW_CHUNK)
        raw = sequence_model.windows(store, nodes[s], minutes[s])
        out[s] = sequence_model.to_input(raw, mean, std)
    return out


def sampled(store, builder, period, n):
    """Hand-made inputs, labels, and the sampled (node, minute) pairs."""
    keep = {}
    orig = builder.build

    def build(nodes, minutes):
        keep["nodes"], keep["minutes"] = np.asarray(nodes), np.asarray(minutes)
        return orig(nodes, minutes)

    builder.build = build
    try:
        rng = np.random.default_rng(SEED)
        X, yw = warning_model.dataset(store, builder, period, n, rng, 0.5, LEVEL_C)
    finally:
        builder.build = orig
    return X, yw[H], keep["nodes"], keep["minutes"]


def fold_result(store, builder, warn_make, name, a, b, c) -> dict:
    stop = store.minute(b)
    trains = {"": (Period(name, store.minute(a), stop), N_TRAIN),
              " + a year": (Period(name, store.minute(EXT_START), stop), N_EXT)}
    gbm, tcn, scale, rows = {}, {}, {}, {}
    for suffix, (period, n) in trains.items():
        X, y, nodes, minutes = sampled(store, builder, period, n)
        gbm[suffix] = warn_make().fit(X, y)
        del X
        mean, std = sequence_model.scaling(store, period.start, period.stop)
        Xs = window_inputs(store, nodes, minutes, mean, std)
        cut = period.start + 0.9 * (period.stop - period.start)
        tcn[suffix] = sequence_model.train(Xs, y, minutes >= cut,
                                           log=lambda s: print(s, flush=True),
                                           max_epochs=MAX_EPOCHS, patience=PATIENCE)
        scale[suffix] = (mean, std)
        rows[suffix] = int(len(y))
        del Xs
        gc.collect()
        print(f"{name}{suffix}: fitted on {len(y):,} rows", flush=True)

    start, end = stop + LOOKBACK_MIN, store.minute(c)
    n_min = end - start
    out = {v: np.full((config.N_NODES, n_min), np.nan, np.float32) for v in VERSIONS}
    mins = np.arange(start, end)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nd = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        Xb = builder.build(np.repeat(nd, n_min), np.tile(mins, len(nd)))
        for suffix in trains:
            out[f"gradient boosting{suffix}"][nd] = (
                gbm[suffix].predict_proba(Xb)[:, 1].reshape(len(nd), n_min))
            out[f"TCN{suffix}"][nd] = sequence_model.predict_series(
                tcn[suffix], store, nd, start, end, *scale[suffix])
    print(f"{name}: predicted", flush=True)

    temp = store.window(config.TARGET, start, end)
    fold = {"days": n_min / 1440, "training_rows": rows, "versions": {}}
    for v in VERSIONS:
        fold["versions"][v] = {"curve": warning_model.threshold_curve(out[v], temp, H,
                                                                      level=LEVEL_C)}
    return fold


def run() -> dict:
    check_contiguous(EXT_MONTHS)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    store = GridStore(months=EXT_MONTHS)
    job_age = job_age_for(store)
    builder = FeatureBuilder(store, job_age)
    warn_make = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "rows_now": N_TRAIN, "rows_with_year": N_EXT, "max_epochs": MAX_EPOCHS,
           "job_info_unknown": unknown_job_months(job_age, store), "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0
    cache = config.processed_dir() / "more_months_folds"
    cache.mkdir(parents=True, exist_ok=True)
    for name, a, b, c in FOLDS:
        saved = cache / f"{name.replace(' ', '_')}_{res['commit']}.json"
        if saved.exists():  # finished by an earlier, interrupted run of this commit
            fold = json.loads(saved.read_text())
        else:
            fold = fold_result(store, builder, warn_make, name, a, b, c)
            saved.write_text(json.dumps(fold))
            gc.collect()
        total_days += fold["days"]
        for v in VERSIONS:
            for q in fold["versions"][v]["curve"]:
                curves[v][q["threshold"]].append(counts(q))
        res["folds"][name] = fold
        print(f"{name}: done", flush=True)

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
        "# A year of extra training data for the neural network",
        "",
        f"Same four folds as `cross_validation.md`, 15 minutes ahead at {r['level_c']} C "
        f"({r['total_days']:.0f} days checked). \"+ a year\" adds October 2020 to March 2021 "
        f"to each fold's training data; every version samples {r['rows_now']:,} node-minutes. "
        f"Both TCNs train for up to {r['max_epochs']} passes. "
        f"Seed {r['seed']}, code at commit {r['commit']}. The test period is not used.",
        "",
        "Job tables for " + ", ".join(r["job_info_unknown"]) + " are missing or incomplete, so "
        "gradient boosting's job inputs are marked unknown there (the TCN does not use them).",
        "",
        "![Pooled warnings for the four versions](more_months.png)",
        "",
        "## Warning classifier, pooled",
        "",
        "| Model | Threshold | Events | Events warned | Warned early | Alarms right | "
        "False alarms per day |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in VERSIONS:
        s = r["pooled"][v]["chosen"]
        lines.append(f"| {v} | {s['threshold']:.2f} | {s['events']:,} | "
                     f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                     f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Each fold", "", "| Fold | Model | Events warned | Alarms right |",
              "|---|---|---|---|"]
    for n in r["folds"]:
        for v in VERSIONS:
            q = r["pooled"][v]["per_fold"][n]
            lines.append(f"| {n} | {v} | {pct(q['warned_share'])} | {pct(q['precision'])} |")
    lines += ["", "Each fold is scored at its model's pooled threshold.", ""]
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = {"gradient boosting": ("#2a6f97", "-"), "gradient boosting + a year": ("#2a6f97", "--"),
             "TCN": ("#e07a1f", "-"), "TCN + a year": ("#e07a1f", "--")}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for v in VERSIONS:
        colour, line = style[v]
        q = r["pooled"][v]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                line, marker="o", ms=3, color=colour, label=v)
        ch = q["chosen"]
        ax.plot(ch["warned_share"] * 100, ch["precision"] * 100, "o", ms=9, mfc="none",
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
    (REPORTS / "more_months.json").write_text(json.dumps(
        {**r, "folds": {n: {"days": f["days"], "training_rows": f["training_rows"]}
                        for n, f in r["folds"].items()}}, indent=2) + "\n")
    (REPORTS / "more_months.md").write_text(markdown(r))
    chart(r, REPORTS / "more_months.png")
    print((REPORTS / "more_months.md").read_text())


if __name__ == "__main__":
    main()
