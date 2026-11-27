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
- Raw: `CASSANDRA_RAW` -> `.../year_month=22-03/plugin=ipmi_pub/metric=<m>/a_0.parquet`
  (timestamp ms UTC, value, node "0"-"979"). Job data (slurm job_table) is still inside
  `22-03.tar` and not yet extracted.
- Split: train 1-21, validation 22-24, test 25-31 March. Never tune on the test week.
- Event = crossing 75 C after >= 10 quiet minutes (same as the 001 feasibility work,
  which found 11,624 such events in March).

## Working rules (from Edward)
- Change only the words he asks for; don't rewrite his wording or add filler.
- Never backdate or fabricate history; commits keep real dates.
- Commit messages reference issues (e.g. "Add rule layer (#10)"); add
  `Co-Authored-By: Claude` on AI-assisted commits.
- Results must come from running code on the real data; say plainly when unsure.
- No data files in git (see .gitignore). Keep `docs/STATUS.md` updated after each piece of work.

## Open work
See GitHub issues/milestones: M1 forecasting proof of concept (dataset, features, models,
evaluation against persistence and threshold baselines), M2 rule layer + dashboard,
M3 three security mitigations with tests (pseudonymisation, operator auth, enforced
limits + tamper-evident log; STRIDE), M4 design docs, video demo, report.
