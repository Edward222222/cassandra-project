"""Node health from Nagios, reduced to what the dashboard shows (#57).

Nagios checks every host every 15 minutes (ping, ssh, GPFS, InfiniBand, GPU memory, BMC
events and more): each check is OK (0) or critical (2), and every row says whether the node
is drained, that is taken out of the scheduler by the operators. A month is about 43
million rows, almost all OK, so this keeps only the rows that matter for compute nodes 0-979:
a node drained, or a check that is not OK. The result is a small table per month.

Usage:  python -m cassandra.data.nagios
Output: <processed>/nagios/<YY-MM>.parquet with timestamp, node, check, value, drained
"""
from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from cassandra import config

COLUMNS = ["timestamp", "value", "description", "host_group", "nagiosdrained", "node"]


def source(month: str):
    folder = config.raw_dir() / f"year_month={month}" / "plugin=nagios_pub"
    return folder / "metric=state" / "a_0.parquet"


def out_dir():
    return config.processed_dir() / "nagios"


def reduce_month(month: str) -> pd.DataFrame:
    keep = []
    pf = pq.ParquetFile(source(month))
    for batch in pf.iter_batches(batch_size=500_000, columns=COLUMNS):
        t = pa.Table.from_batches([batch])
        compute = pc.match_substring(t["host_group"], "compute")
        notable = pc.or_(pc.equal(t["nagiosdrained"], "1"), pc.not_equal(t["value"], 0))
        t = t.filter(pc.and_(compute, notable))
        if t.num_rows:
            keep.append(t.select(["timestamp", "node", "description", "value", "nagiosdrained"]))
    if not keep:
        return pd.DataFrame(columns=["timestamp", "node", "check", "value", "drained"])
    df = pa.concat_tables(keep).to_pandas()
    df["node"] = pd.to_numeric(df["node"], errors="coerce")
    df = df[df["node"].between(0, config.N_NODES - 1)]
    return pd.DataFrame({"timestamp": df["timestamp"], "node": df["node"].astype("int16"),
                         "check": df["description"].astype("category"),
                         "value": df["value"].astype("int8"),
                         "drained": (df["nagiosdrained"] == "1").astype(bool)})


def main() -> None:
    out_dir().mkdir(parents=True, exist_ok=True)
    for month in config.MONTHS:
        if not source(month).exists():
            print(month, "no Nagios data")
            continue
        df = reduce_month(month)
        df.to_parquet(out_dir() / f"{month}.parquet", index=False)
        print(month, f"{len(df):,} rows kept, {df['node'].nunique()} nodes,",
              f"{df.loc[df['drained'], 'node'].nunique()} ever drained", flush=True)


if __name__ == "__main__":
    main()
