"""Error analysis on the tuning days: where and when the models go wrong.

Uses the same models and predictions as ``evaluate`` (fitted on 1 October to
31 December 2021, scored on every node-minute of 1-10 January 2022) and asks four
questions, to decide which experiments in #95 are worth running:

1. Repeat alarms: how many classifier alarms are the same node again, and how many
   would an operator see if repeats within a cool-down were not raised again?
2. Missed events: what do the threshold events the classifier did not warn about
   have in common (a job starting, a sudden power jump, a missing reading)?
3. False alarms: how close did the node come to 75 C?
4. Forecast errors: how does the gradient-boosting forecast's error vary with
   temperature, power change, job age, time of day and node?

The test period is not touched. Results go to ``reports/error_analysis.md``,
``reports/error_analysis.json`` and ``reports/error_analysis.png``.

Usage:  python -m cassandra.ml.error_analysis
"""
from __future__ import annotations

import json
import warnings

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.data.summary import QUIET_MIN, alert_starts
from cassandra.ml.evaluate import fit_models, predict_block
from cassandra.ml.features import IDLE, FeatureBuilder, load_job_age
from cassandra.ml.forecasters import SEED
from cassandra.ml.split import LOOKBACK_MIN, periods
from cassandra.ml.train_forecasters import git_commit

H = 15                       # the horizon the rule layer will act on
COOLDOWNS_MIN = (0, 10, 30, 60)
HOVER_MIN = 60               # "hovering": the node was at 75 C within the last hour
REPORTS = config.REPO_ROOT / "reports"

TEMP_BINS = ((-np.inf, 40, "below 40 C"), (40, 50, "40-50 C"), (50, 60, "50-60 C"),
             (60, 70, "60-70 C"), (70, np.inf, "70 C and above"))
POWER_BINS = ((0, 50, "under 50 W"), (50, 200, "50-200 W"), (200, 500, "200-500 W"),
              (500, np.inf, "500 W or more"))
AGE_BINS = ((-1, 15, "started in the last 15 min"), (15, 60, "15-60 min"),
            (60, 240, "1-4 hours"), (240, np.inf, "over 4 hours"))


def alarm_episodes(warn: np.ndarray, cooldown: int) -> np.ndarray:
    """Alarm starts, counting a new alarm only after ``cooldown`` minutes without a warning.

    ``cooldown`` 0 counts every start of a run of warnings, as ``warning_scores`` does.
    """
    return alert_starts(np.asarray(warn, dtype=bool), max(cooldown, 1))


def reaches_hot(hot: np.ndarray, nodes, minutes, horizon: int) -> np.ndarray:
    """True where the node is at 75 C at some minute in (t, t + horizon]."""
    out = np.zeros(len(nodes), dtype=bool)
    for k in range(1, horizon + 1):
        ok = minutes + k < hot.shape[1]
        out[ok] |= hot[nodes[ok], minutes[ok] + k]
    return out


def event_outcomes(warn, temp, horizon: int, quiet: int = QUIET_MIN):
    """Threshold events with whether each was warned in time and how early.

    Same definitions as ``metrics.warning_scores``: events are crossings after
    ``quiet`` minutes below 75 C with a full ``horizon`` before them in the block;
    warnings while already hot do not count.
    """
    hot = np.nan_to_num(temp, nan=-np.inf) >= config.THRESHOLD_C
    warn = np.asarray(warn, dtype=bool) & ~hot
    starts = alert_starts(hot, quiet)
    starts[:, :horizon] = False
    en, ec = np.nonzero(starts)
    before = np.stack([warn[en, ec - k] for k in range(1, horizon + 1)]) if len(en) else \
        np.zeros((horizon, 0), dtype=bool)
    warned = before.any(axis=0)
    lead = np.where(warned, horizon - np.argmax(before[::-1], axis=0), 0)
    return en, ec, warned, lead


def binned_error(err: np.ndarray, values: np.ndarray, bins) -> list[dict]:
    """Mean absolute error and share of samples for each (low, high, label) bin of ``values``."""
    rows = []
    for lo, hi, label in bins:
        sel = (values >= lo) & (values < hi)
        rows.append({"bin": label, "share": float(sel.mean()),
                     "error_c": float(err[sel].mean()) if sel.any() else float("nan")})
    return rows


