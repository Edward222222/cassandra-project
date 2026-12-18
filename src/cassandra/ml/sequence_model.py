"""A neural network on the raw recent readings, compared with gradient boosting (#102).

Instead of hand-made inputs, a small temporal convolutional network (TCN) reads the last
31 minutes of the node's raw sensor readings (``config.METRICS``) and estimates the
probability that GPU 0 crosses 75 C within 15 minutes. This follows the idea of
Seyedkazemi Ardebili et al. (2021), who used temporal convolutional networks for thermal
hazards on a CINECA machine room.

Design:
- Inputs per minute: each sensor scaled with the training months' mean and spread, plus a
  0/1 channel per sensor marking a missing reading (the reading itself is then 0).
- Four causal convolution layers (kernel 3, dilations 1, 2, 4, 8, 32 channels), so the
  output at a minute uses only that minute and the 30 before it. Causal layers let the
  same network score a whole month in one pass, which gives the same result as scoring
  each 31-minute window separately.
- Trained on the same sampled node-minutes, labels and seed as the gradient-boosted
  classifier, with binary cross-entropy and Adam. The last 10% of the training period
  (by time) is held out to pick the number of epochs.

Compared with the current gradient-boosted classifier on the same four folds as the
cross-validation (#112), 15 minutes ahead at 75 C. The test period is not touched.
Needs PyTorch (``pip install -r requirements-seq.txt``). Results go to
``reports/sequence_model.md``, ``.json`` and ``.png``.

Usage:  python -m cassandra.ml.sequence_model
"""
from __future__ import annotations

import gc
import json
import time

import numpy as np
import torch
from torch import nn

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml import model_store, warning_model
from cassandra.ml.cross_validation import FOLDS, H, counts, pct, pool
from cassandra.ml.features import FeatureBuilder, load_job_age
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN, Period
from cassandra.ml.train_forecasters import N_TRAIN, git_commit
from cassandra.ml.warning_model import THRESHOLDS

LEVEL_C = config.THRESHOLD_C
REPORTS = config.REPO_ROOT / "reports"
CHANNELS = 32
DILATIONS = (1, 2, 4, 8)
KERNEL = 3
WINDOW = 1 + (KERNEL - 1) * sum(DILATIONS)  # 31 minutes seen by each output
MAX_EPOCHS = 8
PATIENCE = 2
BATCH = 1024
NODE_CHUNK = 49
VERSIONS = ("gradient boosting", "TCN")


class TCN(nn.Module):
    def __init__(self, n_in: int):
        super().__init__()
        layers, c = [], n_in
        for d in DILATIONS:
            layers += [nn.ConstantPad1d(((KERNEL - 1) * d, 0), 0.0),
                       nn.Conv1d(c, CHANNELS, KERNEL, dilation=d), nn.ReLU()]
            c = CHANNELS
        self.body = nn.Sequential(*layers)
        self.head = nn.Conv1d(CHANNELS, 1, 1)

    def forward(self, x):  # (batch, channels, time) -> logits (batch, time)
        return self.head(self.body(x))[:, 0]


