"""The final test: score the chosen models once on the unseen test period (#103).

Every setting was fixed before this run, on data before 11 January 2022:

- Forecasters (ridge, gradient boosting) and the warning classifier use the settings in the
  model manifest, refitted on ``train_final`` (1 October 2021 to 10 January 2022) with the
  same seeded sample size as before.
- Alarm thresholds: 0.35 at 15 minutes ahead, chosen on 102 days of cross-validation
  (#112); 5 and 10 minutes ahead keep the thresholds chosen on the tuning days (#107),
  because cross-validation was only run at 15 minutes.
- The job-start classifier (#122) uses the job inputs and the warning classifier's settings,
  trained on every job start in ``train_final`` (up to 300,000).

Scored on 11 January to 31 March 2022 (every node-minute, and every job start), against
today's 75 C alert, earlier alerts at 70 and 72 C, the trend line, and "stays the same".
This is the only time the test period is scored. Results go to ``reports/final_test.md``,
``.json`` and ``.png``.

Predictions are kept on disk as they are made, so an interrupted run resumes.

Usage:  python -m cassandra.ml.final_test
"""
from __future__ import annotations

import json
import time

import joblib
import numpy as np

from cassandra import config
from cassandra.data.job_features import JobInfo
from cassandra.data.store import GridStore
from cassandra.ml import baselines, job_start, model_store, warning_model
from cassandra.ml.evaluate import EARLY_LEVELS_C, FAMILIES, _f
from cassandra.ml.features import FEATURE_NAMES, FeatureBuilder, load_job_age, never_seen
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import EARLY_MIN, HOT_C, accuracy, warning_scores
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit

THRESHOLDS = {15: 0.35}  # from cross-validation; other horizons use the tuning-day choice
NODE_CHUNK = 20
REPORTS = config.REPO_ROOT / "reports"


def fit(store, builder, train) -> dict:
    rng = np.random.default_rng(SEED)
    X, _, ys = dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
    models = {}
    for h in config.HORIZONS_MIN:
        for family in FAMILIES:
            settings = model_store.info(f"{family}_h{h}")["settings"]
            models[family, h] = (settings, CANDIDATES[family][settings]().fit(X, ys[h]))
    del X
    rng = np.random.default_rng(SEED)
    X, ys = warning_model.dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
    for h in config.HORIZONS_MIN:
        info = model_store.info(f"warn_h{h}")
        t = THRESHOLDS.get(h, info["threshold"])
        models["warn", h] = (f"{info['settings']},p>={t}",
                             warning_model.CANDIDATES[info["settings"]]().fit(X, ys[h]), t)
    print("fitted", flush=True)
    return models


def predict(store, builder, models, start, stop, cache) -> dict:
    """Every node-minute of [start, stop), at half precision, kept on disk in ``cache``.

    Each block of nodes is marked done as it finishes, so a run that is interrupted (the
    machine restarting) carries on from the next block instead of starting again."""
    n_min = stop - start
    out = {}
    for n in ["trend", *FAMILIES, "warn"]:
        for h in config.HORIZONS_MIN:
            f = cache / f"{n}_h{h}.npy"
            out[n, h] = (np.load(f, mmap_mode="r+") if f.exists() else
                         np.lib.format.open_memmap(f, "w+", np.float16, (config.N_NODES, n_min)))
    done_file = cache / "done.txt"
    done = set(map(int, done_file.read_text().split())) if done_file.exists() else set()
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        if lo in done:
            continue
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        X = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
        for h in config.HORIZONS_MIN:
            out["trend", h][nodes] = baselines.trend(X, h).reshape(len(nodes), n_min)
            for family in FAMILIES:
                out[family, h][nodes] = models[family, h][1].predict(X).reshape(len(nodes), n_min)
            out["warn", h][nodes] = (models["warn", h][1].predict_proba(X)[:, 1]
                                     .reshape(len(nodes), n_min))
        for a in out.values():
            a.flush()
        with done_file.open("a") as fh:
            fh.write(f"{lo}\n")
        print(f"predicted nodes {lo}-{nodes[-1]}", flush=True)
    return out


