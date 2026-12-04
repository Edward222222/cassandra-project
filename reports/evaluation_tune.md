# Evaluation on the tuning days

Every node-minute of 1-10 January 2022 (980 nodes). Models fitted on 500,000 node-minutes from 1 October to 31 December 2021 with the settings chosen in `forecasters_tuning.md`. Seed 42, code at commit ccac55f. The test period is not used.

* Error = mean absolute error of the predicted temperature (C). Hot = actual temperature h minutes ahead at least 70 C.
* Events = crossings of 75 C after 10 quiet minutes (what today's alert fires on). Warned = a warning came in the h minutes before the crossing; early = at least 5 minutes before.
* Alarm = start of a run of warnings; correct if the node reaches 75 C within h minutes. False alarms are counted across the whole fleet per day.

## 5 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 0.815 | 0.810 |
| trend | 1.430 | 1.482 |
| ridge | 0.886 | 0.869 |
| gbm | 0.736 | 0.758 |

### Warnings (1,354 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Precision | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 93.1% | 75.2% | 5 | 27,996 | 39.2% | 1705 |
| alert at 72 C | 88.7% | 60.0% | 5 | 27,824 | 41.8% | 1623 |
| trend forecast | 72.4% | 24.2% | 4 | 17,348 | 24.8% | 1308 |
| ridge forecast | 0.4% | 0.0% | 1 | 3,235 | 72.9% | 88 |
| gbm forecast | 8.2% | 2.3% | 3 | 5,329 | 85.7% | 76 |
| warning classifier (p >= 0.04) | 94.3% | 77.3% | 5 | 18,399 | 56.1% | 810 |

## 10 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 1.003 | 0.974 |
| trend | 2.351 | 2.504 |
| ridge | 1.047 | 1.108 |
| gbm | 0.902 | 0.938 |

### Warnings (1,354 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Precision | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 93.7% | 84.1% | 10 | 27,987 | 50.9% | 1376 |
| alert at 72 C | 91.5% | 80.2% | 10 | 27,817 | 54.0% | 1283 |
| trend forecast | 95.1% | 71.2% | 7 | 39,951 | 17.9% | 3285 |
| ridge forecast | 1.6% | 1.6% | 10 | 1,777 | 98.7% | 2 |
| gbm forecast | 9.9% | 5.5% | 6 | 5,184 | 98.8% | 6 |
| warning classifier (p >= 0.15) | 94.1% | 81.5% | 10 | 17,855 | 76.8% | 415 |

## 15 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 1.115 | 1.100 |
| trend | 3.248 | 3.525 |
| ridge | 1.175 | 1.333 |
| gbm | 1.028 | 1.158 |

### Warnings (1,353 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Precision | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 93.9% | 85.1% | 15 | 27,975 | 52.8% | 1324 |
| alert at 72 C | 91.9% | 82.7% | 14 | 27,808 | 56.3% | 1217 |
| trend forecast | 99.2% | 85.0% | 12 | 65,665 | 12.5% | 5755 |
| ridge forecast | 2.3% | 2.3% | 11 | 1,374 | 99.9% | 0 |
| gbm forecast | 11.5% | 6.1% | 9 | 4,590 | 99.5% | 2 |
| warning classifier (p >= 0.25) | 92.8% | 81.8% | 15 | 17,141 | 82.6% | 298 |
