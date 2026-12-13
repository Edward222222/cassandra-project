# One shared model, or separate models per rack or node group

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). All versions use the same sampled node-minutes and settings. Seed 42, code at commit 93d62c0. The test period is not used.

![Pooled warnings for the four versions](node_models.png)

## Warning classifier, pooled

| Version | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| shared | 0.35 | 15,626 | 82.9% | 71.7% | 80.6% | 264 |
| per rack | 0.15 | 15,626 | 76.7% | 68.8% | 72.2% | 394 |
| per group | 0.25 | 15,626 | 81.6% | 71.9% | 78.6% | 295 |
| shared + node profile | 0.15 | 15,626 | 74.3% | 65.4% | 75.7% | 303 |

## Each fold

| Fold | Version | Forecast error (C) | Persistence (C) | Events warned | Alarms right |
|---|---|---|---|---|---|
| fold 1 | shared | 1.295 | 1.213 | 68.7% | 76.1% |
| fold 1 | per rack | 1.614 | 1.213 | 69.8% | 66.8% |
| fold 1 | per group | 1.397 | 1.213 | 67.3% | 73.2% |
| fold 1 | shared + node profile | 1.338 | 1.213 | 63.4% | 68.0% |
| fold 2 | shared | 1.399 | 1.557 | 83.2% | 79.1% |
| fold 2 | per rack | 1.614 | 1.557 | 70.3% | 72.9% |
| fold 2 | per group | 1.432 | 1.557 | 80.2% | 78.0% |
| fold 2 | shared + node profile | 1.471 | 1.557 | 65.2% | 71.8% |
| fold 3 | shared | 1.171 | 1.269 | 90.1% | 82.9% |
| fold 3 | per rack | 1.273 | 1.269 | 85.2% | 72.8% |
| fold 3 | per group | 1.189 | 1.269 | 89.8% | 80.6% |
| fold 3 | shared + node profile | 1.210 | 1.269 | 86.9% | 79.9% |
| fold 4 | shared | 1.030 | 1.115 | 89.3% | 83.5% |
| fold 4 | per rack | 1.089 | 1.115 | 90.2% | 75.7% |
| fold 4 | per group | 1.042 | 1.115 | 92.0% | 81.0% |
| fold 4 | shared + node profile | 1.027 | 1.115 | 95.2% | 80.0% |

Each fold is scored at its version's pooled threshold. A rack or group with too few training rows, fewer than 20 threshold crossings, or an input missing in all its rows uses the shared model; per fold: fold 1 {'per rack': 19, 'per group': 0}; fold 2 {'per rack': 8, 'per group': 0}; fold 3 {'per rack': 7, 'per group': 0}; fold 4 {'per rack': 7, 'per group': 0}.