def score_minutes(store, builder, p, cache) -> dict:
    saved = cache / "models.joblib"
    if saved.exists():  # an interrupted run of this commit already fitted them
        models = joblib.load(saved)
    else:
        models = fit(store, builder, p["train_final"])
        joblib.dump(models, saved)
    start, stop = p["test"].start + LOOKBACK_MIN, p["test"].stop
    preds = predict(store, builder, models, start, stop, cache)
    temp = store.window(config.TARGET, start, stop)
    known = np.isfinite(temp)
    res = {"settings": {f"{f}_h{h}": m[0] for (f, h), m in models.items()}, "horizons": {},
           "days": (stop - start) / 1440}
    for h in config.HORIZONS_MIN:  # one model at a time, freed as it goes, to fit in memory
        future = np.full_like(temp, np.nan)
        future[:, :-h] = temp[:, h:]
        mask = known & np.isfinite(future)
        now, change = temp[mask], (future - temp)[mask]
        del future
        acc = {"persistence": accuracy(np.zeros_like(change), change, now)}
        warns = {}
        for level in (config.THRESHOLD_C, *EARLY_LEVELS_C):
            name = ("alert at 75 C (today)" if level == config.THRESHOLD_C
                    else f"alert at {level} C")
            warns[name] = warning_scores(baselines.threshold_alert(temp, level), temp, h)
        for n in ("trend", *FAMILIES):
            c = preds[n, h].astype(np.float32)
            acc[n] = accuracy(c[mask], change, now)
            c += temp
            warns[f"{n} forecast"] = warning_scores(
                known & (np.nan_to_num(c, nan=-np.inf) >= config.THRESHOLD_C), temp, h)
            del c
        t = models["warn", h][2]
        prob = preds["warn", h].astype(np.float32)
        warns[f"warning classifier (p >= {t:.2f})"] = warning_scores(
            known & (np.nan_to_num(prob) >= t), temp, h)
        del prob
        res["horizons"][str(h)] = {"accuracy": acc, "warnings": warns}
        print(f"scored {h} min", flush=True)
    return res


def score_job_starts(store, p) -> dict:
    builder = FeatureBuilder(store, load_job_age(store), job_info=JobInfo())
    make = warning_model.CANDIDATES[model_store.info("warn_h15")["settings"]]
    train = job_start.starts(store, p["train_final"].start, p["train_final"].stop)
    if len(train) > job_start.MAX_TRAIN:
        train = train.sample(job_start.MAX_TRAIN, random_state=SEED)
    test = job_start.starts(store, p["test"].start + LOOKBACK_MIN, p["test"].stop)
    Xt = builder.build(train["node"].to_numpy(), train["minute"].to_numpy())
    Xc = builder.build(test["node"].to_numpy(), test["minute"].to_numpy())
    blank = never_seen(Xt)
    Xt[:, blank] = 0
    Xc[:, blank] = 0
    n_base = len(FEATURE_NAMES)
    y = test["hot"].to_numpy()
    scores = {"temperature now": test["now"].to_numpy(),
              "classifier": make().fit(Xt[:, :n_base], train["hot"])
              .predict_proba(Xc[:, :n_base])[:, 1],
              "classifier + job inputs": make().fit(Xt, train["hot"]).predict_proba(Xc)[:, 1]}
    print("scored job starts", flush=True)
    return {"training_starts": int(len(train)),
            "inputs_never_seen": [builder.names[i] for i in blank],
            "scores": {k: job_start.scores_at(y, v) for k, v in scores.items()}}


def run() -> dict:
    t0 = time.time()
    store = GridStore()
    p = periods(store)
    res = {"commit": git_commit(), "seed": SEED, "train_samples": N_TRAIN,
           "period": "test (11 January to 31 March 2022)"}
    # Predictions are kept with the commit that made them; scoring changes reuse them.
    cache = config.processed_dir() / "final_test"
    cache.mkdir(parents=True, exist_ok=True)
    stamp = cache / "made_at_commit.txt"
    if not stamp.exists():
        stamp.write_text(res["commit"])
    res["predictions_commit"] = stamp.read_text().strip()
    res["minutes"] = score_minutes(store, FeatureBuilder(store, load_job_age(store)), p, cache)
    res["job_starts"] = score_job_starts(store, p)
    res["run_seconds"] = round(time.time() - t0)
    return res


