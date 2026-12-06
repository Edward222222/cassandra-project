# Error analysis on the tuning days

Every node-minute of 1-10 January 2022 (980 nodes), using the models in `evaluation_tune.md`: the warning classifier at 15 minutes ahead (p >= 0.25) and the gradient-boosting forecast. Seed 42, code at commit 3f031ca. The test period is not used.

![Error analysis charts](error_analysis.png)

## 1. Repeat alarms

A cool-down raises a new alarm on a node only after it has gone that many minutes without a warning. Hovering = the node was at 75 C in the hour before the alarm.

| Cool-down | Alarms | Alarms per day | Right | False alarms per day | Hovering |
|---|---|---|---|---|---|
| 0 min | 17,141 | 1718 | 82.6% | 298 | 90.2% |
| 10 min | 4,368 | 438 | 82.6% | 76 | 82.6% |
| 30 min | 1,820 | 182 | 74.3% | 47 | 68.1% |
| 60 min | 1,029 | 103 | 65.0% | 36 | 51.8% |

Events warned do not change with a cool-down: the warning stays on, only the repeated alarm is not raised again.

## 2. Missed events

| | Warned | Missed |
|---|---|---|
| Events | 1,256 | 97 |
| Median temperature 15 min before (C) | 73.0 | 63.5 |
| Median rise in those 15 min (C) | 2.3 | 12.0 |
| Median node power jump in those 15 min (W) | 0 | 33 |
| A job started in those 15 min | 14.4% | 10.3% |
| Node idle 15 min before | 5.1% | 8.2% |
| A reading missing in those 15 min | 0.0% | 0.0% |

The 10 nodes with the most misses account for 54.6% of all missed events.

## 3. False alarms

2,975 alarms did not reach 75 C within 15 minutes. Highest temperature they reached: 73-75 C 76.7%, 70-73 C 11.4%, below 70 C 11.8%. 57.9% came on nodes that had been at 75 C in the previous hour.

## 4. Forecast errors (gradient boosting, 15 minutes ahead)

**By temperature now**

| | Share of minutes | Error (C) | Persistence error (C) |
|---|---|---|---|
| below 40 C | 35.1% | 0.95 | 0.99 |
| 40-50 C | 40.4% | 0.98 | 1.15 |
| 50-60 C | 15.5% | 1.23 | 1.22 |
| 60-70 C | 6.2% | 1.25 | 1.30 |
| 70 C and above | 2.8% | 1.07 | 1.17 |

**By node power change over the last 5 min**

| | Share of minutes | Error (C) | Persistence error (C) |
|---|---|---|---|
| under 50 W | 69.7% | 0.86 | 0.87 |
| 50-200 W | 24.3% | 1.21 | 1.41 |
| 200-500 W | 5.7% | 2.10 | 2.55 |
| 500 W or more | 0.4% | 4.08 | 5.48 |

**By job running for**

| | Share of minutes | Error (C) | Persistence error (C) |
|---|---|---|---|
| started in the last 15 min | 4.4% | 3.00 | 3.11 |
| 15-60 min | 7.0% | 1.48 | 1.44 |
| 1-4 hours | 17.3% | 0.85 | 0.96 |
| over 4 hours | 65.0% | 0.83 | 0.95 |
| no job (idle) | 6.2% | 1.70 | 1.47 |

**By time of day (UTC)**

| | Share of minutes | Error (C) | Persistence error (C) |
|---|---|---|---|
| 00-04 | 16.5% | 0.98 | 1.07 |
| 04-08 | 16.7% | 0.86 | 1.00 |
| 08-12 | 16.7% | 1.11 | 1.17 |
| 12-16 | 16.7% | 1.15 | 1.21 |
| 16-20 | 16.7% | 1.04 | 1.10 |
| 20-24 | 16.6% | 1.03 | 1.13 |

**By node:** median node error 1.02 C; the worst 10% of nodes average 1.51 C and account for 14.6% of all forecast error.