def to_input(raw: np.ndarray, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    """(..., n_metrics, time) raw readings -> (..., 2 * n_metrics, time) scaled + missing."""
    n = raw.shape[-2]
    out = np.empty(raw.shape[:-2] + (2 * n, raw.shape[-1]), np.float32)
    missing = ~np.isfinite(raw)
    out[..., n:, :] = missing
    scaled = out[..., :n, :]
    np.subtract(raw, mean[:, None], out=scaled)
    scaled /= std[:, None]
    scaled[missing] = 0.0
    return out


def windows(store, nodes, minutes) -> np.ndarray:
    """(samples, n_metrics, WINDOW) readings ending at each sampled minute."""
    lags = np.arange(WINDOW - 1, -1, -1)
    out = np.empty((len(nodes), len(config.METRICS), WINDOW), np.float32)
    for j, m in enumerate(config.METRICS):
        for k, lag in enumerate(lags):
            out[:, j, k] = store.values(m, nodes, minutes - lag)
    return out


def scaling(store, start, stop, step=97):
    """Mean and spread of each sensor over the training period (every 97th minute).

    Read in blocks of whole steps, so a long period is never held in memory at once;
    the minutes used are the same as taking every 97th minute of the whole period."""
    block = step * 2000
    mean, std = [], []
    for m in config.METRICS:
        picks = [store.window(m, lo, min(lo + block, stop))[:, ::step]
                 for lo in range(start, stop, block)]
        vals = np.concatenate(picks, axis=1)
        mean.append(np.nanmean(vals))
        std.append(np.nanstd(vals))
    mean, std = np.array(mean, np.float32), np.array(std, np.float32)
    return mean, np.where(std > 0, std, 1).astype(np.float32)


def train(X: np.ndarray, y: np.ndarray, holdout: np.ndarray, log=print,
          max_epochs: int = MAX_EPOCHS, patience: int = PATIENCE) -> TCN:
    torch.manual_seed(SEED)
    model = TCN(X.shape[1])
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.BCEWithLogitsLoss()
    # index into X batch by batch rather than copying the training and held-out rows
    Xall = torch.from_numpy(X)
    yall = torch.from_numpy(y.astype(np.float32))
    fit_rows = torch.from_numpy(np.flatnonzero(~holdout))
    val_rows = torch.from_numpy(np.flatnonzero(holdout))
    gen = torch.Generator().manual_seed(SEED)
    best, best_state, bad = np.inf, None, 0
    for epoch in range(max_epochs):
        model.train()
        order = fit_rows[torch.randperm(len(fit_rows), generator=gen)]
        t0 = time.time()
        for i in range(0, len(order), BATCH):
            idx = order[i:i + BATCH]
            opt.zero_grad()
            loss = loss_fn(model(Xall[idx].float())[:, -1], yall[idx])
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            val = float(np.mean([loss_fn(model(Xall[r].float())[:, -1], yall[r]).item()
                                 for r in val_rows.split(8192)]))
        log(f"  epoch {epoch + 1}: held-out loss {val:.4f} ({time.time() - t0:.0f}s)")
        if val < best - 1e-4:
            best, bad = val, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    model.load_state_dict(best_state)
    model.eval()
    return model


def predict_series(model, store, nodes, start, stop, mean, std) -> np.ndarray:
    """Probabilities for every minute in [start, stop) for the given nodes, in one pass."""
    raw = np.stack([store.window(m, start - (WINDOW - 1), stop)[nodes]
                    for m in config.METRICS], axis=1)
    with torch.no_grad():
        logits = model(torch.from_numpy(to_input(raw, mean, std)))
    return torch.sigmoid(logits).numpy()[:, WINDOW - 1:]


def fold_result(store, builder, warn_make, name, a, b, c) -> dict:
    """Train both models on one fold and score them on its unseen month."""
    train_p = Period(name, store.minute(a), store.minute(b))
    keep = {}
    orig = builder.build

    def build(nodes, minutes, keep=keep, orig=orig):
        keep["nodes"], keep["minutes"] = np.asarray(nodes), np.asarray(minutes)
        return orig(nodes, minutes)

    builder.build = build
    rng = np.random.default_rng(SEED)
    Xf, yw = warning_model.dataset(store, builder, train_p, N_TRAIN, rng, 0.5, LEVEL_C)
    builder.build = orig
    nodes, minutes, y = keep["nodes"], keep["minutes"], yw[H]
    gbm = warn_make().fit(Xf, y)
    del Xf

    mean, std = scaling(store, train_p.start, train_p.stop)
    Xs = to_input(windows(store, nodes, minutes), mean, std)
    cut = train_p.start + 0.9 * (train_p.stop - train_p.start)
    tcn = train(Xs, y, minutes >= cut, log=lambda s: print(s, flush=True))
    del Xs
    print(f"{name}: fitted", flush=True)

    start, stop = store.minute(b) + LOOKBACK_MIN, store.minute(c)
    n_min = stop - start
    out = {v: np.full((config.N_NODES, n_min), np.nan, np.float32) for v in VERSIONS}
    mins = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nd = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        Xb = builder.build(np.repeat(nd, n_min), np.tile(mins, len(nd)))
        out["gradient boosting"][nd] = gbm.predict_proba(Xb)[:, 1].reshape(len(nd), n_min)
        out["TCN"][nd] = predict_series(tcn, store, nd, start, stop, mean, std)
    print(f"{name}: predicted", flush=True)

    temp = store.window(config.TARGET, start, stop)
    days = n_min / 1440
    fold = {"days": days, "versions": {}}
    for v in VERSIONS:
        curve = warning_model.threshold_curve(out[v], temp, H, level=LEVEL_C)
        fold["versions"][v] = {"curve": curve}
    return fold


def run() -> dict:
    torch.set_num_threads(max(1, torch.get_num_threads()))
    store = GridStore()
    builder = FeatureBuilder(store, load_job_age(store))
    warn_make = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]
    res = {"commit": git_commit(), "seed": SEED, "horizon_min": H, "level_c": LEVEL_C,
           "window_min": WINDOW, "folds": {}}
    curves = {v: {t: [] for t in THRESHOLDS} for v in VERSIONS}
    total_days = 0.0

    cache = config.processed_dir() / "sequence_model_folds"
    cache.mkdir(parents=True, exist_ok=True)
    for name, a, b, c in FOLDS:
        saved = cache / f"{name.replace(' ', '_')}_{res['commit']}.json"
        if saved.exists():  # a fold finished by an earlier, interrupted run of this commit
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
        "# Neural network on raw readings (TCN) against gradient boosting",
        "",
        f"Same four folds as `cross_validation.md`, 15 minutes ahead at {r['level_c']} C "
        f"({r['total_days']:.0f} days checked). Both trained on the same sampled node-minutes "
        f"and labels. The TCN reads the last {r['window_min']} minutes of raw sensor readings; "
        "gradient boosting uses the hand-made inputs. "
        f"Seed {r['seed']}, code at commit {r['commit']}. The test period is not used.",
        "",
        "![Pooled warnings for both models](sequence_model.png)",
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

    colours = {"gradient boosting": "#2a6f97", "TCN": "#e07a1f"}
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    for v in VERSIONS:
        q = r["pooled"][v]
        pts = [p for p in q["curve"] if p["alarms"]]
        ax.plot([p["warned_share"] * 100 for p in pts], [p["precision"] * 100 for p in pts],
                "-o", ms=3, color=colours[v], label=v)
        ch = q["chosen"]
        ax.plot(ch["warned_share"] * 100, ch["precision"] * 100, "o", ms=9, mfc="none",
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
    r = run()
    (REPORTS / "sequence_model.json").write_text(json.dumps(
        {**r, "folds": {n: {"days": f["days"]} for n, f in r["folds"].items()}}, indent=2) + "\n")
    (REPORTS / "sequence_model.md").write_text(markdown(r))
    chart(r, REPORTS / "sequence_model.png")
    print((REPORTS / "sequence_model.md").read_text())


if __name__ == "__main__":
    main()
