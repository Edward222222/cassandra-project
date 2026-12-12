"""One shared model, or separate models for parts of the machine?

Same four time-ordered folds as the cross-validation (#112), 15 minutes ahead at 75 C.
Four versions of the warning classifier and the forecaster, all from the same sampled
node-minutes (same seed, settings and total sample size):

- ``shared``: one model for every node, as now.
- ``per rack``: one model per rack (49), each trained on the samples from its own rack.
- ``per group``: nodes split into four groups by how hot they ran in the training months
  (quartiles of mean GPU 0 temperature), one model per group.
- ``shared + node profile``: one model with two extra inputs describing the node's own
  history in the training months: its mean GPU 0 temperature and the share of its minutes
  at 70 C or more. This lets one model treat nodes differently without splitting the data.

Splitting gives each model fewer examples; that trade-off is what is being tested. Counts
are added up across folds and the threshold chosen on the pooled results. The test period
is not touched. Results go to ``reports/node_models.md``, ``.json`` and ``.png``.

Usage:  python -m cassandra.ml.node_models
"""
from __future__ import annotations

import json
import warnings

import numpy as np

from cassandra import config
from cassandra.data import racks
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import FOLDS, H, counts, pct, pool
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import CANDIDATES, SEED
from cassandra.ml.metrics import HOT_C, accuracy
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, dataset, git_commit
from cassandra.ml.warning_model import THRESHOLDS

LEVEL_C = config.THRESHOLD_C
REPORTS = config.REPO_ROOT / "reports"
VERSIONS = ("shared", "per rack", "per group", "shared + node profile")
N_GROUPS = 4
MIN_EACH_CLASS = 20  # a classifier part needs this many crossings and non-crossings


def node_profile(store, start: int, stop: int, block: int = 20_000) -> np.ndarray:
    """(N_NODES, 2): each node's mean GPU 0 temperature and share of minutes >= HOT_C."""
    total = np.zeros(config.N_NODES)
    hot = np.zeros(config.N_NODES)
    known = np.zeros(config.N_NODES)
    for lo in range(start, stop, block):
        g = store.window(config.TARGET, lo, min(lo + block, stop))
        ok = np.isfinite(g)
        total += np.where(ok, g, 0).sum(1)
        hot += (np.where(ok, g, -np.inf) >= HOT_C).sum(1)
        known += ok.sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.column_stack([total / known, hot / known]).astype(np.float32)


def groups_from(profile: np.ndarray) -> np.ndarray:
    """Group 0-3 by quartile of mean temperature; nodes with no data join the middle group."""
    mean = profile[:, 0]
    edges = np.nanquantile(mean, [0.25, 0.5, 0.75])
    g = np.searchsorted(edges, np.where(np.isfinite(mean), mean, edges[1]), side="right")
    return g.astype(int)


def sampled(store, builder, period, kind):
    """Training rows plus the node of each row (the builder is wrapped to record it)."""
    rng = np.random.default_rng(SEED)
    keep = {}
    orig = builder.build

    def build(nodes, minutes):
        keep["nodes"] = np.asarray(nodes)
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
    return X, y, keep["nodes"]


def fit_split(make, X, y, part, classifier):
    """One model per part. A part with too few rows, fewer than MIN_EACH_CLASS rows of either
    class, or an input missing in every row (the trees cannot be built on it) falls back to
    None, which means the shared model is used there."""
    models = {}
    for k in np.unique(part):
        sel = part == k
        if sel.sum() < 200 or (classifier and min(np.bincount(y[sel].astype(int),
                                                            minlength=2)) < MIN_EACH_CLASS):
            models[int(k)] = None
            continue
        Xs = X[sel]
        if np.isnan(Xs).all(axis=0).any():  # an input never seen in this part
            models[int(k)] = None
            continue
        models[int(k)] = make().fit(Xs, y[sel])
    return models