def analyse() -> dict:
    store = GridStore()
    job_age = load_job_age(store)
    builder = FeatureBuilder(store, job_age)
    p = periods(store)
    models = fit_models(store, builder, p)
    start, stop = p["tune"].start + LOOKBACK_MIN, p["tune"].stop
    preds = predict_block(store, builder, models, start, stop)

    back = H  # look-back columns kept in front of the block for "15 minutes before"
    temp_x = store.window(config.TARGET, start - back, stop)
    power_x = store.window("total_power", start - back, stop)
    age_x = np.asarray(job_age[:, start - back:stop])
    temp = temp_x[:, back:]
    hot = np.nan_to_num(temp, nan=-np.inf) >= config.THRESHOLD_C
    days = temp.shape[1] / 1440
    threshold = models["warn", H][2]
    prob = preds["warn", H]
    warn = np.isfinite(temp) & (np.nan_to_num(prob) >= threshold)
    res = {"period": "tune (1-10 January 2022)", "commit": git_commit(), "seed": SEED,
           "horizon_min": H, "threshold": threshold}

    # 1. Repeat alarms
    recent_hot = np.zeros_like(hot)
    for k in range(1, HOVER_MIN + 1):
        recent_hot[:, k:] |= hot[:, :-k]
    rows = []
    for cd in COOLDOWNS_MIN:
        ep = alarm_episodes(warn & ~hot, cd)
        ep[:, temp.shape[1] - H:] = False  # too near the end to check
        n, m = np.nonzero(ep)
        right = reaches_hot(hot, n, m, H)
        rows.append({"cooldown_min": cd, "alarms": int(len(n)),
                     "alarms_per_day": len(n) / days, "right_share": float(right.mean()),
                     "false_per_day": float((~right).sum() / days),
                     "hovering_share": float(recent_hot[n, m].mean())})
    res["repeat_alarms"] = rows

    # 2. Missed events
    en, ec, warned, lead = event_outcomes(warn, temp, H)
    x0 = ec + back - H  # column of "15 minutes before the crossing" in the padded blocks
    rise = temp_x[en, ec + back] - temp_x[en, x0]
    jump = power_x[en, ec + back - 1] - power_x[en, x0]
    age_at = age_x[en, ec + back].astype(float)
    started = age_at <= H
    idle_before = age_x[en, x0] == IDLE
    gap = np.zeros(len(en), dtype=bool)
    for k in range(1, H + 1):
        gap |= ~np.isfinite(prob[en, ec - k])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        groups = {}
        for name, sel in (("warned", warned), ("missed", ~warned)):
            groups[name] = {
                "events": int(sel.sum()),
                "median_temp_15_before_c": float(np.nanmedian(temp_x[en[sel], x0[sel]])),
                "median_rise_c": float(np.nanmedian(rise[sel])),
                "median_power_jump_w": float(np.nanmedian(jump[sel])),
                "job_started_in_last_15_min": float(started[sel].mean()),
                "idle_15_min_before": float(idle_before[sel].mean()),
                "reading_missing": float(gap[sel].mean()),
            }
    res["events"] = groups
    nodes_missed = np.bincount(en[~warned], minlength=config.N_NODES)
    res["missed_on_most_affected_10_nodes"] = float(np.sort(nodes_missed)[-10:].sum()
                                                    / max(nodes_missed.sum(), 1))

    # 3. False alarms (every alarm start, as in the evaluation table)
    ep = alarm_episodes(warn & ~hot, 0)
    ep[:, temp.shape[1] - H:] = False
    n, m = np.nonzero(ep)
    right = reaches_hot(hot, n, m, H)
    peak = np.full(len(n), -np.inf)
    for k in range(1, H + 1):
        ok = m + k < temp.shape[1]
        peak[ok] = np.fmax(peak[ok], temp[n[ok], m[ok] + k])
    fn, fp = ~right, peak[~right]
    res["false_alarms"] = {
        "count": int(fn.sum()),
        "peak_73_to_75": float(((fp >= 73) & (fp < 75)).mean()),
        "peak_70_to_73": float(((fp >= 70) & (fp < 73)).mean()),
        "peak_below_70": float((fp < 70).mean()),
        "hovering_share": float(recent_hot[n[fn], m[fn]].mean()),
    }

    # 4. Forecast errors (gradient boosting and persistence, 15 minutes ahead)
    future = np.full_like(temp, np.nan)
    future[:, :-H] = temp[:, H:]
    mask = np.isfinite(temp) & np.isfinite(future)
    change = (future - temp)[mask]
    err_gbm = np.abs(preds["gbm", H][mask] - change)
    err_per = np.abs(change)
    pw = np.abs(power_x[:, back:] - power_x[:, back - 5:-5])[mask]
    age = age_x[:, back:][mask].astype(float)
    t0 = store.timestamp(start)
    hours = ((t0.hour * 60 + t0.minute + np.arange(temp.shape[1])) // 60) % 24
    hour = np.broadcast_to(hours, temp.shape)[mask]
    pieces = {
        "temperature now": (temp[mask], TEMP_BINS),
        "node power change over the last 5 min": (np.nan_to_num(pw, nan=-1), POWER_BINS),
        "job running for": (np.where(age == IDLE, np.inf, age), AGE_BINS),
        "time of day (UTC)": (hour, tuple((h, h + 4, f"{h:02d}-{h + 4:02d}")
                                          for h in range(0, 24, 4))),
    }
    res["forecast_errors"] = {
        name: [{**g, "persistence_error_c": q["error_c"]}
               for g, q in zip(binned_error(err_gbm, v, b), binned_error(err_per, v, b),
                               strict=True)]
        for name, (v, b) in pieces.items()}
    idle = age == IDLE
    res["forecast_errors"]["job running for"].append({
        "bin": "no job (idle)", "share": float(idle.mean()),
        "error_c": float(err_gbm[idle].mean()), "persistence_error_c": float(err_per[idle].mean())})
    node_idx = np.broadcast_to(np.arange(config.N_NODES)[:, None], temp.shape)[mask]
    total = np.bincount(node_idx, err_gbm, config.N_NODES)
    count = np.bincount(node_idx, None, config.N_NODES)
    per_node = total[count > 0] / count[count > 0]
    res["per_node"] = {
        "nodes": int((count > 0).sum()),
        "median_node_error_c": float(np.median(per_node)),
        "worst_10pct_node_error_c": float(np.mean(np.sort(per_node)[-len(per_node) // 10:])),
        "share_of_error_from_worst_10pct_nodes": float(
            np.sort(total)[-config.N_NODES // 10:].sum() / total.sum()),
    }
    return res


def pct(x: float) -> str:
    return "-" if x != x else f"{x * 100:.1f}%"


def markdown(r: dict) -> str:
    rep, ev, fa, pn = r["repeat_alarms"], r["events"], r["false_alarms"], r["per_node"]
    lines = [
        "# Error analysis on the tuning days",
        "",
        "Every node-minute of 1-10 January 2022 (980 nodes), using the models in "
        f"`evaluation_tune.md`: the warning classifier at {r['horizon_min']} minutes ahead "
        f"(p >= {r['threshold']:.2f}) and the gradient-boosting forecast. Seed {r['seed']}, "
        f"code at commit {r['commit']}. The test period is not used.",
        "",
        "![Error analysis charts](error_analysis.png)",
        "",
        "## 1. Repeat alarms",
        "",
        "A cool-down raises a new alarm on a node only after it has gone that many minutes "
        "without a warning. Hovering = the node was at 75 C in the hour before the alarm.",
        "",
        "| Cool-down | Alarms | Alarms per day | Right | False alarms per day | Hovering |",
        "|---|---|---|---|---|---|",
    ]
    for q in rep:
        lines.append(f"| {q['cooldown_min']} min | {q['alarms']:,} | {q['alarms_per_day']:.0f} | "
                     f"{pct(q['right_share'])} | {q['false_per_day']:.0f} | "
                     f"{pct(q['hovering_share'])} |")
    lines += [
        "", "Events warned do not change with a cool-down: the warning stays on, only the "
        "repeated alarm is not raised again.", "",
        "## 2. Missed events", "",
        "| | Warned | Missed |", "|---|---|---|",
        f"| Events | {ev['warned']['events']:,} | {ev['missed']['events']:,} |",
    ]
    for key, label, fmt in (
            ("median_temp_15_before_c", "Median temperature 15 min before (C)", "{:.1f}"),
            ("median_rise_c", "Median rise in those 15 min (C)", "{:.1f}"),
            ("median_power_jump_w", "Median node power jump in those 15 min (W)", "{:.0f}"),
            ("job_started_in_last_15_min", "A job started in those 15 min", None),
            ("idle_15_min_before", "Node idle 15 min before", None),
            ("reading_missing", "A reading missing in those 15 min", None)):
        f = (lambda v: pct(v)) if fmt is None else (lambda v, fmt=fmt: fmt.format(v))
        lines.append(f"| {label} | {f(ev['warned'][key])} | {f(ev['missed'][key])} |")
    lines += [
        "", f"The 10 nodes with the most misses account for "
        f"{pct(r['missed_on_most_affected_10_nodes'])} of all missed events.", "",
        "## 3. False alarms", "",
        f"{fa['count']:,} alarms did not reach 75 C within {r['horizon_min']} minutes. Highest "
        f"temperature they reached: 73-75 C {pct(fa['peak_73_to_75'])}, 70-73 C "
        f"{pct(fa['peak_70_to_73'])}, below 70 C {pct(fa['peak_below_70'])}. "
        f"{pct(fa['hovering_share'])} came on nodes that had been at 75 C in the previous hour.",
        "", "## 4. Forecast errors (gradient boosting, 15 minutes ahead)", ""]
    for name, rows in r["forecast_errors"].items():
        lines += [f"**By {name}**", "",
                  "| | Share of minutes | Error (C) | Persistence error (C) |",
                  "|---|---|---|---|"]
        lines += [f"| {q['bin']} | {pct(q['share'])} | {q['error_c']:.2f} | "
                  f"{q['persistence_error_c']:.2f} |" for q in rows]
        lines.append("")
    lines += [
        f"**By node:** median node error {pn['median_node_error_c']:.2f} C; the worst 10% of "
        f"nodes average {pn['worst_10pct_node_error_c']:.2f} C and account for "
        f"{pct(pn['share_of_error_from_worst_10pct_nodes'])} of all forecast error.", ""]
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(2, 2, figsize=(10, 7.5))
    blue, grey = "#2a6f97", "#9aa5ad"

    rows = r["forecast_errors"]["job running for"]
    x = np.arange(len(rows))
    ax[0, 0].bar(x - 0.2, [q["persistence_error_c"] for q in rows], 0.4, color=grey,
                 label="persistence")
    ax[0, 0].bar(x + 0.2, [q["error_c"] for q in rows], 0.4, color=blue, label="gbm forecast")
    ax[0, 0].set_xticks(x, [q["bin"].replace("started in the last ", "first ") for q in rows],
                        rotation=20, ha="right", fontsize=8)
    ax[0, 0].set_ylabel("Error 15 min ahead (C)")
    ax[0, 0].set_title("Forecast error by job age")
    ax[0, 0].legend(frameon=False, fontsize=8)

    rows = r["forecast_errors"]["node power change over the last 5 min"]
    x = np.arange(len(rows))
    ax[0, 1].bar(x - 0.2, [q["persistence_error_c"] for q in rows], 0.4, color=grey)
    ax[0, 1].bar(x + 0.2, [q["error_c"] for q in rows], 0.4, color=blue)
    ax[0, 1].set_xticks(x, [q["bin"] for q in rows], fontsize=8)
    ax[0, 1].set_title("Forecast error by recent power change")

    rep = r["repeat_alarms"]
    x = np.arange(len(rep))
    ax[1, 0].bar(x, [q["alarms_per_day"] for q in rep], color=blue, label="all alarms")
    ax[1, 0].bar(x, [q["false_per_day"] for q in rep], color="#c1121f", label="false alarms")
    ax[1, 0].set_xticks(x, [f"{q['cooldown_min']} min" for q in rep])
    ax[1, 0].set_xlabel("Cool-down before a repeat alarm")
    ax[1, 0].set_ylabel("Alarms per day (fleet)")
    ax[1, 0].set_title("Alarms an operator would see")
    ax[1, 0].legend(frameon=False, fontsize=8)

    ev = r["events"]
    keys = [("job_started_in_last_15_min", "job started\nin last 15 min"),
            ("idle_15_min_before", "idle 15 min\nbefore"), ("reading_missing", "reading\nmissing")]
    x = np.arange(len(keys))
    ax[1, 1].bar(x - 0.2, [ev["warned"][k] * 100 for k, _ in keys], 0.4, color=blue,
                 label="warned events")
    ax[1, 1].bar(x + 0.2, [ev["missed"][k] * 100 for k, _ in keys], 0.4, color="#c1121f",
                 label="missed events")
    ax[1, 1].set_xticks(x, [lab for _, lab in keys], fontsize=8)
    ax[1, 1].set_ylabel("Share of events (%)")
    ax[1, 1].set_title("What missed events have in common")
    ax[1, 1].legend(frameon=False, fontsize=8)

    for a in ax.flat:
        a.grid(axis="y", alpha=0.3)
        a.spines[["top", "right"]].set_visible(False)
    fig.suptitle("Error analysis on the tuning days (1-10 January 2022)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    r = analyse()
    (REPORTS / "error_analysis.json").write_text(json.dumps(r, indent=2) + "\n")
    (REPORTS / "error_analysis.md").write_text(markdown(r))
    chart(r, REPORTS / "error_analysis.png")
    print((REPORTS / "error_analysis.md").read_text())


if __name__ == "__main__":
    main()
