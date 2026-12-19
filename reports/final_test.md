# Final test: 11 January to 31 March 2022

Scored once, on 80 days never used before. Models refitted on 500,000 node-minutes from 1 October 2021 to 10 January 2022 with settings fixed in advance. Seed 42; predictions made at commit 24b6eb9, scored at commit ce58bde.

* Error = mean absolute error of the predicted temperature (C). Hot = actual temperature h minutes ahead at least 70 C.
* Events = crossings of 75 C after 10 quiet minutes. Warned = a warning in the h minutes before; early = at least 5 minutes before. An alarm is right if the node reaches 75 C within h minutes.

![Warnings 15 minutes ahead on the test period](final_test.png)

## 5 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 1.036 | 1.049 |
| trend | 1.828 | 2.008 |
| ridge | 1.116 | 1.185 |
| gbm | 0.981 | 1.279 |

### Warnings (15,110 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 93.0% | 62.4% | 5 | 237,032 | 37.2% | 1862 |
| alert at 72 C | 84.7% | 45.3% | 5 | 211,153 | 43.5% | 1493 |
| trend forecast | 76.8% | 26.5% | 4 | 260,893 | 13.3% | 2829 |
| ridge forecast | 0.1% | 0.0% | 2 | 25,258 | 73.5% | 84 |
| gbm forecast | 6.0% | 1.5% | 3 | 41,733 | 86.6% | 70 |
| warning classifier (p >= 0.04) | 93.9% | 72.4% | 5 | 164,068 | 50.3% | 1020 |

## 10 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 1.259 | 1.342 |
| trend | 3.003 | 3.606 |
| ridge | 1.306 | 1.505 |
| gbm | 1.198 | 1.527 |

### Warnings (15,109 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 94.7% | 79.3% | 10 | 237,029 | 47.9% | 1545 |
| alert at 72 C | 89.8% | 69.3% | 9 | 211,151 | 55.2% | 1182 |
| trend forecast | 95.5% | 66.2% | 7 | 530,074 | 10.6% | 5927 |
| ridge forecast | 1.2% | 1.2% | 10 | 15,353 | 98.3% | 3 |
| gbm forecast | 8.3% | 5.1% | 9 | 48,146 | 98.4% | 10 |
| warning classifier (p >= 0.15) | 92.5% | 77.6% | 10 | 152,064 | 71.4% | 544 |

## 15 minutes ahead

### Accuracy

| Model | Error (C) | Error when hot (C) |
|---|---|---|
| persistence | 1.390 | 1.524 |
| trend | 4.122 | 5.067 |
| ridge | 1.459 | 1.768 |
| gbm | 1.366 | 1.692 |

### Warnings (15,109 events)

| Warning from | Events warned | Warned early | Median lead (min) | Alarms | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| alert at 75 C (today) | 0.0% | 0.0% | - | 0 | - | 0 |
| alert at 70 C | 95.0% | 82.9% | 14 | 237,024 | 50.4% | 1471 |
| alert at 72 C | 91.0% | 76.4% | 13 | 211,147 | 58.1% | 1106 |
| trend forecast | 98.6% | 79.7% | 11 | 827,386 | 8.3% | 9485 |
| ridge forecast | 1.8% | 1.8% | 11 | 12,043 | 99.2% | 1 |
| gbm forecast | 9.6% | 5.8% | 9 | 39,521 | 99.3% | 3 |
| warning classifier (p >= 0.35) | 88.1% | 74.2% | 14 | 145,946 | 79.5% | 373 |

## At each job start

Will the node reach 75 C in the job's first hour? 831,349 starts where GPU 0 was below 75 C; 1.3% went hot. Trained on 300,000 starts before the test period.

| Score | ROC AUC | Average precision | Precision at 50% caught | Precision at 80% caught |
|---|---|---|---|---|
| temperature now | 0.593 | 0.051 | 1.8% | 1.6% |
| classifier | 0.798 | 0.333 | 18.3% | 2.4% |
| classifier + job inputs | 0.853 | 0.396 | 45.6% | 3.4% |
