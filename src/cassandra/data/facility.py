"""The machine room around Marconi100, reduced to one-minute averages (#132).

Four ExaMon plugins describe the facility rather than the nodes:
- logics_pub: the room's electricity meters (total, IT, chillers, room air units, pumps,
  services) and the PUE the site computes from them, about once a minute;
- schneider_pub: the PLC of the two liquid cooling loops (panels Q101 and Q102), every 20 s:
  water supply ("mandata") and return ("ritorno") temperatures in tenths of a degree, the
  supply set point, flow ("portata") and alarm flags;
- vertiv_pub: the six room air conditioning units (cdz1-cdz6): supply and return air
  temperature, fan speed, compressor use and whether free cooling is on;
- weather_pub: outdoor temperature and humidity in Bologna every 10 minutes.

Each month becomes one table with a row per minute and one column per measurement, named
``<group>.<measure>``. Values are averaged within the minute; flags take the maximum, so an
alarm raised for 20 seconds still shows.

Usage:  python -m cassandra.data.facility
Output: <processed>/facility/<YY-MM>.parquet
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cassandra import config

PLC = "PLC_PLC_Q101."          # both loops' tags carry this prefix; the panel column says which
LOOPS = ("Q101", "Q102")
CRAC = tuple(f"cdz{k}" for k in range(1, 7))

# (plugin, metric, filter column, filter value, output name, scale, how)
POWER = [("logics_pub", m, "device", dev, f"power.{name}", 1.0, "mean") for m, dev, name in (
    ("Tot", "pue", "total_kw"), ("Tot_ict", "pue", "it_kw"), ("Tot_chiller", "pue", "chiller_kw"),
    ("Tot_cdz", "pue", "air_units_kw"), ("Tot_qpompe", "pue", "pumps_kw"),
    ("Tot_servizi", "pue", "services_kw"), ("Pue", "pue_sala_m", "pue"))]
LOOP = [("schneider_pub", PLC + m, "panel", loop, f"{loop}.{name}", scale, how)
        for loop in LOOPS for m, name, scale, how in (
            ("Temp_mandata", "supply_c", 0.1, "mean"), ("Temp_ritorno", "return_c", 0.1, "mean"),
            ("Set_temperatura", "setpoint_c", 0.1, "mean"), ("Portata_attiva", "flow", 1.0, "mean"),
            ("Allarme_presente", "alarm", 1.0, "max"),
            ("Alm_max_t_mandata", "alarm_supply_high", 1.0, "max"),
            ("Alm_max_t_ritorno", "alarm_return_high", 1.0, "max"),
            ("Alm_min_portata", "alarm_flow_low", 1.0, "max"))]
AIR = [("vertiv_pub", m, "device", unit, f"{unit}.{name}", 1.0, how)
       for unit in CRAC for m, name, how in (
           ("Supply_Air_Temperature", "supply_c", "mean"),
           ("Return_Air_Temperature", "return_c", "mean"), ("Fan_Speed", "fan_pct", "mean"),
           ("Compressor_Utilization", "compressor_pct", "mean"),
           ("Free_Cooling_Status", "free_cooling", "max"))]
WEATHER = [("weather_pub", m, None, None, f"outdoor.{name}", 1.0, "mean")
           for m, name in (("temp", "temp_c"), ("humidity", "humidity_pct"))]
MEASURES = POWER + LOOP + AIR + WEATHER


def source(month: str, plugin: str, metric: str):
    return (config.raw_dir() / f"year_month={month}" / f"plugin={plugin}" / f"metric={metric}"
            / "a_0.parquet")


def out_dir():
    return config.processed_dir() / "facility"


def month_index(month: str) -> pd.DatetimeIndex:
    start = pd.Timestamp(f"20{month}-01", tz="UTC")
    return pd.date_range(start, start + pd.offsets.MonthBegin(1), freq="1min", inclusive="left")


def reduce_month(month: str) -> pd.DataFrame:
    index = month_index(month)
    out = pd.DataFrame(index=index)
    cache: dict = {}
    for plugin, metric, col, val, name, scale, how in MEASURES:
        path = source(month, plugin, metric)
        if not path.exists():
            out[name] = np.float32("nan")
            continue
        if path not in cache:
            cache.clear()               # one metric's table at a time: keeps memory small
            cols = ["timestamp", "value"] + ([col] if col else [])
            cache[path] = pq.read_table(path, columns=cols).to_pandas()
        df = cache[path]
        if col:
            df = df[df[col] == val]
        minute = df["timestamp"].dt.floor("1min")
        s = df["value"].astype("float64").groupby(minute.to_numpy()).agg(how) * scale
        idx = pd.DatetimeIndex(pd.to_datetime(s.index, utc=True))
        s.index = idx
        out[name] = s.reindex(index).astype("float32")
    if "power.pue" in out:              # the meter reports 0 when a reading is missing
        out.loc[out["power.pue"] < 1, "power.pue"] = np.nan
    out.index.name = "timestamp"
    return out


def main() -> None:
    out_dir().mkdir(parents=True, exist_ok=True)
    for month in config.MONTHS:
        df = reduce_month(month)
        df.to_parquet(out_dir() / f"{month}.parquet")
        have = df.notna().mean()
        part = {g: have.filter(regex=r).mean() for g, r in (
            ("power", "^power"), ("loops", "^Q10"), ("air units", "^cdz"), ("weather", "^outdoor"))}
        print(month, f"{len(df):,} minutes,", f"{(have > 0).sum()} of {len(have)} measures;",
              ", ".join(f"{g} {v:.0%}" for g, v in part.items()), flush=True)


if __name__ == "__main__":
    main()
