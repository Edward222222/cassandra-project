"""Facility (#132): the one-minute reduction of the facility plugins, and the Facility view."""
import numpy as np
import pandas as pd
import pytest

from cassandra.data import facility
from tests.test_web_service import make


def write(root, month, plugin, metric, df):
    folder = root / f"year_month={month}" / f"plugin={plugin}" / f"metric={metric}"
    folder.mkdir(parents=True)
    df.to_parquet(folder / "a_0.parquet", index=False)


def test_reduce_month_averages_scales_and_keeps_brief_alarms(tmp_path, monkeypatch):
    monkeypatch.setenv("CASSANDRA_RAW", str(tmp_path))
    t0 = pd.Timestamp("2022-02-01", tz="UTC")
    every20s = [t0 + pd.Timedelta(seconds=20 * k) for k in range(6)]          # two minutes
    write(tmp_path, "22-02", "schneider_pub", facility.PLC + "Temp_mandata", pd.DataFrame(
        {"timestamp": every20s * 2, "value": [158, 160, 162, 170, 170, 170] + [1] * 6,
         "panel": ["Q101"] * 6 + ["Q102"] * 6}))
    write(tmp_path, "22-02", "schneider_pub", facility.PLC + "Allarme_presente", pd.DataFrame(
        {"timestamp": every20s, "value": [0, 1, 0, 0, 0, 0], "panel": ["Q101"] * 6}))
    write(tmp_path, "22-02", "logics_pub", "Pue", pd.DataFrame(
        {"timestamp": [t0, t0 + pd.Timedelta(minutes=1)], "value": [1.4, 0.0],
         "panel": "generals", "device": "pue_sala_m"}))
    df = facility.reduce_month("22-02")
    assert len(df) == 28 * 1440
    assert df["Q101.supply_c"].iloc[0] == pytest.approx(16.0)       # tenths of a degree
    assert df["Q101.supply_c"].iloc[1] == pytest.approx(17.0)
    assert df["Q102.supply_c"].iloc[0] == pytest.approx(0.1)        # panels kept apart
    assert df["Q101.alarm"].iloc[0] == 1                             # 20 s alarm still shows
    assert df["power.pue"].iloc[0] == pytest.approx(1.4)
    assert np.isnan(df["power.pue"].iloc[1])                         # meter's 0 means missing
    assert df["cdz1.supply_c"].isna().all()                          # absent metric: empty


def facility_frame(n, **cols):
    df = pd.DataFrame(index=pd.RangeIndex(n, name="minute"))
    for c in [m[4] for m in facility.MEASURES]:
        df[c] = np.float32("nan")
    for c, v in cols.items():
        df[c.replace("__", ".")] = v
    return df


def test_facility_view_reads_latest_values_alarms_and_air_unit_state():
    svc, _ = make(110)
    alarm = np.zeros(200)
    alarm[100:104] = 1                                               # 4-minute alarm, ended
    svc.src.facility = facility_frame(
        200, power__total_kw=1100.0, power__it_kw=880.0, power__chiller_kw=180.0,
        power__air_units_kw=16.0, power__pumps_kw=20.0, power__pue=1.32,
        Q101__supply_c=15.8, Q101__return_c=22.6, Q101__alarm=alarm,
        cdz1__supply_c=16.0, cdz1__return_c=24.6, cdz1__free_cooling=1.0, cdz1__compressor_pct=0.0,
        cdz5__supply_c=24.9, cdz5__return_c=25.4)
    f = svc.facility()
    assert f["power"]["cooling_kw"] == 216.0 and f["power"]["pue"] == 1.32
    assert f["loops"][0]["supply_c"] == 15.8
    states = {u["name"]: u["state"] for u in f["air_units"]}
    assert states["cdz1"] == "free cooling" and states["cdz5"] == "little cooling"
    assert states["cdz2"] == "no reading"
    assert [(a["loop"], a["minutes"], a["end"] is not None) for a in f["alarms"]] == [
        ("Q101", 4, True)]
    assert f["feeds"]["weather"] is None and f["feeds"]["power meters"] == 0
    assert len(f["series"]["times"]) == len(f["series"]["pue"])


def test_facility_view_never_reads_ahead_of_the_clock():
    svc, _ = make(110)
    later = np.full(200, np.nan)
    later[150:] = 99.0
    svc.src.facility = facility_frame(200, power__total_kw=later)
    assert svc.facility()["power"]["total_kw"] is None
