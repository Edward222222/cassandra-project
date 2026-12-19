"""Tests for each rule in the rule layer (#52)."""
import json

import numpy as np
import pytest

from cassandra import config
from cassandra.rules import checks
from cassandra.rules.engine import Action, JobStart, RuleEngine
from cassandra.rules.limits import Limits
from cassandra.rules.log import DecisionLog

N = config.N_NODES


def quiet(temp=50.0):
    return np.full(N, temp, np.float32), np.zeros(N, np.float32)


# --- limits (#47) -----------------------------------------------------------------------

def test_default_limits_are_valid_and_round_trip():
    lim = Limits(protected_qos=frozenset({3}))
    assert Limits.from_dict(lim.to_dict()) == lim
    assert json.dumps(lim.to_dict())  # storable as plain JSON


@pytest.mark.parametrize("bad", [
    {"warn_threshold": 1.5}, {"hold_min": 40, "max_hold_min": 30}, {"max_hold_min": 500},
    {"max_held_share": 0.5}, {"persist_min": 0}, {"rack_alarm_nodes": 1},
    {"max_holds_per_hour": -1},
])
def test_unsafe_limits_are_refused(bad):
    with pytest.raises(ValueError):
        Limits(**bad)


def test_unknown_limit_is_refused():
    with pytest.raises(ValueError, match="unknown"):
        Limits.from_dict({"hold_forever": True})


# --- eligibility (#48) ------------------------------------------------------------------

def test_each_eligibility_check():
    lim = Limits(protected_qos=frozenset({7}), max_holds_per_hour=2, max_held_share=0.01)
    s = checks.State(held_until={1: 50}, node_cooldown={2: 50})
    assert not checks.not_already_held(1, 40, s)[0] and checks.not_already_held(1, 50, s)[0]
    assert not checks.not_cooling_down(2, 40, s)[0] and checks.not_cooling_down(2, 60, s)[0]
    assert not checks.job_not_protected(7, lim)[0] and checks.job_not_protected(3, lim)[0]
    assert checks.job_not_protected(None, lim)[0]
    s.hold_starts.extend([0, 30])
    assert not checks.within_hold_budget(40, s, lim)[0]   # 2 holds in the last hour
    assert checks.within_hold_budget(61, s, lim)[0]       # the first has dropped out
    s.held_until = {n: 100 for n in range(9)}             # 1% of 980 = 9 nodes
    assert not checks.within_held_share(40, s, lim, N)[0]


# --- hotspot (#49) ----------------------------------------------------------------------

def test_rack_is_the_problem_when_several_nodes_warn_or_the_rack_is_hot():
    lim = Limits()
    temp, _ = quiet()
    assert not checks.rack_is_the_problem(5, temp, {5}, lim)[0]
    assert checks.rack_is_the_problem(5, temp, {5, 6, 7}, lim)[0]   # 3 warning in rack 0
    assert not checks.rack_is_the_problem(5, temp, {5, 25, 45}, lim)[0]  # different racks
    temp[0:20] = 72
    assert checks.rack_is_the_problem(5, temp, {5}, lim)[0]          # rest of rack is hot


# --- deciding (#50) ---------------------------------------------------------------------

def test_a_lasting_warning_holds_the_node_once():
    eng = RuleEngine(Limits(persist_min=2, hold_min=20))
    temp, prob = quiet()
    prob[5] = 0.9
    assert eng.step(0, temp, prob) == []                    # one minute is not enough
    d = eng.step(1, temp, prob)
    assert [(x.action, x.node, x.until) for x in d] == [(Action.HOLD, 5, 21)]
    assert eng.step(2, temp, prob) == []                    # same episode: no repeat
    assert "warning probability 0.90" in d[0].reason


def test_flicker_does_not_act():
    eng = RuleEngine(Limits(persist_min=2))
    temp, prob = quiet()
    for m in range(10):
        prob[5] = 0.9 if m % 2 == 0 else 0.1
        assert eng.step(m, temp, prob) == []


def test_risky_job_start_holds_the_node_and_safe_one_does_not():
    eng = RuleEngine(Limits(job_start_threshold=0.3))
    temp, prob = quiet()
    d = eng.step(0, temp, prob, [JobStart(8, 0.5, qos=1), JobStart(9, 0.1, qos=1)])
    assert [(x.action, x.node, x.trigger) for x in d] == [(Action.HOLD, 8, "job start")]


def test_protected_job_is_flagged_not_held():
    eng = RuleEngine(Limits(protected_qos=frozenset({4})))
    temp, prob = quiet()
    d = eng.step(0, temp, prob, [JobStart(8, 0.9, qos=4)])
    assert d[0].action == Action.FLAG and "QoS 4 is protected" in d[0].reason
    assert 8 not in eng.state.held_until


def test_hold_budget_is_enforced():
    eng = RuleEngine(Limits(max_holds_per_hour=2, job_start_threshold=0.3))
    temp, prob = quiet()
    acts = [eng.step(m, temp, prob, [JobStart(100 + m * 20, 0.9)])[0].action for m in range(4)]
    assert acts == [Action.HOLD, Action.HOLD, Action.FLAG, Action.FLAG]
    assert eng.step(61, temp, prob, [JobStart(400, 0.9)])[0].action == Action.HOLD


def test_rack_problem_requests_cooling_once_per_rack():
    eng = RuleEngine(Limits(persist_min=1, rack_alarm_nodes=3))
    temp, prob = quiet()
    prob[[20, 21, 22]] = 0.9                                 # three nodes in rack 1
    d = eng.step(0, temp, prob)
    assert [(x.action, x.rack) for x in d] == [(Action.COOL, 1)]
    assert eng.state.held_until == {}


def test_held_node_is_left_alone_and_new_limits_apply_next_minute():
    eng = RuleEngine(Limits(job_start_threshold=0.3))
    temp, prob = quiet()
    eng.step(0, temp, prob, [JobStart(8, 0.9)])
    assert eng.step(5, temp, prob, [JobStart(8, 0.9)]) == []  # still held
    eng.set_limits(Limits(job_start_threshold=0.95))
    assert eng.step(6, temp, prob, [JobStart(30, 0.9)]) == []  # below the new threshold


# --- log (#51) --------------------------------------------------------------------------

def test_every_decision_is_logged_with_its_checks(tmp_path):
    lim = Limits(protected_qos=frozenset({4}))
    eng = RuleEngine(lim)
    temp, prob = quiet()
    log = DecisionLog(tmp_path / "decisions.jsonl")
    log.add(eng.step(0, temp, prob, [JobStart(8, 0.9, qos=4), JobStart(9, 0.9, qos=1)]), lim,
            when="2022-01-11T00:00Z")
    rows = DecisionLog.read(tmp_path / "decisions.jsonl")
    assert [r["action"] for r in rows] == ["flag", "hold node"]
    assert rows[0]["checks"]["job may wait"] == {"passed": False, "detail": "QoS 4 is protected"}
    assert rows[1]["limits"]["protected_qos"] == [4] and rows[1]["time"] == "2022-01-11T00:00Z"
