# Is it safe to start this job on this node?

At every job start in the four cross-validation folds where GPU 0 was below 75 C, will it reach 75 C in the next 60 minutes? 676,444 starts checked; 0.9% went hot. Seed 42, code at commit 1359775. The test period is not used.

![Precision and recall at job start](job_start.png)

## Pooled

| Score | ROC AUC | Average precision | Precision at 50% caught | Precision at 80% caught |
|---|---|---|---|---|
| temperature now | 0.667 | 0.094 | 1.5% | 1.2% |
| classifier | 0.703 | 0.128 | 2.0% | 1.2% |
| classifier + job inputs | 0.760 | 0.189 | 3.5% | 1.5% |

## Each fold

| Fold | Starts | Went hot | Score | ROC AUC | Average precision |
|---|---|---|---|---|---|
| fold 1 | 155,637 | 0.8% | temperature now | 0.681 | 0.082 |
| fold 1 | 155,637 | 0.8% | classifier | 0.742 | 0.169 |
| fold 1 | 155,637 | 0.8% | classifier + job inputs | 0.716 | 0.165 |
| fold 2 | 226,533 | 0.8% | temperature now | 0.686 | 0.168 |
| fold 2 | 226,533 | 0.8% | classifier | 0.758 | 0.210 |
| fold 2 | 226,533 | 0.8% | classifier + job inputs | 0.818 | 0.227 |
| fold 3 | 231,104 | 1.0% | temperature now | 0.636 | 0.044 |
| fold 3 | 231,104 | 1.0% | classifier | 0.654 | 0.054 |
| fold 3 | 231,104 | 1.0% | classifier + job inputs | 0.777 | 0.157 |
| fold 4 | 63,170 | 0.8% | temperature now | 0.655 | 0.100 |
| fold 4 | 63,170 | 0.8% | classifier | 0.692 | 0.157 |
| fold 4 | 63,170 | 0.8% | classifier + job inputs | 0.792 | 0.303 |

Average precision is the area under the precision-recall curve; a score with no skill gets the share that went hot.
