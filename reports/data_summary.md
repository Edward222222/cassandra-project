# Dataset summary

One-minute grids built from M100 ExaData (980 nodes). Coverage = share of node-minutes
with at least one reading. Hot = GPU 0 at or above 75 C. Events = threshold crossings after 10 quiet minutes (what today's alert would fire on).

| Month | Split | GPU temp coverage | Lowest metric coverage | Hot minutes | Nodes reaching 75 C | Threshold events |
|---|---|---|---|---|---|---|
| 2021-09 | train | 49.7% | p0_core0_temp 27.0% | 0.07% | 201 | 2,200 |
| 2021-10 | train | 73.9% | p0_core0_temp 38.3% | 0.31% | 251 | 3,220 |
| 2021-11 | train | 99.2% | p0_core0_temp 39.8% | 0.42% | 353 | 6,079 |
| 2021-12 | train | 99.8% | p0_core0_temp 40.1% | 1.57% | 416 | 5,000 |
| 2022-01 | tuning + test | 99.8% | p0_core0_temp 40.1% | 1.24% | 385 | 3,950 |
| 2022-02 | test | 99.9% | p0_core0_temp 40.2% | 2.22% | 510 | 4,628 |
| 2022-03 | test | 99.8% | p0_core0_temp 40.1% | 0.99% | 414 | 7,936 |
