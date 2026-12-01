# Project log

Newest first. Each entry: what changed, why, and what's next. Feeds the report's
"evidence of iteration" and reflection sections.

## 2026-11-30 (forecasters)
- Trained ridge regression and gradient boosting to predict the change in GPU temperature
  5, 10 and 15 minutes ahead; two settings each, chosen on 1-10 January 2022 and refitted
  on 1 October 2021 to 10 January 2022.
- On the tuning days, gradient boosting beats persistence at every horizon (0.73 vs 0.81 C
  at 5 minutes, 0.90 vs 1.00 C at 10, 1.03 vs 1.11 C at 15). Ridge is worse than
  persistence at every horizon, so simple linear relationships are not enough.
- When the node is hot, gradient boosting still beats persistence at 5 and 10 minutes but
  not at 15 (1.13 vs 1.06 C): it under-predicts peaks, which supports adding a classifier
  for the warning itself (#5).
- Models are saved with a SHA-256 manifest and refused if the file has changed.
- Next: evaluation on the test period (#4).

## 2026-11-30
- Job tables for October 2021 to March 2022: 1,442,379 jobs from 884 users.
- Identifiers re-keyed with HMAC-SHA256 under a secret key kept outside the repository, and
  every column the rule layer does not need is dropped before anything is written.
- Jobs placed on the node x minute timeline. Alignment check on 100 random nodes: 693 W and
  44.1 C while running a job against 492 W and 37.4 C while idle, so job times and node
  numbers line up with the sensor data.
- Split as minute ranges: train while tuning on 1 October to 31 December 2021, tune on
  1-10 January 2022, retrain on 1 October 2021 to 10 January 2022, test on 11 January to
  31 March 2022. A sample's look-back and its furthest target both stay inside its period.
- 29 features from readings at or before each minute: GPU temperature and its recent
  changes, node and CPU power, fan speed, inlet air temperature, voltage-regulator and CPU
  temperature, whether a job is running and how long it has run, and time of day.
- Targets: temperature change 5, 10 and 15 minutes ahead, and whether the node crosses 75 C
  within each horizon. Crossings are rare: about 0.3-0.4% of node-minutes in every period.
- Tests prove features ignore future readings and jobs that have not started yet.
- Next: forecasters (#3).

## 2026-11-29
- Extracted the seven IPMI sensors and the job table for October 2021 to March 2022.
- Dataset builder: monthly one-minute grids for all 980 nodes, joined into one timeline
  across month boundaries; tests for minute means, gaps, filtering and joining.
- Data check (reports/data_summary.md): GPU coverage above 99% from November; October has
  about a quarter of nodes missing GPU readings until 27 October. October and November have
  far fewer hot minutes (0.3-0.4%) than the test months (1.0-2.2%).
- The grids hold one-minute averages, which suit forecasting. The 001 feasibility work looked
  at every 20-second reading, which is why its March count (11,624 threshold events) is higher
  than a minute-level count (7,936); the report will state which resolution each number uses.
- Split set so December is fully used and every marking date is a fair test: tune on
  1-10 January 2022, retrain the final models on 1 October 2021 to 10 January 2022, test on
  11 January to 31 March 2022. Room air temperature rose from about 19 C to 22 C between
  November and December and stayed there, so December and early January are the training
  data closest to the test conditions.
- Next: job table and pseudonymisation (#9, #13).

## 2026-11-28
- Decided the data split: train on October to early December 2021, validate on mid to late
  December 2021, test on January to March 2022, so the months the report is likely to be marked
  in can be replayed as a fair test.
- Project setup PR: package skeleton (data, ml, rules, replay, audit, web), smoke tests, GitHub
  Actions, README, AI usage log.
- Next: extract the monthly archives, then the dataset builder (#1).

## 2026-11-27
- Set up the GitHub repository, milestones (M1-M4), labels and issues for the project.
- Added CLAUDE.md (project context for AI-assisted work) and this log.
- Next: M1 forecasting proof of concept, starting with the dataset builder (#1).
