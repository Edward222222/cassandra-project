# Extra inputs: other GPUs, GPU memory temperature, GPU power and clock

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). Two versions trained on the same samples with the same settings: the current inputs, and the current inputs plus 12 extra. Seed 42, code at commit 1f6b263. The test period is not used.

![Pooled warnings with and without the extra inputs](extra_inputs.png)

## Warning classifier, pooled

| Inputs | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| current | 0.35 | 15,626 | 82.9% | 71.7% | 80.6% | 264 |
| current + extra | 0.30 | 15,626 | 84.8% | 73.2% | 80.0% | 275 |

## Each fold

| Fold | GPU power known | Forecast error, current (C) | Forecast error, + extra (C) | Events warned, current | Events warned, + extra | Alarms right, current | Alarms right, + extra |
|---|---|---|---|---|---|---|---|
| fold 1 | 99.0% | 1.295 | 1.306 | 68.7% | 71.9% | 76.1% | 75.3% |
| fold 2 | 89.3% | 1.399 | 1.407 | 83.2% | 84.5% | 79.1% | 78.5% |
| fold 3 | 99.4% | 1.171 | 1.171 | 90.1% | 91.5% | 82.9% | 82.2% |
| fold 4 | 99.6% | 1.030 | 1.022 | 89.3% | 92.5% | 83.5% | 82.9% |

Each fold is scored at its version's pooled threshold.

## Extra inputs

| Input | Meaning |
|---|---|
| `other_gpu_max` | Hottest of the node's other three GPUs now (C) |
| `other_gpu_mean` | Average of the node's other three GPUs now (C) |
| `other_gpu_max_d5` | Change in the hottest other GPU over the last 5 min |
| `mem_temp` | GPU 0 memory temperature now (C) |
| `mem_temp_d5` | Change in GPU 0 memory temperature over the last 5 min |
| `gpu_power` | GPU 0 power now (W) |
| `gpu_power_d1` | Change in GPU 0 power over the last 1 min |
| `gpu_power_d5` | Change in GPU 0 power over the last 5 min |
| `gpu_power_mean5` | Average GPU 0 power over the last 5 min |
| `gpu_clock` | GPU 0 clock speed now (MHz) |
| `gpu_clock_d5` | Change in GPU 0 clock speed over the last 5 min |
| `gpus_power` | Power of all four GPUs together now (W) |
