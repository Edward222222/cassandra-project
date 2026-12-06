# More training data: adding September 2021

Gradient-boosting forecast and warning classifier (settings as in `forecasters_tuning.md` and `warning_tuning.md`) trained on three versions of the training data and scored on every node-minute of the tuning days (1-10 January 2022). The warning threshold is re-chosen for each version on the tuning days by F1. September 2021 is patchy (about half its GPU readings missing, including 14-22 September) and cool. Seed 42, code at commit cc8845e. The test period is not used.

| Training data | Samples | Horizon | Forecast error (C) | Error when hot (C) | Warning threshold | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|---|---|---|
| October to December (current) | 500,000 | 5 min | 0.736 | 0.758 | 0.06 | 91.9% | 71.9% | 56.6% | 802 |
| October to December (current) | 500,000 | 10 min | 0.902 | 0.940 | 0.15 | 94.2% | 80.6% | 76.6% | 420 |
| October to December (current) | 500,000 | 15 min | 1.030 | 1.156 | 0.25 | 93.3% | 82.0% | 82.0% | 313 |
| September to December, same sample size | 500,000 | 5 min | 0.740 | 0.788 | 0.06 | 93.0% | 72.2% | 55.7% | 837 |
| September to December, same sample size | 500,000 | 10 min | 0.907 | 1.017 | 0.20 | 91.7% | 77.7% | 77.2% | 412 |
| September to December, same sample size | 500,000 | 15 min | 1.033 | 1.165 | 0.25 | 93.7% | 82.9% | 80.7% | 344 |
| September to December, a third more samples | 666,666 | 5 min | 0.736 | 0.782 | 0.04 | 94.3% | 76.8% | 57.1% | 779 |
| September to December, a third more samples | 666,666 | 10 min | 0.905 | 1.003 | 0.20 | 92.6% | 79.2% | 77.0% | 416 |
| September to December, a third more samples | 666,666 | 15 min | 1.030 | 1.136 | 0.25 | 94.1% | 82.3% | 80.4% | 351 |
