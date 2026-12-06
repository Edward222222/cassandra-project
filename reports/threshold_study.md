# Threshold study

Is 75 C the right level to warn about? NVIDIA's V100 limits: thermal qualification 80 C, maximum operating 83 C, slowdown 87 C, shutdown 90 C. For each level the warning classifier is retrained on that level's crossing labels (lr=0.05,leaves=63, the same sample of 1 October to 31 December 2021), its alarm threshold is chosen on the tuning days (1-10 January 2022) by F1, and it is scored with the same metrics as `evaluation_tune.md`. Baseline: a simple alert 5 C below the level. Seed 42, code at commit 52f70bf. The test period is not used.

![Warnings at each threshold, 15 minutes ahead](threshold_study.png)

## Threshold events per month

| Level | 2021-10 | 2021-11 | 2021-12 | 2022-01 | 2022-02 | 2022-03 |
|---|---|---|---|---|---|---|
| 75 C | 3,220 | 6,079 | 5,000 | 3,950 | 4,628 | 7,936 |
| 78 C | 651 | 1,087 | 558 | 148 | 280 | 354 |
| 80 C | 336 | 500 | 517 | 140 | 73 | 169 |

## Warnings, 15 minutes ahead

| Level | Events (tuning days) | Training positives | Warned by | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|---|
| 75 C | 1,353 | 15,826 | classifier (p >= 0.25) | 92.8% | 81.8% | 82.6% | 298 |
| 75 C | 1,353 | 15,826 | alert at 70 C | 93.9% | 85.1% | 52.8% | 1324 |
| 78 C | 43 | 1,413 | classifier (p >= 0.85) | 32.6% | 20.9% | 77.2% | 3 |
| 78 C | 43 | 1,413 | alert at 73 C | 53.5% | 46.5% | 0.7% | 1229 |
| 80 C | 16 | 1,117 | classifier (p >= 0.15) | 81.2% | 56.2% | 80.9% | 3 |
| 80 C | 16 | 1,117 | alert at 75 C | 93.8% | 81.2% | 0.8% | 1416 |

## Classifier at every horizon

| Level | Horizon | Threshold | Events warned | Warned early | Alarms right | False alarms per day | F1 |
|---|---|---|---|---|---|---|---|
| 75 C | 5 min | 0.04 | 94.3% | 77.3% | 56.1% | 810 | 0.703 |
| 75 C | 10 min | 0.15 | 94.1% | 81.5% | 76.8% | 416 | 0.846 |
| 75 C | 15 min | 0.25 | 92.8% | 81.8% | 82.6% | 298 | 0.874 |
| 78 C | 5 min | 0.70 | 30.2% | 7.0% | 69.7% | 4 | 0.422 |
| 78 C | 10 min | 0.60 | 34.9% | 27.9% | 64.5% | 5 | 0.453 |
| 78 C | 15 min | 0.85 | 32.6% | 20.9% | 77.2% | 3 | 0.458 |
| 80 C | 5 min | 0.10 | 75.0% | 56.2% | 65.6% | 5 | 0.700 |
| 80 C | 10 min | 0.10 | 81.2% | 56.2% | 72.7% | 4 | 0.768 |
| 80 C | 15 min | 0.15 | 81.2% | 56.2% | 80.9% | 3 | 0.811 |
