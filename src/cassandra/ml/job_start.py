"""Is it safe to start this job on this node? Scored at each real job start (#122).

The main action in Cassandra is holding a node: no new job starts on it for a while. That
decision is made at the moment a job is placed, so this checks the question a scheduler
would ask then: will this node's GPU 0 cross 75 C during the job's first hour?

For every (job, node) start in the four cross-validation folds where GPU 0 is below 75 C
and known at the start, the label is whether any reading in the next 60 minutes is 75 C
or more. Three scores are compared on each fold's unseen month:

- temperature now (the reading at the start; a higher reading ranks as riskier);
- a gradient-boosted classifier on the current inputs at the start minute;
- the same classifier with the job inputs added (what the job asked for, and its
  finished array siblings; ``features.JOB_FEATURES``).

Both classifiers are trained on job starts in the fold's training months (up to 300,000,
same seed and settings as the warning classifier). Reported per fold and pooled: the share
of starts that go hot, ROC AUC, average precision, and precision at 50% and 80% of hot
starts caught. The test period is not touched.

Usage:  python -m cassandra.ml.job_start
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score

from cassandra import config
from cassandra.data.job_features import JobInfo, folder
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import FOLDS, H, pct
from cassandra.ml.features import FEATURE_NAMES, FeatureBuilder, load_job_age, never_seen
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN
from cassandra.ml.train_forecasters import git_commit

LEVEL_C = config.THRESHOLD_C
AHEAD_MIN = 60
MAX_TRAIN = 300_000
REPORTS = config.REPO_ROOT / "reports"
SCORES = ("temperature now", "classifier", "classifier + job inputs")


def starts(store, lo: int, hi: int) -> pd.DataFrame:
    """(job, node) starts in [lo, hi) with GPU 0 known and below LEVEL_C, and their labels."""
    index = np.load(folder() / "job_index.npy", mmap_mode="r")
    rows = []
    for n in range(config.N_NODES):  # a start is a minute where the node's job changes
        j = np.asarray(index[n, max(lo - 1, 0):hi])
        change = np.flatnonzero((j[1:] != j[:-1]) & (j[1:] >= 0)) + 1 + max(lo - 1, 0)
        rows.append(pd.DataFrame({"node": n, "minute": change}))
    df = pd.concat(rows, ignore_index=True)
    df = df[(df["minute"] >= lo) & (df["minute"] < hi)]
    nodes, mins = df["node"].to_numpy(), df["minute"].to_numpy()
    now = store.values(config.TARGET, nodes, mins)
    ahead = np.stack([store.values(config.TARGET, nodes, mins + k)
                      for k in range(1, AHEAD_MIN + 1)])
    known_ahead = np.isfinite(ahead).any(axis=0)
    with np.errstate(invalid="ignore"):
        hot = (np.nanmax(np.where(np.isfinite(ahead), ahead, -np.inf), axis=0) >= LEVEL_C)
    keep = np.isfinite(now) & (now < LEVEL_C) & known_ahead
    return pd.DataFrame({"node": nodes[keep], "minute": mins[keep], "now": now[keep],
                         "hot": hot[keep].astype(int)})


def scores_at(y, s) -> dict:
    p, r, _ = precision_recall_curve(y, s)

    def prec_at(recall):
        ok = r >= recall
        return float(p[ok].max()) if ok.any() else float("nan")

    return {"starts": int(len(y)), "hot_share": float(np.mean(y)),
            "roc_auc": float(roc_auc_score(y, s)),
            "average_precision": float(average_precision_score(y, s)),
            "precision_at_50": prec_at(0.5), "precision_at_80": prec_at(0.8)}


def run() -> dict:
    store = GridStore()
    job_age = load_job_age(store)
    withjob = FeatureBuilder(store, job_age, job_info=JobInfo())
    make = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]
    res = {"commit": git_commit(), "seed": SEED, "ahead_min": AHEAD_MIN, "level_c": LEVEL_C,
           "folds": {}}
    pooled = {k: [] for k in ("y", *SCORES)}
    for name, a, b, c in FOLDS:
        train = starts(store, store.minute(a), store.minute(b))
        if len(train) > MAX_TRAIN:
            train = train.sample(MAX_TRAIN, random_state=SEED)
        check = starts(store, store.minute(b) + LOOKBACK_MIN, store.minute(c))
        Xt = withjob.build(train["node"].to_numpy(), train["minute"].to_numpy())
        Xc = withjob.build(check["node"].to_numpy(), check["minute"].to_numpy())
        blank = never_seen(Xt)
        Xt[:, blank] = 0
        Xc[:, blank] = 0
        n_base = len(FEATURE_NAMES)
        if withjob.names[:n_base] != FEATURE_NAMES:
            raise ValueError("job inputs must come after the current inputs")
        clf = make().fit(Xt[:, :n_base], train["hot"])
        clf_job = make().fit(Xt, train["hot"])
        y = check["hot"].to_numpy()
        s = {"temperature now": check["now"].to_numpy(),
             "classifier": clf.predict_proba(Xc[:, :n_base])[:, 1],
             "classifier + job inputs": clf_job.predict_proba(Xc)[:, 1]}
        res["folds"][name] = {"training_starts": int(len(train)),
                              "inputs_never_seen": [withjob.names[i] for i in blank],
                              "scores": {k: scores_at(y, v) for k, v in s.items()}}
        pooled["y"].append(y)
        for k in SCORES:
            pooled[k].append(s[k])
        print(f"{name}: {len(check):,} starts checked, {y.mean():.1%} went hot", flush=True)
    y = np.concatenate(pooled["y"])
    res["pooled"] = {k: scores_at(y, np.concatenate(pooled[k])) for k in SCORES}
    res["_curves"] = {k: precision_recall_curve(y, np.concatenate(pooled[k]))[:2]
                      for k in SCORES}
    return res


def markdown(r: dict) -> str:
    p = r["pooled"]
    first = p[SCORES[0]]
    lines = [
        "# Is it safe to start this job on this node?",
        "",
        f"At every job start in the four cross-validation folds where GPU 0 was below "
        f"{r['level_c']} C, will it reach {r['level_c']} C in the next {r['ahead_min']} "
        f"minutes? {first['starts']:,} starts checked; {pct(first['hot_share'])} went hot. "
        f"Seed {r['seed']}, code at commit {r['commit']}. The test period is not used.",
        "",
        "![Precision and recall at job start](job_start.png)",
        "",
        "## Pooled",
        "",
        "| Score | ROC AUC | Average precision | Precision at 50% caught | "
        "Precision at 80% caught |",
        "|---|---|---|---|---|",
    ]
    for k in SCORES:
        s = p[k]
        lines.append(f"| {k} | {s['roc_auc']:.3f} | {s['average_precision']:.3f} | "
                     f"{pct(s['precision_at_50'])} | {pct(s['precision_at_80'])} |")
    lines += ["", "## Each fold", "",
              "| Fold | Starts | Went hot | Score | ROC AUC | Average precision |",
              "|---|---|---|---|---|---|"]
    for n, f in r["folds"].items():
        for k in SCORES:
            s = f["scores"][k]
            lines.append(f"| {n} | {s['starts']:,} | {pct(s['hot_share'])} | {k} | "
                         f"{s['roc_auc']:.3f} | {s['average_precision']:.3f} |")
    lines += ["", "Average precision is the area under the precision-recall curve; a score "
              "with no skill gets the share that went hot.", ""]
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = dict(zip(SCORES, ("#888888", "#2a6f97", "#e07a1f"), strict=True))
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for k in SCORES:
        prec, rec = r["_curves"][k]
        step = max(1, len(prec) // 2000)
        ax.plot(rec[::step] * 100, prec[::step] * 100, color=colours[k], label=k)
    ax.axhline(r["pooled"][SCORES[0]]["hot_share"] * 100, color="#bbbbbb", ls=":",
               label="no skill")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Hot starts caught (%)")
    ax.set_ylabel("Flagged starts that went hot (%)")
    ax.set_title(f"Job starts: will GPU 0 reach {r['level_c']} C within "
                 f"{r['ahead_min']} min? (pooled)")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = run()
    chart(r, REPORTS / "job_start.png")
    r.pop("_curves")
    (REPORTS / "job_start.json").write_text(json.dumps(r, indent=2) + "\n")
    (REPORTS / "job_start.md").write_text(markdown(r))
    print((REPORTS / "job_start.md").read_text())


if __name__ == "__main__":
    main()
