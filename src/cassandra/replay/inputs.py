"""What the rule layer sees during a replay, prepared once per period (#53).

For each minute of a period: the warning model's probability (15 minutes ahead) and the
temperature for every node, and every job start with its job-start risk and QoS. The
models are trained only on data before the period:

- tune (1-10 January 2022): models trained on ``train_tune`` (October to December 2021);
- test (11 January to 31 March 2022): models trained on ``train_final`` (to 10 January),
  reusing the warning probabilities the final test (#103) already made.

Cached in ``<processed>/replay/``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.job_features import JobInfo, folder
from cassandra.ml import job_start, model_store, warning_model
from cassandra.ml.features import FeatureBuilder, load_job_age, never_seen
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import N_TRAIN

H = 15
NODE_CHUNK = 49
TRAIN_OF = {"tune": "train_tune", "test": "train_final"}


def cache_dir():
    d = config.processed_dir() / "replay"
    d.mkdir(parents=True, exist_ok=True)
    return d


def window(store, name: str) -> tuple[int, int]:
    p = periods(store)[name]
    return p.start + LOOKBACK_MIN, p.stop


def warning_probs(store, name: str) -> np.ndarray:
    """(nodes, minutes) probability of crossing 75 C within 15 minutes."""
    if name == "test":  # made once by the final test, from models trained to 10 January
        return np.load(config.processed_dir() / "final_test" / f"warn_h{H}.npy", mmap_mode="r")
    path = cache_dir() / f"{name}_warn_h{H}.npy"
    if path.exists():
        return np.load(path, mmap_mode="r")
    builder = FeatureBuilder(store, load_job_age(store))
    train = periods(store)[TRAIN_OF[name]]
    rng = np.random.default_rng(SEED)
    X, ys = warning_model.dataset(store, builder, train, N_TRAIN, rng, warm_share=0.5)
    model = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]().fit(X, ys[H])
    del X
    start, stop = window(store, name)
    n_min = stop - start
    out = np.full((config.N_NODES, n_min), np.nan, np.float16)
    minutes = np.arange(start, stop)
    for lo in range(0, config.N_NODES, NODE_CHUNK):
        nodes = np.arange(lo, min(lo + NODE_CHUNK, config.N_NODES))
        Xb = builder.build(np.repeat(nodes, n_min), np.tile(minutes, len(nodes)))
        out[nodes] = model.predict_proba(Xb)[:, 1].reshape(len(nodes), n_min)
    np.save(path, out)
    return out


def all_starts(lo: int, hi: int) -> pd.DataFrame:
    """Every (node, minute) where a job starts in [lo, hi), with the job's row."""
    index = np.load(folder() / "job_index.npy", mmap_mode="r")
    rows = []
    for n in range(config.N_NODES):
        j = np.asarray(index[n, max(lo - 1, 0):hi])
        at = np.flatnonzero((j[1:] != j[:-1]) & (j[1:] >= 0)) + 1
        mins = at + max(lo - 1, 0)
        keep = mins >= lo
        rows.append(pd.DataFrame({"node": n, "minute": mins[keep], "job_row": j[at][keep]}))
    return pd.concat(rows, ignore_index=True)


def job_starts(store, name: str) -> pd.DataFrame:
    """Every job start in the period with its job-start risk and QoS."""
    path = cache_dir() / f"{name}_job_starts.parquet"
    if path.exists():
        return pd.read_parquet(path)
    builder = FeatureBuilder(store, load_job_age(store), job_info=JobInfo())
    make = warning_model.CANDIDATES[model_store.info(f"warn_h{H}")["settings"]]
    train_p = periods(store)[TRAIN_OF[name]]
    train = job_start.starts(store, train_p.start, train_p.stop)
    if len(train) > job_start.MAX_TRAIN:
        train = train.sample(job_start.MAX_TRAIN, random_state=SEED)
    Xt = builder.build(train["node"].to_numpy(), train["minute"].to_numpy())
    blank = never_seen(Xt)
    Xt[:, blank] = 0
    model = make().fit(Xt, train["hot"])
    start, stop = window(store, name)
    s = all_starts(start, stop)
    Xs = builder.build(s["node"].to_numpy(), s["minute"].to_numpy())
    Xs[:, blank] = 0
    s["risk"] = model.predict_proba(Xs)[:, 1].astype(np.float32)
    attrs = pd.read_parquet(folder() / "job_attrs.parquet", columns=["qos"])
    s["qos"] = attrs["qos"].to_numpy()[s["job_row"].to_numpy()]
    s.to_parquet(path, index=False)
    return s