def markdown(r: dict) -> str:
    m = r["minutes"]
    lines = [
        "# Final test: 11 January to 31 March 2022",
        "",
        f"Scored once, on {m['days']:.0f} days never used before. Models refitted on "
        f"{r['train_samples']:,} node-minutes from 1 October 2021 to 10 January 2022 with "
        f"settings fixed in advance. Seed {r['seed']}; predictions made at commit "
        f"{r['predictions_commit']}, scored at commit {r['commit']}.",
        "",
        f"* Error = mean absolute error of the predicted temperature (C). Hot = actual "
        f"temperature h minutes ahead at least {HOT_C:.0f} C.",
        "* Events = crossings of 75 C after 10 quiet minutes. Warned = a warning in the h "
        f"minutes before; early = at least {EARLY_MIN} minutes before. An alarm is right if "
        "the node reaches 75 C within h minutes.",
        "",
        "![Warnings 15 minutes ahead on the test period](final_test.png)",
        "",
    ]
    for h, res in m["horizons"].items():
        lines += [f"## {h} minutes ahead", "", "### Accuracy", "",
                  "| Model | Error (C) | Error when hot (C) |", "|---|---|---|"]
        for n, a in res["accuracy"].items():
            lines.append(f"| {n} | {_f(a['error_c'])} | {_f(a['error_hot_c'])} |")
        first = next(iter(res["warnings"].values()))
        lines += ["", f"### Warnings ({first['events']:,} events)", "",
                  "| Warning from | Events warned | Warned early | Median lead (min) | "
                  "Alarms | Alarms right | False alarms per day |",
                  "|---|---|---|---|---|---|---|"]
        for n, w in res["warnings"].items():
            lines.append(
                f"| {n} | {_f(w['warned_share'] * 100, '{:.1f}%')} | "
                f"{_f(w['warned_early_share'] * 100, '{:.1f}%')} | "
                f"{_f(w['median_lead_min'], '{:.0f}')} | {w['alarms']:,} | "
                f"{_f(w['precision'] * 100 if w['alarms'] else float('nan'), '{:.1f}%')} | "
                f"{_f(w['false_alarms_per_day'], '{:.0f}')} |")
        lines.append("")
    js = r["job_starts"]
    first = next(iter(js["scores"].values()))
    lines += ["## At each job start", "",
              f"Will the node reach 75 C in the job's first hour? {first['starts']:,} starts "
              f"where GPU 0 was below 75 C; {first['hot_share'] * 100:.1f}% went hot. "
              f"Trained on {js['training_starts']:,} starts before the test period.", "",
              "| Score | ROC AUC | Average precision | Precision at 50% caught | "
              "Precision at 80% caught |", "|---|---|---|---|---|"]
    for k, s in js["scores"].items():
        lines.append(f"| {k} | {s['roc_auc']:.3f} | {s['average_precision']:.3f} | "
                     f"{s['precision_at_50'] * 100:.1f}% | {s['precision_at_80'] * 100:.1f}% |")
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    w = r["minutes"]["horizons"]["15"]["warnings"]
    names = [n for n in w if not n.startswith("trend")]
    warned = [w[n]["warned_share"] * 100 for n in names]
    right = [w[n]["precision"] * 100 if w[n]["alarms"] else 0 for n in names]
    y = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(7, 4.6))
    ax.barh(y - 0.2, warned, 0.4, color="#2a6f97", label="threshold events warned in time")
    ax.barh(y + 0.2, right, 0.4, color="#e07a1f", label="alarms that were right")
    ax.set_yticks(y, names, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("%")
    ax.set_title("Test period, 15 minutes ahead at 75 C")
    ax.grid(axis="x", alpha=0.3)
    ax.legend(frameon=False, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.14),
              ncol=2)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = run()
    (REPORTS / "final_test.json").write_text(json.dumps(r, indent=2) + "\n")
    (REPORTS / "final_test.md").write_text(markdown(r))
    chart(r, REPORTS / "final_test.png")
    print((REPORTS / "final_test.md").read_text())


if __name__ == "__main__":
    main()
