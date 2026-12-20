"""Replay and its measures on a tiny made-up machine."""
import numpy as np
import pandas as pd

from cassandra.replay import measure
from cassandra.replay.engine import run
from cassandra.rules.limits import Limits

N = 980


def test_hold_makes_a_later_job_wait_and_an_event_counts_as_acted_on():
    T = 60
    temp = np.full((N, T), 50.0, np.float32)
    prob = np.zeros((N, T), np.float32)
    prob[5, 10:14] = 0.9               # warning lasts from minute 10
    temp[5, 20:] = 76                  # crossing at minute 20
    starts = pd.DataFrame({"node": [5, 7], "minute": [1015, 1030],
                           "risk": [0.0, 0.0], "qos": [np.nan, np.nan]})
    rep = run(Limits(persist_min=2, hold_min=20), 1000, temp, prob, starts)
    assert [(d.node, d.minute, d.until) for d in rep.decisions] == [(5, 1011, 1031)]
    assert rep.waits == [{"node": 5, "minute": 1015, "wait_min": 16}]
    s = measure.summary(rep, temp, prob, T / 1440)
    assert s["events"] == 1 and s["events_with_action"] == 1 and s["events_warned"] == 1
    assert s["holds_where_node_reached_75"] == 1
    d = measure.job_delay(rep, 2, T / 1440, 1000 + T)
    assert d["jobs_waited"] == 1 and d["jobs_waited_share"] == 0.5 and d["wait_mean_min"] == 16


def test_risky_job_start_waits_for_its_own_hold():
    temp = np.full((N, 5), 50.0, np.float32)
    prob = np.zeros((N, 5), np.float32)
    starts = pd.DataFrame({"node": [9], "minute": [2], "risk": [0.8], "qos": [1.0]})
    rep = run(Limits(job_start_threshold=0.3, hold_min=20), 0, temp, prob, starts)
    assert rep.waits == [{"node": 9, "minute": 2, "wait_min": 20}]


def test_event_during_an_older_hold_counts_as_acted_on():
    from cassandra.replay.engine import Replay
    from cassandra.rules.engine import Action, Decision

    temp = np.full((N, 60), 50.0, np.float32)
    temp[3, 40:] = 76                                  # crossing at 40
    rep = Replay(Limits(), 0, decisions=[Decision(20, Action.HOLD, 3, 0, "warning", "", 45)])
    s = measure.summary(rep, temp, np.zeros_like(temp), 60 / 1440)
    assert s["events_with_action"] == 1                # hold began 20 min before, still on