def run() -> dict:
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    gbm_make = CANDIDATES["gbm"][model_store.info(f"gbm_h{H}")["settings"]]
    warn_make = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0

    for name, a, b, c in FOLDS:
        train = Period(name, store.minute(a), store.minute(b))
        profile = node_profile(store, train.start, train.stop)
        group = groups_from(profile)
        rack = racks.rack_of(np.arange(config.N_NODES))
        models = {}
        fallback = {"per rack": 0, "per group": 0}
        for kind, make in (("gbm", gbm_make), ("warn", warn_make)):
            X, y, nodes = sampled(store, builder, train, kind)
            models[(kind, "shared")] = make().fit(X, y)
            models[(kind, "shared + node profile")] = make().fit(
                np.column_stack([X, profile[nodes]]), y)
            for v, part in (("per rack", rack), ("per group", group)):
                models[(kind, v)] = fit_split(make, X, y, part[nodes], kind == "warn")
                fallback[v] += sum(m is None for m in models[(kind, v)].values())
        print(f"{name}: fitted", flush=True)

        start, stop = store.minute(b) + LOOKBACK_MIN, store.minute(c)
        n_min = stop - start
        out = {k: np.full((config.N_NODES, n_min), np.nan, np.float32) for k in models}
        minutes = np.arange(start, stop)

        def predict(m, X, kind):
            return m.predict(X) if kind == "gbm" else m.predict_proba(X)[:, 1]

        for r in range(racks.N_RACKS):  # one rack at a time, so each rack's model applies
            nodes = np.arange(r * racks.NODES_PER_RACK, (r + 1) * racks.NODES_PER_RACK)
            node_rows = np.repeat(nodes, n_min)
            Xb = builder.build(node_rows, np.tile(minutes, len(nodes)))
            for kind in ("gbm", "warn"):
                shared = predict(models[(kind, "shared")], Xb, kind)
                out[(kind, "shared")][nodes] = shared.reshape(len(nodes), n_min)
                out[(kind, "shared + node profile")][nodes] = predict(
                    models[(kind, "shared + node profile")],
                    np.column_stack([Xb, profile[node_rows]]), kind).reshape(len(nodes), n_min)
                m = models[(kind, "per rack")][r] if r in models[(kind, "per rack")] else None
                p = shared if m is None else predict(m, Xb, kind)
                out[(kind, "per rack")][nodes] = p.reshape(len(nodes), n_min)
                gp = np.empty_like(shared)
                for g in np.unique(group[nodes]):
                    sel = group[node_rows] == g
                    mg = models[(kind, "per group")].get(int(g))
                    gp[sel] = shared[sel] if mg is None else predict(mg, Xb[sel], kind)
                out[(kind, "per group")][nodes] = gp.reshape(len(nodes), n_min)
        print(f"{name}: predicted", flush=True)

        temp = store.window(config.TARGET, start, stop)
        days = n_min / 1440
        total_days += days
        future = np.full_like(temp, np.nan)
        future[:, :-H] = temp[:, H:]
        mask = np.isfinite(temp) & np.isfinite(future)
        change = (future - temp)[mask]
        fold = {"days": days, "persistence_error_c": float(np.abs(change).mean()),
                "fallback_to_shared": fallback, "versions": {}}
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
        "# One shared model, or separate models per rack or node group",
        "",
        f"Same four folds as `cross_validation.md`, 15 minutes ahead at {r['level_c']} C "
        f"({r['total_days']:.0f} days checked). All versions use the same sampled node-minutes "
        f"and settings. Seed {r['seed']}, code at commit {r['commit']}. The test period is "
        "not used.",
        "",
        "![Pooled warnings for the four versions](node_models.png)",
        "",
        "## Warning classifier, pooled",
        "",
        "| Version | Threshold | Events | Events warned | Warned early | Alarms right | "
        "False alarms per day |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in VERSIONS:
        s = r["pooled"][v]["chosen"]
        lines.append(f"| {v} | {s['threshold']:.2f} | {s['events']:,} | "
                     f"{pct(s['warned_share'])} | {pct(s['warned_early_share'])} | "
                     f"{pct(s['precision'])} | {s['false_alarms_per_day']:.0f} |")
    lines += ["", "## Each fold", "",
              "| Fold | Version | Forecast error (C) | Persistence (C) | Events warned | "
              "Alarms right |", "|---|---|---|---|---|---|"]
    for n, f in r["folds"].items():
        for v in VERSIONS:
            q = r["pooled"][v]["per_fold"][n]
            lines.append(f"| {n} | {v} | {f['versions'][v]['forecast']['error_c']:.3f} | "
                         f"{f['persistence_error_c']:.3f} | {pct(q['warned_share'])} | "
                         f"{pct(q['precision'])} |")
    lines += ["", "Each fold is scored at its version's pooled threshold. A rack or group with "
              f"too few training rows, fewer than {MIN_EACH_CLASS} threshold crossings, or an "
              "input missing in all its "
              "rows uses the shared model; "
              "per fold: " + "; ".join(f"{n} {f['fallback_to_shared']}"
                                        for n, f in r["folds"].items()) + ".", ""]
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = dict(zip(VERSIONS, ("#2a6f97", "#e07a1f", "#5a9e4b", "#8e5ea2"), strict=True))
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for v in VERSIONS:
        q = r["pooled"][v]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colours[v], label=v)
        c = q["chosen"]
        ax.plot(c["warned_share"] * 100, c["precision"] * 100, "o", ms=9, mfc="none",
                mec=colours[v], mew=2)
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
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        r = run()
    slim = {**r, "folds": {n: {**f, "versions": {v: {"forecast": q["forecast"]}
                                                  for v, q in f["versions"].items()}}
                           for n, f in r["folds"].items()}}
    (REPORTS / "node_models.json").write_text(json.dumps(slim, indent=2) + "\n")
    (REPORTS / "node_models.md").write_text(markdown(r))
    chart(r, REPORTS / "node_models.png")
    print((REPORTS / "node_models.md").read_text())


if __name__ == "__main__":
    main()
