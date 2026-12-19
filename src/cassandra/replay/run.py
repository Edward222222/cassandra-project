"""Replay the rule layer: tune its thresholds on the tuning days, then run the test period (#11).

1. Tuning days (1-10 January 2022): replay a small grid of settings (how long a warning
   must last; the job-start risk that triggers a hold). The chosen setting acts before the
   most threshold events while making at most 2% of job starts wait.
2. Test period (11 January to 31 March 2022): replay once with the chosen setting, and
   keep every decision (with its reason) for the dashboard.

The warning threshold (0.35) and the job-start classifier come from earlier work; nothing
is tuned on the test period. Results go to ``reports/replay.md``, ``.json`` and ``.png``;
the test period's decisions to ``<processed>/replay/test_decisions.jsonl``.

Usage:  python -m cassandra.replay.run
"""
from __future__ import annotations

import json
from dataclasses import replace

import numpy as np

from cassandra import config
from cassandra.data.store import GridStore
from cassandra.ml.train_forecasters import git_commit
from cassandra.replay import inputs, measure
from cassandra.replay.engine import run as replay
from cassandra.rules.limits import Limits
from cassandra.rules.log import DecisionLog

GRID = {"persist_min": (1, 2, 3), "job_start_threshold": (0.2, 0.3, 0.4, 0.5)}
MAX_WAITED_SHARE = 0.02
REPORTS = config.REPO_ROOT / "reports"


def period(store, name: str, limits: Limits) -> tuple[dict, object]:
    start, stop = inputs.window(store, name)
    temp = store.window(config.TARGET, start, stop)
    prob = inputs.warning_probs(store, name)
    starts = inputs.job_starts(store, name)
    days = (stop - start) / 1440
    rep = replay(limits, start, temp, prob, starts)
    out = {"limits": limits.to_dict(),
           **measure.summary(rep, temp, prob, days),
           "delay": measure.job_delay(rep, len(starts), days, stop)}
    return out, rep


def choose(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["delay"]["jobs_waited_share"] <= MAX_WAITED_SHARE] or rows
    return max(ok, key=lambda r: (r["events_with_action_share"],
                                  -r["delay"]["node_hours_held"]))


def main() -> None:
    store = GridStore()
    base = Limits()
    tune = []
    for persist in GRID["persist_min"]:
        for js in GRID["job_start_threshold"]:
            row, _ = period(store, "tune", replace(base, persist_min=persist,
                                                   job_start_threshold=js))
            tune.append(row)
            print(f"tune persist={persist} job_start={js}: "
                  f"{row['events_with_action_share']:.1%} events acted on, "
                  f"{row['delay']['jobs_waited_share']:.2%} jobs waited", flush=True)
    chosen = Limits.from_dict(choose(tune)["limits"])
    test, rep = period(store, "test", chosen)
    log_path = inputs.cache_dir() / "test_decisions.jsonl"
    log_path.unlink(missing_ok=True)
    log = DecisionLog(log_path)
    for d in rep.decisions:
        log.add([d], chosen, when=str(store.start + np.timedelta64(int(d.minute), "m")))
    examples = {}
    for r in log.records:
        examples.setdefault(f"{r['action']} ({r['trigger']})", r)
    res = {"commit": git_commit(), "max_waited_share": MAX_WAITED_SHARE, "tune": tune,
           "chosen": chosen.to_dict(), "test": test,
           "examples": {k: {x: v[x] for x in ("time", "action", "node", "rack", "trigger",
                                               "reason")} for k, v in examples.items()}}
    (REPORTS / "replay.json").write_text(json.dumps(res, indent=2) + "\n")
    (REPORTS / "replay.md").write_text(markdown(res))
    chart(res, REPORTS / "replay.png")
    print((REPORTS / "replay.md").read_text())


def pct(x):
    return f"{x * 100:.1f}%"


