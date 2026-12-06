# Time-series cross-validation

Four folds, each training fresh models on earlier months and checking them on a later month they have not seen. Warning classifier 15 minutes ahead at 75, 78 and 80 C, settings as already chosen; counts are added up across folds (102 days checked in all) and the alarm threshold is chosen on the pooled results by F1. Baseline: a simple alert 5 C below each level. Seed 42, code at commit 82d355a. The test period is not used.

![Pooled warnings at each level](cross_validation.png)

## Folds

| Fold | Train | Check | After cooling change | Forecast error (C) | Persistence error (C) |
|---|---|---|---|---|---|
| fold 1 | 2021-09-01 to 2021-09-30 | 2021-10-01 to 2021-10-31 | no | 1.295 | 1.213 |
| fold 2 | 2021-10-01 to 2021-10-31 | 2021-11-01 to 2021-11-30 | no | 1.399 | 1.557 |
| fold 3 | 2021-10-01 to 2021-11-30 | 2021-12-01 to 2021-12-31 | yes | 1.171 | 1.269 |
| fold 4 | 2021-10-01 to 2021-12-31 | 2022-01-01 to 2022-01-10 | yes | 1.030 | 1.115 |

## Pooled warnings, 15 minutes ahead

| Level | Events | Warned by | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| 75 C | 15,626 | classifier (p >= 0.35) | 82.9% | 71.7% | 80.6% | 264 |
| 75 C | 15,626 | alert at 70 C | 80.0% | 71.7% | 55.0% | 930 |
| 78 C | 2,337 | classifier (p >= 0.25) | 56.4% | 45.7% | 65.5% | 55 |
| 78 C | 2,337 | alert at 73 C | 51.1% | 46.7% | 9.0% | 955 |
| 80 C | 1,367 | classifier (p >= 0.30) | 64.6% | 58.2% | 68.9% | 33 |
| 80 C | 1,367 | alert at 75 C | 70.4% | 66.8% | 6.6% | 1052 |

## Each fold at the pooled threshold

| Level | Fold | Events | Events warned | Alarms right | False alarms per day |
|---|---|---|---|---|---|
| 75 C | fold 1 | 3,218 | 68.7% | 76.1% | 184 |
| 75 C | fold 2 | 6,077 | 83.2% | 79.1% | 293 |
| 75 C | fold 3 | 4,978 | 90.1% | 82.9% | 310 |
| 75 C | fold 4 | 1,353 | 89.3% | 83.5% | 285 |
| 78 C | fold 1 | 651 | 49.3% | 72.7% | 33 |
| 78 C | fold 2 | 1,087 | 57.1% | 57.1% | 92 |
| 78 C | fold 3 | 556 | 64.0% | 71.9% | 51 |
| 78 C | fold 4 | 43 | 46.5% | 30.9% | 20 |
| 80 C | fold 1 | 336 | 56.8% | 59.5% | 29 |
| 80 C | fold 2 | 500 | 55.8% | 66.4% | 42 |
| 80 C | fold 3 | 515 | 77.9% | 75.3% | 37 |
| 80 C | fold 4 | 16 | 75.0% | 73.4% | 4 |
