# CLAUDE.md: context for any Claude session working on this repo

## What this is
Project Cassandra: Edward Sherwood's QMUL IOT6000U Assessment 002 (degree apprenticeship,
80% of the module). A proof of concept for ML-based short-term GPU thermal prediction on
CINECA Marconi100 (M100 ExaData, March 2022) to support proactive workload decisions.
Deadline 12 Jan 2027. Report: 3,000 words. Marks: Intro 10, Proposed AI solution 20,
Proof of concept development and process 30, Privacy and security 20, Conclusions 10,
Writing 10. The 001 video pitch defined the design below.

## Design (from 001, refined in 002)
ML predicts -> transparent rule layer checks -> automatic action within operator-set
limits (defer queued job / request cooling / flag), every action logged and overridable.
Existing 75 C threshold alerts stay as backup. Pilot at a live site (Marconi100 retired).

## Data and method
- Raw: monthly archives from Zenodo; per month `year_month=YY-MM/plugin=ipmi_pub/metric=<m>/a_0.parquet`
  (timestamp ms UTC, value, node "0"-"979") plus the Slurm job table. Point `CASSANDRA_RAW` at them.
- Split (by date, never random): tune on 1-10 Jan 2022 with models trained on Oct-Dec 2021,
  then retrain the final models on 1 Oct 2021 to 10 Jan 2022; test on 11 Jan to 31 Mar 2022.
  Never tune on the test period. Event counts here use one-minute averages.
- The web app runs in real time like a live product: clock = current UTC time minus 5 years, no
  playback speed. `CASSANDRA_CLOCK` sets a start time for development only (never shown in the
  interface). It reads only data at or before the clock and never retrains while running.
  Predictions exist for the test months; after 31 Mar 2022 it shows an end-of-data screen.
- Event = crossing 75 C after >= 10 quiet minutes. The 001 feasibility work counted on
  20-second readings (11,624 in March); the one-minute grids give 7,936 in March.

## Architecture decisions
- `src/cassandra/` package: data, ml, rules, replay, audit, web.
- Web app: FastAPI backend, plain HTML/JS page polling every 20 s, SQLite for users, actions,
  limits and the audit log. The rule engine runs live and saves its state. Main action = hold
  a node (no new job starts on it for N minutes), measured against real jobs from the job tables.
- Security mitigations: pseudonymised user/job IDs before storage; login with hashed passwords
  and viewer/operator roles checked server-side; operator limits enforced in the rule engine
  plus a hash-chained, verifiable audit log. Model files are checksum-verified before loading.

## Workflow
- One branch and one pull request per parent issue (e.g. `feature/10-rule-layer`); one commit
  per sub-issue. Edward reviews and merges every PR; nothing goes to `main` directly.
- Exception: the #95 experiments share one branch, `feature/95-experiments`, with one PR per
  experiment, so each attempt is reviewed as it happens. Merge `main` into the branch before
  starting the next experiment; open the next PR only after the previous one is merged.
- Each PR: plain-English summary, how it was tested, results if any; updates docs/STATUS.md
  and docs/AI_LOG.md.
- ML PRs commit code plus small results files (tables, charts, settings + commit hash); trained
  model files are never committed. Seeds fixed so results reproduce.
- Report screenshots: remind Edward when the last M1 PR merges (milestones page, issue #3 with
  its sub-issues, a merged PR with its checks) and when the report is nearly done (milestones
  page, closed-PR list, Actions tab). Crop out username and avatar.

## Working rules (from Edward)
- Change only the words he asks for; don't rewrite his wording or add filler.
- Never backdate or fabricate history; commits keep real dates.
- Commit messages reference issues (e.g. "Add rule layer (#10)"); add
  `Co-Authored-By: Claude` on AI-assisted commits. Never include a Claude session link.
- Results must come from running code on the real data; say plainly when unsure.
- No data files in git (see .gitignore). Keep `docs/STATUS.md` updated after each piece of work.

## Open work
See GitHub issues/milestones: M1 forecasting proof of concept (dataset, features, models,
evaluation against persistence and threshold baselines), M2 rule layer + dashboard,
M3 three security mitigations with tests (pseudonymisation, operator auth, enforced
limits + tamper-evident log; STRIDE), M4 design docs, video demo, report.
