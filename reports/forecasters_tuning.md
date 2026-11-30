# Forecaster tuning

Fitted on 500,000 node-minutes from train_tune (half drawn from warm minutes, >= 60 C) and scored on 300,000 uniformly sampled node-minutes from the tuning days (1-10 January 2022). Error = mean absolute error of the predicted GPU temperature, in C. Hot = the actual temperature h minutes ahead is at least 70 C. Seed 42, code at commit 4263840. The test period is not used.

## 5 minutes ahead

Hot share of tuning samples: 2.84%.

| Model | Settings | Error (C) | Error when hot (C) | Fit time (s) | Chosen |
|---|---|---|---|---|---|
| persistence | no change | 0.812 | 0.803 | 0 |  |
| ridge | alpha=1 | 0.883 | 0.863 | 2 |  |
| ridge | alpha=10 | 0.883 | 0.863 | 2 | yes |
| gbm | lr=0.1,leaves=31 | 0.735 | 0.750 | 12 |  |
| gbm | lr=0.05,leaves=63 | 0.732 | 0.753 | 13 | yes |

## 10 minutes ahead

Hot share of tuning samples: 2.84%.

| Model | Settings | Error (C) | Error when hot (C) | Fit time (s) | Chosen |
|---|---|---|---|---|---|
| persistence | no change | 0.999 | 0.952 | 0 |  |
| ridge | alpha=1 | 1.043 | 1.098 | 2 |  |
| ridge | alpha=10 | 1.043 | 1.098 | 2 | yes |
| gbm | lr=0.1,leaves=31 | 0.901 | 0.940 | 12 |  |
| gbm | lr=0.05,leaves=63 | 0.897 | 0.928 | 13 | yes |

## 15 minutes ahead

Hot share of tuning samples: 2.84%.

| Model | Settings | Error (C) | Error when hot (C) | Fit time (s) | Chosen |
|---|---|---|---|---|---|
| persistence | no change | 1.113 | 1.059 | 0 |  |
| ridge | alpha=1 | 1.171 | 1.294 | 2 | yes |
| ridge | alpha=10 | 1.171 | 1.294 | 2 |  |
| gbm | lr=0.1,leaves=31 | 1.029 | 1.127 | 12 |  |
| gbm | lr=0.05,leaves=63 | 1.026 | 1.126 | 16 | yes |
