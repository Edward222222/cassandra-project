"""Telling the kinds of missing data apart (#128)."""
import numpy as np

from cassandra.web import datastate as ds

N = 980


def minute(**gone):
    """One minute of CORE readings; gone maps a sensor to the nodes missing it."""
    out = {m: np.full(N, 50.0) for m in ds.CORE}
    for m, nodes in gone.items():
        out[m][nodes] = np.nan
    return out


def test_feed_down_only_when_most_nodes_are_silent():
    t = np.full(N, 50.0)
    t[:890] = np.nan
    assert ds.feed_down(t)
    t[:850] = 50.0
    assert not ds.feed_down(t)


def test_node_states():
    s = ds.node_states(minute(gpu0_core_temp=[1, 2], total_power=[2], fan0_0=[2], ambient=[2]))
    assert s[0] == ds.OK and s[1] == ds.PARTIAL and s[2] == ds.SILENT


def test_sensor_states_give_the_age_of_the_last_reading():
    h = np.full(1440, 40.0)
    assert ds.sensor_state(h) == {"state": ds.OK, "minutes_since": 0}
    h[-5:] = np.nan
    assert ds.sensor_state(h) == {"state": ds.MISSING, "minutes_since": 5}
    h[:1000] = np.nan
    assert ds.sensor_state(h)["state"] == ds.UNAVAILABLE
    blank = ds.sensor_state(np.full(1440, np.nan))
    assert blank == {"state": ds.UNAVAILABLE, "minutes_since": None}
