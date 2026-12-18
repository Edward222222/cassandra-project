# A year of extra training data for the neural network

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). "+ a year" adds October 2020 to March 2021 to each fold's training data; every version samples 500,000 node-minutes. Both TCNs train for up to 20 passes. Seed 42, code at commit a056e53. The test period is not used.

Job tables for 20-10, 20-11, 21-02, 21-03 are missing or incomplete, so gradient boosting's job inputs are marked unknown there (the TCN does not use them).

![Pooled warnings for the four versions](more_months.png)

## Warning classifier, pooled

| Model | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| gradient boosting | 0.30 | 15,626 | 84.4% | 73.4% | 79.3% | 286 |
| gradient boosting + a year | 0.30 | 15,626 | 85.2% | 75.6% | 76.7% | 326 |
| TCN | 0.15 | 15,626 | 69.0% | 62.8% | 70.7% | 409 |
| TCN + a year | 0.20 | 15,626 | 76.3% | 68.8% | 70.2% | 441 |

## Each fold

| Fold | Model | Events warned | Alarms right |
|---|---|---|---|
| fold 1 | gradient boosting | 71.5% | 73.5% |
| fold 1 | gradient boosting + a year | 79.6% | 68.8% |
| fold 1 | TCN | 45.7% | 62.2% |
| fold 1 | TCN + a year | 71.5% | 55.7% |
| fold 2 | gradient boosting | 84.4% | 77.5% |
| fold 2 | gradient boosting + a year | 83.4% | 73.3% |
| fold 2 | TCN | 60.4% | 74.7% |
| fold 2 | TCN + a year | 66.9% | 72.7% |
| fold 3 | gradient boosting | 90.9% | 82.2% |
| fold 3 | gradient boosting + a year | 89.4% | 80.9% |
| fold 3 | TCN | 87.5% | 71.0% |
| fold 3 | TCN + a year | 87.0% | 74.6% |
| fold 4 | gradient boosting | 91.3% | 82.7% |
| fold 4 | gradient boosting + a year | 91.3% | 83.3% |
| fold 4 | TCN | 94.9% | 71.5% |
| fold 4 | TCN + a year | 90.8% | 75.3% |

Each fold is scored at its model's pooled threshold.
