# Job inputs: what each job asked for, and its sibling jobs

Same four folds as `cross_validation.md`, 15 minutes ahead at 75 C (102 days checked). Two versions trained on the same samples with the same settings: the current inputs, and the current inputs plus 9 job. Seed 42, code at commit 1359775. The test period is not used.

![Pooled warnings with and without the job inputs](job_inputs.png)

## Warning classifier, pooled

| Inputs | Threshold | Events | Events warned | Warned early | Alarms right | False alarms per day |
|---|---|---|---|---|---|---|
| current | 0.35 | 15,626 | 82.9% | 71.7% | 80.6% | 264 |
| current + job | 0.30 | 15,626 | 83.2% | 72.4% | 80.7% | 262 |

## Each fold

| Fold | Forecast error, current (C) | Forecast error, + job (C) | Events warned, current | Events warned, + job | Alarms right, current | Alarms right, + job |
|---|---|---|---|---|---|---|
| fold 1 | 1.295 | 1.277 | 68.7% | 66.9% | 76.1% | 77.5% |
| fold 2 | 1.399 | 1.423 | 83.2% | 83.5% | 79.1% | 79.4% |
| fold 3 | 1.171 | 1.161 | 90.1% | 91.2% | 82.9% | 82.1% |
| fold 4 | 1.030 | 1.020 | 89.3% | 90.9% | 83.5% | 83.6% |

Each fold is scored at its version's pooled threshold.

## Job inputs

| Input | Meaning |
|---|---|
| `jobs_on_node` | Number of jobs running on the node now |
| `job_nodes` | Nodes the current job asked for |
| `job_gpus_per_node` | GPUs per node the current job asked for |
| `job_time_limit` | Time limit the current job asked for (min) |
| `job_partition` | Partition the current job was submitted to (code) |
| `job_qos` | Quality-of-service level of the current job (code) |
| `job_in_array` | 1 if the current job is part of a job array |
| `job_siblings_peak` | Mean hottest GPU 0 reading of the job's finished array siblings (C) |
| `job_siblings_hot` | Share of the job's finished array siblings that reached 75 C |
