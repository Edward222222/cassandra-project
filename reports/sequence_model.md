# Neural network on raw readings (TCN) against gradient boosting

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). Both trained on the same sampled node-minutes and labels. The TCN reads the last 31 minutes of raw sensor readings; gradient boosting uses the hand-made inputs. Seed 42, code at commit 5ec2a47. The test period is not used.

![Pooled warnings for both models](sequence_model.png)

## Warning classifier, pooled

| Model | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| gradient boosting | 0.35 | 15,626 | 82.9% | 71.7% | 80.6% | 264 |
| TCN | 0.15 | 15,626 | 65.7% | 60.1% | 71.4% | 380 |

## Each fold

| Fold | Model | Events warned | Alarms right |
|---|---|---|---|
| fold 1 | gradient boosting | 68.7% | 76.1% |
| fold 1 | TCN | 25.7% | 72.4% |
| fold 2 | gradient boosting | 83.2% | 79.1% |
| fold 2 | TCN | 66.8% | 67.5% |
| fold 3 | gradient boosting | 90.1% | 82.9% |
| fold 3 | TCN | 83.7% | 71.4% |
| fold 4 | gradient boosting | 89.3% | 83.5% |
| fold 4 | TCN | 89.4% | 80.7% |

Each fold is scored at its model's pooled threshold.
