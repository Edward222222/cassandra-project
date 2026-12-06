# Job table summary

1,532,821 jobs submitted September 2021 to March 2022 (932 distinct users, pseudonymised).

| Submitted | Jobs | Ran on nodes | Median wait (min) | 90th percentile wait (min) |
|---|---|---|---|---|
| 2021-09 | 95,653 | 88.3% | 13 | 2792 |
| 2021-10 | 112,272 | 85.5% | 17 | 1747 |
| 2021-11 | 196,938 | 82.1% | 1159 | 3458 |
| 2021-12 | 117,537 | 85.7% | 66 | 5865 |
| 2022-01 | 290,378 | 90.3% | 3 | 1916 |
| 2022-02 | 359,379 | 85.4% | 200 | 575 |
| 2022-03 | 359,666 | 90.3% | 372 | 2216 |
| before 2021-09 | 998 | 90.0% | 36088 | 258278 |

Jobs submitted before September 2021 appear because they ran during the period; a few
were held in the queue for months, which is why their waits are so long.

## Alignment check (100 random nodes, whole period)

Nodes ran a job in 81.4% of node-minutes.

| | While running a job | While idle |
|---|---|---|
| Mean node power (W) | 690 | 505 |
| Mean GPU 0 temperature (C) | 44.1 | 38.0 |

Nodes draw more power and run hotter while the job table says a job is on them,
so job times and node numbers line up with the sensor data.
