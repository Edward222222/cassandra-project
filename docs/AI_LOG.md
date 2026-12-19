# AI usage log

Every meaningful use of AI in this project. Tools: **Claude** (Anthropic), used through claude.ai
with access to the project folder and the GitHub repository. Newest first.

| Date | What I asked for | What the AI produced | What I checked or changed | Outcome |
|---|---|---|---|---|
| 2026-12-19 | Replay the rule layer | Minute-by-minute replay of the rules fed by both classifiers; job delay measured against real job starts; summary of actions against threshold events; settings tuned on the tuning days, then one run on the test period with every decision saved; tests | Review pending | Awaiting review |
| 2026-12-19 | Rule layer | Operator limits, eligibility and hotspot checks, a decision engine (hold node, request cooling, flag) and a decision log with each check's reason; tests for each rule | Reviewed the PR on GitHub | Merged |
| 2026-12-19 | Final test | Models refitted on 1 October 2021 to 10 January 2022 with settings fixed in advance and scored once on 11 January to 31 March 2022: forecasts and warnings at 5, 10 and 15 minutes against the alert baselines, and the job-start classifier; predictions kept on disk so the run could resume | Reviewed the PR on GitHub | Merged |
| 2026-12-18 | Job inputs (experiment 11) | Each job's request (nodes, GPUs per node, time limit, partition, QoS) and its finished array siblings laid out per node and minute; a job-start check (will the node reach 75 C in the job's first hour?) and the minute-by-minute warning compared with and without job inputs over the four folds; tests | Reviewed the PR on GitHub | Merged |
| 2026-12-17 | A year of extra training data (experiment 10) | October 2020 to March 2021 brought into the pipeline (timeline that reads undownloaded months as missing; incomplete job tables marked unknown); gradient boosting and the TCN compared with and without the extra year over the four folds; tests | Reviewed the PR on GitHub | Merged |
| 2026-12-13 | Neural network sequence model (experiment 9) | Temporal convolutional network on the last 31 minutes of raw readings, trained on the same samples as gradient boosting and compared over the four folds; causality tests | Reviewed the PR on GitHub | Merged |
| 2026-12-13 | Shared vs per-rack and per-group models (experiment 8) | One shared model compared with 49 per-rack models, 4 per-group models and a shared model with node-profile inputs over the four folds; fallback to the shared model where a part cannot be trained; tests | Reviewed the PR on GitHub | Merged |
| 2026-12-12 | Rack and neighbour inputs (experiment 7) | Published rack layout added with per-rack summaries; 8 optional rack and neighbour features; input comparison extended to run for them over the four folds; tests | Reviewed the PR on GitHub | Merged |
| 2026-12-11 | Cooling change (experiment 6) | Three versions compared on 25 days after the 29 November cooling change: trained from 1 October, trained after the change only, and from 1 October with a cooling-setup input; chart, tests | Reviewed the PR on GitHub | Merged |
| 2026-12-11 | Extra inputs (experiment 5) | Other-GPU and GPU memory temperatures, Ganglia GPU power and clock added to the pipeline (with a script to shrink the Ganglia files before transfer); 12 optional extra features; current and extra inputs compared over the four folds | Reviewed the PR on GitHub | Merged |
| 2026-12-06 | Time-series cross-validation (experiment 4) | Four expanding folds (September 2021 to 10 January 2022), warning counts pooled across folds at 75, 78 and 80 C, per-fold results, chart, tests | Reviewed the PR on GitHub | Merged |
| 2026-12-06 | More training data (experiment 3) | September 2021 added to the pipeline with a coverage check; three training-data versions compared on the tuning days | Reviewed the PR on GitHub | Merged |
| 2026-12-06 | Threshold study (experiment 2) | Threshold made a setting; classifier retrained and scored at 75, 78 and 80 C; NVIDIA V100 limits checked; reasoning recorded | Reviewed the PR on GitHub | Merged |
| 2026-12-05 | Error analysis (experiment 1) | Analysis of repeat alarms, missed events, false alarms and forecast errors on the tuning days, charts, tests | Reviewed the PR on GitHub | Merged |
| 2026-12-04 | Warning classifier | Classifier on crossing labels, threshold choice on the tuning days, trade-off chart, evaluation rows, tests | Reviewed the PR on GitHub | Merged |
| 2026-12-01 | Evaluation tool | Baselines, accuracy and warning metrics, tuning-day evaluation run, results tables, tests | Reviewed the PR on GitHub | Merged |
| 2026-11-30 | Temperature forecasters | Sampler, ridge and gradient-boosting models, tuning run, checksum-verified model store, tests | Reviewed the PR on GitHub | Merged |
| 2026-11-30 | Features and data split | Split module, 29 past-only features, targets, leakage tests, feature report | Reviewed the PR on GitHub | Merged |
| 2026-11-30 | Job tables and pseudonymisation | Job loader, keyed pseudonymiser, job-to-grid alignment, schema document, tests, job summary | Reviewed the PR on GitHub | Merged |
| 2026-11-29 | Dataset builder for six months | Monthly grid builder, cross-month store, tests, data summary | Reviewed the PR on GitHub | Merged |
| 2026-11-28 | Project setup pull request | Package skeleton, smoke tests, GitHub Actions workflow, README, CLAUDE.md update | Reviewed the PR on GitHub; tests run automatically | Merged |
| 2026-11-27 | Plan the project and break it into tasks | Plan and scope document; GitHub milestones, labels, issues and sub-issues | Made the open decisions myself (web app, four months of data, real jobs, video format); reorganised issues into parents and sub-issues | Plan agreed |
| 2026-11-27 | Set up the repository history and project context | CLAUDE.md and project log | Chose to restart the history cleanly; asked for session links to be removed from commits | Committed |
