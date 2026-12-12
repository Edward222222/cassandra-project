# Cooling change on 29 November 2021

Three versions compared 15 minutes ahead at 75 C on 25 days after the change (17 December to 10 January), in two folds. Same number of samples, settings and seed in each. Seed 42, code at commit b9d707c. The test period is not used.

![Pooled warnings for the three versions](cooling_change.png)

## Warning classifier, pooled

| Version | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| trained from 1 October (now) | 0.25 | 4,220 | 89.2% | 79.0% | 79.5% | 397 |
| trained after the change only | 0.25 | 4,220 | 86.9% | 76.5% | 80.3% | 374 |
| from 1 October + cooling-setup input | 0.30 | 4,220 | 87.4% | 77.0% | 81.2% | 356 |

## Each fold

| Fold | Version | Forecast error (C) | Persistence (C) | Events warned | Alarms right |
|---|---|---|---|---|---|
| late December | trained from 1 October (now) | 1.218 | 1.343 | 87.3% | 78.0% |
| late December | trained after the change only | 1.191 | 1.343 | 84.2% | 80.0% |
| late December | from 1 October + cooling-setup input | 1.212 | 1.343 | 85.8% | 79.9% |
| 1-10 January | trained from 1 October (now) | 1.030 | 1.115 | 93.3% | 82.0% |
| 1-10 January | trained after the change only | 1.018 | 1.115 | 92.7% | 80.8% |
| 1-10 January | from 1 October + cooling-setup input | 1.025 | 1.115 | 91.0% | 83.5% |

Each fold is scored at its version's pooled threshold.
