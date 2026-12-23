"""Build a demo pack: the dashboard's data for a window of a few days, small enough for a
laptop (#137).

The full processed data is about 30 GB. A pack keeps every source the dashboard reads, cut to
one window on the usual minute timeline, so the app runs on it unchanged:
- node readings for each metric the tabs show (grids/<metric>.npy);
- the warning and forecast arrays for the window (final_test/);
- job allocation (job_features/), keeping only the jobs that ran in the window;
- job starts with their risk (replay/), Nagios (nagios/) and facility (facility/) rows;
- a summary of the training months' inputs for the Model tab's drift check (model/).
No rule decisions are included: the app steps the rules from the start of the window.

Usage:  python -m cassandra.demo.pack [--start 2022-02-18] [--stop 2022-02-27] [--out DIR]
Output: DIR/cassandra-demo-<start>-to-<last day>.zip (and the unzipped folder beside it)
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.web import service as web_service
from cassandra.web.sources import GANGLIA, HORIZONS, PACK_FILE, SHOWN, Sources

START, STOP = "2022-02-18", "2022-02-27"     # 9 days: the week before 25 Feb 03:19, and after


def commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True, cwd=config.REPO_ROOT).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def drift_reference(src: Sources) -> dict:
    """The Model tab's training-month summary, worked out on the full data."""
    svc = web_service.MinuteService.__new__(web_service.MinuteService)
    svc.src = src
    return svc._training_reference()


def build(start: str, stop: str, out: Path) -> Path:
    src = Sources.load()
    store = src.store
    lo, hi = store.minute(f"{start}T00:00+00:00"), store.minute(f"{stop}T00:00+00:00")
    if not (src.pred_start <= lo < hi <= src.pred_stop):
        raise SystemExit(f"the window must lie in the test period ({store.timestamp(src.pred_start)}"
                         f" to {store.timestamp(src.pred_stop)})")
    last_day = (pd.Timestamp(stop) - pd.Timedelta(days=1)).date().isoformat()
    name = f"cassandra-demo-{start}-to-{last_day}"
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    for sub in ("grids", "final_test", "job_features", "replay", "nagios", "facility", "model"):
        (folder / sub).mkdir(parents=True)

    for metric in SHOWN + GANGLIA:
        np.save(folder / "grids" / f"{metric}.npy", store.window(metric, lo, hi))
    a, b = lo - src.pred_start, hi - src.pred_start
    for h in HORIZONS:
        np.save(folder / "final_test" / f"warn_h{h}.npy", np.asarray(src.warn[h][:, a:b]))
        np.save(folder / "final_test" / f"gbm_h{h}.npy", np.asarray(src.change[h][:, a:b]))

    index = np.asarray(src.job_index[:, lo:hi])
    used = np.unique(index[index >= 0])
    remap = np.full(len(src.jobs), -1, np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    np.save(folder / "job_features" / "job_index.npy",
            np.where(index >= 0, remap[np.clip(index, 0, None)], -1).astype(np.int32))
    jf = config.processed_dir() / "job_features" / "job_attrs.parquet"
    pd.read_parquet(jf).iloc[used].reset_index(drop=True).to_parquet(
        folder / "job_features" / "job_attrs.parquet")

    starts = pd.read_parquet(config.processed_dir() / "replay" / "test_job_starts.parquet")
    starts[(starts["minute"] >= lo) & (starts["minute"] < hi)].reset_index(drop=True).to_parquet(
        folder / "replay" / "test_job_starts.parquet")

    t0, t1 = store.timestamp(lo), store.timestamp(hi)
    nagios_from = t0 - pd.Timedelta(minutes=web_service.NAGIOS_EVERY_MIN)
    for sub, since in (("nagios", nagios_from), ("facility", t0)):
        files = sorted((config.processed_dir() / sub).glob("*.parquet"))
        df = pd.concat([pd.read_parquet(f) for f in files])
        times = df["timestamp"] if "timestamp" in df.columns else df.index
        df[(times >= since) & (times < t1)].to_parquet(folder / sub / "window.parquet")

    (folder / "model" / "drift_reference.json").write_text(json.dumps(drift_reference(src)))
    info = {"start": t0.isoformat(), "stop": t1.isoformat(), "start_minute": int(lo),
            "stop_minute": int(hi), "pred_start_minute": int(lo), "built_from_commit": commit(),
            "suggested_clock": "2022-02-25T03:00"}
    (folder / PACK_FILE).write_text(json.dumps(info, indent=2))

    zip_path = out / f"{name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(out))
    return zip_path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--start", default=START, help="first day (UTC)")
    ap.add_argument("--stop", default=STOP, help="day after the last day (UTC)")
    ap.add_argument("--out", type=Path, default=config.REPO_ROOT / "demo",
                    help="folder for the pack and its zip")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    path = build(args.start, args.stop, args.out)
    print(f"{path}  {path.stat().st_size / 1e6:,.0f} MB")


if __name__ == "__main__":
    main()