def markdown(r: dict) -> str:
    t = r["test"]
    a = t["actions_per_day"]
    d = t["delay"]
    c = r["chosen"]
    lines = [
        "# Replaying the rule layer",
        "",
        f"Code at commit {r['commit']}. Models trained only on data before each period; "
        "nothing tuned on the test period.",
        "",
        "## Tuning days (1-10 January 2022)",
        "",
        "| Warning must last (min) | Job-start risk to hold | Events acted on before | "
        "Jobs that waited | Node time held | Holds that saw 75 C |",
        "|---|---|---|---|---|---|",
    ]
    for row in r["tune"]:
        lim = row["limits"]
        mark = " (chosen)" if lim == c else ""
        lines.append(f"| {lim['persist_min']} | {lim['job_start_threshold']:.1f}{mark} | "
                     f"{pct(row['events_with_action_share'])} | "
                     f"{pct(row['delay']['jobs_waited_share'])} | "
                     f"{pct(row['delay']['node_hours_held_share'])} | "
                     f"{pct(row['holds_where_node_reached_75_share'])} |")
    lines += ["", f"Chosen: the most events acted on with at most "
              f"{pct(r['max_waited_share'])} of job starts waiting.", "",
              "![Tuning grid](replay.png)", "",
              "## Test period (11 January to 31 March 2022)", "",
              f"{t['events']:,} threshold events over {t['days']:.0f} days.", "",
              "| Measure | Value |", "|---|---|",
              f"| Holds per day | {a['hold node']:.0f} |",
              f"| Cooling requests per day | {a['request cooling']:.1f} |",
              f"| Flags per day | {a['flag']:.1f} |",
              f"| Events with the node held, or a hold or cooling request in the 15 min before | "
              f"{pct(t['events_with_action_share'])} |",
              f"| Events only flagged | {t['events_flagged_only']:,} |",
              f"| Events warned (for comparison) | {pct(t['events_warned_share'])} |",
              f"| Holds where the node reached 75 C during the hold | "
              f"{pct(t['holds_where_node_reached_75_share'])} |",
              f"| Job starts | {d['job_starts']:,} |",
              f"| Jobs that would have waited | {d['jobs_waited']:,} "
              f"({pct(d['jobs_waited_share'])}) |",
              f"| Wait per delayed job, mean / median (min) | {d['wait_mean_min']:.1f} / "
              f"{d['wait_median_min']:.0f} |",
              f"| Node time held | {d['node_hours_held']:,.0f} node-hours "
              f"({pct(d['node_hours_held_share'])} of the machine) |",
              "", "Triggers: " + ", ".join(f"{k} {v:,}" for k, v in t["triggers"].items()) + ".",
              "", "Job waits are an upper bound: a real scheduler could start a held job on "
              "another free node. The effect of an action on later temperatures cannot be "
              "seen in historical data.", "", "## Example decisions", ""]
    for k, e in r["examples"].items():
        lines.append(f"- **{k}**, {e['time']}, node {e['node']}, rack {e['rack']}: "
                     f"{e['reason']}")
    lines.append("")
    return "\n".join(lines)


def chart(r: dict, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6.5, 4.4))
    colours = {1: "#2a6f97", 2: "#e07a1f", 3: "#5a9e4b"}
    for row in r["tune"]:
        lim = row["limits"]
        xy = (row["delay"]["jobs_waited_share"] * 100, row["events_with_action_share"] * 100)
        ax.scatter(*xy,
                   color=colours[lim["persist_min"]], s=40,
                   edgecolor="black" if lim == r["chosen"] else "none", linewidth=1.5)
        ax.annotate(f"{lim['job_start_threshold']:.1f}", xy,
                    textcoords="offset points", xytext=(4, 3), fontsize=7)
    for p, colour in colours.items():
        ax.scatter([], [], color=colour, label=f"warning lasts {p} min")
    ax.axvline(r["max_waited_share"] * 100, color="#bbbbbb", ls=":")
    ax.set_xlabel("Job starts that would have waited (%)")
    ax.set_ylabel("Threshold events acted on beforehand (%)")
    ax.set_title("Rule settings on the tuning days (labels: job-start risk to hold)")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
