# Rack and neighbour inputs

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). Two versions trained on the same samples with the same settings: the current inputs, and the current inputs plus 8 rack. Seed 42, code at commit 5f55196. The test period is not used.

![Pooled warnings with and without the rack inputs](rack_features.png)

## Warning classifier, pooled

| Inputs | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| current | 0.35 | 15,626 | 82.9% | 71.7% | 80.6% | 264 |
| current + rack | 0.35 | 15,626 | 83.0% | 71.9% | 80.7% | 263 |

## Each fold

| Fold | Forecast error, current (C) | Forecast error, + rack (C) | Events warned, current | Events warned, + rack | Alarms right, current | Alarms right, + rack |
|---|---|---|---|---|---|---|
| fold 1 | 1.295 | 1.312 | 68.7% | 69.5% | 76.1% | 75.7% |
| fold 2 | 1.399 | 1.401 | 83.2% | 83.1% | 79.1% | 79.0% |
| fold 3 | 1.171 | 1.175 | 90.1% | 89.7% | 82.9% | 82.9% |
| fold 4 | 1.030 | 1.029 | 89.3% | 90.2% | 83.5% | 84.3% |

Each fold is scored at its version's pooled threshold.

## Rack inputs

| Input | Meaning |
|---|---|
| `rack_temp_mean` | Average GPU 0 temperature of the other nodes in the rack now (C) |
| `rack_temp_max` | Hottest GPU 0 among the other nodes in the rack now (C) |
| `rack_temp_d5` | Change in the rack's average GPU 0 temperature over the last 5 min |
| `rack_power_mean` | Average power of the other nodes in the rack now (W) |
| `above_temp` | GPU 0 temperature of the node directly above (C) |
| `below_temp` | GPU 0 temperature of the node directly below (C) |
| `row_temp_mean` | Average GPU 0 temperature of the racks beside this one in the row (C) |
| `height` | Position in the rack (0 = bottom, 19 = top) |
