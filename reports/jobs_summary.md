# Job table summary

1,442,379 jobs submitted October 2021 to March 2022 (884 distinct users, pseudonymised).

| Submitted | Jobs | Ran on nodes | Median wait (min) | 90th percentile wait (min) |
|---|---|---|---|---|
| 2021-10 | 112,272 | 85.5% | 17 | 1747 |
| 2021-11 | 196,938 | 82.1% | 1159 | 3458 |
| 2021-12 | 117,537 | 85.7% | 66 | 5865 |
| 2022-01 | 290,378 | 90.3% | 3 | 1916 |
| 2022-02 | 359,379 | 85.4% | 200 | 575 |
| 2022-03 | 359,666 | 90.3% | 372 | 2216 |
| before 2021-10 | 6,209 | 93.6% | 2796 | 5022 |

Jobs submitted before October 2021 appear because they ran during the period; a few
were held in the queue for months, which is why their waits are so long.

## Alignment check (100 random nodes, whole period)

Nodes ran a job in 85.5% of node-minutes.

| | While running a job | While idle |
|---|---|---|
| Mean node power (W) | 693 | 492 |
| Mean GPU 0 temperature (C) | 44.1 | 37.4 |

Nodes draw more power and run hotter while the job table says a job is on them,
so job times and node numbers line up with the sensor data.
