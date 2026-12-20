# Replaying the rule layer

Code at commit 441c75b. Models trained only on data before each period; nothing tuned on the test period.

## Tuning days (1-10 January 2022)

| Warning must last (min) | Job-start risk to hold | Events acted on before | Jobs that waited | Node time held | Holds that saw 75 C |
|---|---|---|---|---|---|
| 1 | 0.2 (chosen) | 40.6% | 0.8% | 0.2% | 45.9% |
| 1 | 0.3 | 40.5% | 0.7% | 0.2% | 47.4% |
| 1 | 0.4 | 40.4% | 0.6% | 0.2% | 48.0% |
| 1 | 0.5 | 40.3% | 0.5% | 0.2% | 48.9% |
| 2 | 0.2 | 36.6% | 0.7% | 0.2% | 50.0% |
| 2 | 0.3 | 36.5% | 0.6% | 0.2% | 52.1% |
| 2 | 0.4 | 36.1% | 0.5% | 0.1% | 53.3% |
| 2 | 0.5 | 35.8% | 0.4% | 0.1% | 55.1% |
| 3 | 0.2 | 32.8% | 0.7% | 0.1% | 51.5% |
| 3 | 0.3 | 32.7% | 0.6% | 0.1% | 53.9% |
| 3 | 0.4 | 31.8% | 0.5% | 0.1% | 55.2% |
| 3 | 0.5 | 31.2% | 0.4% | 0.1% | 57.5% |

Chosen: the most events acted on with at most 2.0% of job starts waiting.

![Tuning grid](replay.png)

## Test period (11 January to 31 March 2022)

15,114 threshold events over 80 days.

| Measure | Value |
|---|---|
| Holds per day | 205 |
| Cooling requests per day | 24.3 |
| Flags per day | 133.9 |
| Events with the node held, or a hold or cooling request in the 15 min before | 45.8% |
| Events only flagged | 1,699 |
| Events warned (for comparison) | 88.2% |
| Holds where the node reached 75 C during the hold | 51.3% |
| Job starts | 832,421 |
| Jobs that would have waited | 8,222 (1.0%) |
| Wait per delayed job, mean / median (min) | 15.6 / 20 |
| Node time held | 5,472 node-hours (0.3% of the machine) |

Triggers: warning 21,695, job start 7,058, warning and job start 322.

Job waits are an upper bound: a real scheduler could start a held job on another free node. The effect of an action on later temperatures cannot be seen in historical data.

## Example decisions

- **hold node (warning)**, 2022-01-11 00:30:00+00:00, node 76, rack 3: warning probability 0.98 for 1 minutes; node held for 20 minutes
- **flag (warning)**, 2022-01-11 00:58:00+00:00, node 165, rack 8: warning probability 0.56 for 1 minutes; not held: acted on recently (cool-down for another 4 min)
- **hold node (job start)**, 2022-01-11 04:40:00+00:00, node 869, rack 43: job-start risk 0.39; node held for 20 minutes
- **flag (job start)**, 2022-01-11 10:18:00+00:00, node 165, rack 8: job-start risk 0.95; not held: acted on recently (cool-down for another 9 min)
- **request cooling (warning)**, 2022-01-12 00:02:00+00:00, node None, rack 19: warning probability 0.44 for 1 minutes on node 381; 3 nodes in rack 19 are warning
- **flag (warning and job start)**, 2022-01-12 15:57:00+00:00, node 449, rack 22: warning probability 0.64 for 1 minutes; job-start risk 0.34; not held: acted on recently (cool-down for another 7 min)
- **request cooling (job start)**, 2022-01-14 15:28:00+00:00, node None, rack 10: job-start risk 0.29 on node 217; 3 nodes in rack 10 are warning
- **hold node (warning and job start)**, 2022-01-29 16:58:00+00:00, node 777, rack 38: warning probability 0.41 for 1 minutes; job-start risk 0.44; node held for 20 minutes
- **request cooling (warning and job start)**, 2022-02-15 23:18:00+00:00, node None, rack 37: warning probability 0.36 for 1 minutes; job-start risk 0.67 on node 754; 3 nodes in rack 37 are warning
