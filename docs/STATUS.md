# Project log

Newest first. Each entry: what changed, why, and what's next. Feeds the report's
"evidence of iteration" and reflection sections.

## Where the detail is

Every result comes from code in `src/cassandra/` run on the real data; each report names
the commit and seed it was produced with.

| What | Report | Issue |
|---|---|---|
| Dataset coverage, hot minutes and threshold events per month | `reports/data_summary.md` | #1 |
| Jobs, users and job-to-sensor alignment | `reports/jobs_summary.md` | #9 |
| The 29 model inputs | `reports/features.md` | #2 |
| Forecaster settings tried and chosen | `reports/forecasters_tuning.md` | #3 |
| Every model and baseline scored on the tuning days | `reports/evaluation_tune.md` (+ `.json`) | #4 |
| Warning classifier settings, threshold curve and trade-off chart | `reports/warning_tuning.md` (+ `warning_curve.json`, `warning_tradeoff.png`) | #5 |
| Error analysis: repeat alarms, missed events, false alarms, forecast errors | `reports/error_analysis.md` (+ `.json`, `.png`) | #96 |
| Threshold study: warnings at 75, 78 and 80 C | `reports/threshold_study.md` (+ `.json`, `.png`) | #109 |
| More training data: adding September 2021 | `reports/more_data.md` (+ `.json`) | #111 |
| Time-series cross-validation: four folds, warnings pooled at 75, 78 and 80 C | `reports/cross_validation.md` (+ `.json`, `.png`) | #112 |
| Extra inputs: other GPUs, GPU memory temperature, GPU power and clock | `reports/extra_inputs.md` (+ `.json`, `.png`) | #100 |
| Cooling change on 29 November 2021: training before and after it | `reports/cooling_change.md` (+ `.json`, `.png`) | #97 |
| Rack and neighbour inputs, using the published rack layout | `reports/rack_features.md` (+ `.json`, `.png`) | #99 |
| One shared model against per-rack and per-group models | `reports/node_models.md` (+ `.json`, `.png`) | #101 |
| Neural network (TCN) on raw readings against gradient boosting | `reports/sequence_model.md` (+ `.json`, `.png`) | #102 |
| A year of extra training data (October 2020 to March 2021) for both models | `reports/more_months.md` (+ `.json`, `.png`) | #120 |
| Job inputs: risk at each job start, and the minute-by-minute warning | `reports/job_start.md`, `reports/job_inputs.md` (+ `.json`, `.png`) | #122 |
| Final test on the unseen test period (11 January to 31 March 2022) | `reports/final_test.md` (+ `.json`, `.png`) | #103 |
| Rule layer replayed: settings tuned on the tuning days, then the test period | `reports/replay.md` (+ `.json`, `.png`) | #11 |
| Experiments to improve the models | added to the evaluation table as each is run | #95 |

## 2026-12-23 (demo pack, #136)
- `python -m cassandra.demo.pack` builds a demo pack (#137): real data for 18-26 Feb 2022
  from every source the dashboard reads, on the usual minute timeline. 223 MB zipped,
  1.1 GB unzipped (node readings 921 MB). Only the jobs that ran in the window are kept.
  The Model tab's training-month summary is worked out on the full data and included.
- The app runs on a pack when the processed folder holds `pack.json` (#138). Readings
  outside the window are missing, the data hall's look-back stays inside it, and before or
  after the window the screen says what the pack covers.
- Checked in a clean environment with only `requirements.txt`, from the unzipped zip: ready
  in 10 s at 25 Feb 03:19, with the same 32 hot nodes, warnings and holds as the full data.
  The rules start from the beginning of the window, and their decisions match the full run
  exactly from three hours in (405 of 405 in the day to 25 Feb 03:19). Every tab loads with
  no console errors.
- README steps for a Windows laptop (#139). The pack is shared privately, not in the
  repository.
- 162 tests.

## 2026-12-23 (dashboard, #12)
- New package `cassandra.web`: a FastAPI app with a plain HTML/JS page that polls every
  20 s, and SQLite for decisions, alerts, operator actions, limits and settings. Run with
  `python -m cassandra.web` (http://127.0.0.1:8000).
- Clock (#127): real UTC time minus 5 years, no playback. `CASSANDRA_CLOCK` sets a start
  time for development only. The rule engine runs live minute by minute, saves its state and
  resumes after a restart; setting the clock back clears everything after it.
- Data states (#128): monitoring feed down (at least 90% of nodes silent), silent nodes,
  partial nodes and unavailable sensors are shown separately. After 31 March 2022 the app
  shows an end-of-data screen with the last real reading.
- Eight tabs: Live node view (#56), Fleet floor plan with Nagios health (#57), History
  (#130), Audit log (#58), Controls (#131), Facility (#132), Data hall 3D (#133) and Model
  (#134), plus the app shell and alert inbox (#129).
- Controls (#131): monitor, advisory and automatic control levels; advisory queues each
  proposed action for an operator for 15 minutes. Limits are checked on the server and every
  change is logged. Excluded nodes, maintenance windows, and nodes drained or down in Nagios
  are left alone by the rules.
- Overrides (#59): release a hold or cancel a cooling request with a reason; approve or
  dismiss a proposal, checked again against the limits at that minute. A released hold ends
  at the release everywhere it is counted; the original decision is not changed.
- New data steps: `python -m cassandra.data.nagios` (node health, 2.1 MB for seven months)
  and `python -m cassandra.data.facility` (power meters and PUE, the two liquid cooling
  loops, six room air units and weather as one-minute tables, 11 MB).
- Two rule changes from the replay, both found while building the live view: no actions in
  a minute when the monitoring feed is down (the replay made 32 decisions on warnings caused by
  missing data), and no actions on nodes drained or down in Nagios. Over the whole test
  period the live rules made 29 fewer holds, 57 fewer flags and 5 fewer cooling requests than
  the replay. 6,905 of 15,111 events were acted on beforehand (45.7%); 8,204 of 832,421 job
  starts would have waited.
- Model tab: before release, the tuning days are the only evaluation shown; how the
  warnings are doing now uses only data up to the clock. Over the day before 25 Feb 03:05
  the warnings were well calibrated (predicted 97.2% in the top band, 98.7% reached 75 C).
  Inputs have shifted since the training months: inlet air median 22.4 C against 20.8 C
  (stability index 0.62), GPU temperature 0.28; fan speed stable (0.09).
- Facility data: the two cooling loops raised 71 (Q101) and 425 (Q102) alarms in the test
  period, mostly low flow. Two of the six room air units (cdz5, cdz6) supply air within
  1 C of what they take in, so they do little cooling.
- 3D hall uses three.js 0.170, bundled in `static/vendor` with its MIT licence so the app
  works offline.
- 159 tests (web tests run on small synthetic grids). Login, roles and the hash-chained
  audit log come in M3; until then changes are recorded as "operator".
- Next: Ed tests the site; a small demo data pack so it runs on the laptop; then M3.

## 2026-12-19 (replay, #11)
- New package `cassandra.replay`. The rule layer runs minute by minute over a period, fed
  by the warning classifier and the job-start classifier, both trained only on data before
  that period. Every real job start from the job tables is checked against the holds.
- Replay (#53): steps the rule engine each minute and records every decision and every job
  start that landed on a held node.
- Job delay (#54): jobs that would have waited, how long, and how much of the machine was
  held. An upper bound: a real scheduler could start a held job on another free node.
- Summary (#55): actions per day, and threshold events where the node was held or a hold or
  cooling request came in the 15 minutes before.
- Tuning days: 12 settings (warning lasts 1, 2 or 3 minutes; job-start risk 0.2 to 0.5).
  Rule: most events acted on with at most 2% of job starts waiting. Chosen: 1 minute, 0.2.
  Every setting stayed under 1% waiting, so how long a warning must last decided it.
- Test period, run once (80 days, 15,114 events): 205 holds, 24 cooling requests and 134
  flags a day. 45.8% of events acted on beforehand (88.2% warned). 51.3% of held nodes
  reached 75 C during the hold. 1.0% of 832,421 job starts would have waited, median 20
  minutes; 0.3% of node time held.
- Most flags (9,208) were nodes acted on in the last 10 minutes; 1,504 hit the 30 holds an
  hour limit. These limits are the main reason acted-on is well below warned.
- Test decisions saved to `<processed>/replay/test_decisions.jsonl` for the dashboard.
- Decision reasons now say how many minutes a hold or cool-down has left.
- What history cannot show: whether a hold or cooling request would have stopped the
  crossing, since the real machine never took these actions.
- Next: dashboard (#12).

## 2026-12-19 (rule layer, #10)
- New package `cassandra.rules`. The models never change the workload: they feed the rule
  layer, which decides within operator limits and records why.
- Limits (`rules/limits.py`, #47): warning threshold and how long a warning must last
  (default 2 minutes, which removes flicker), job-start risk threshold, hold length and
  maximum, holds per hour across the machine, share of the machine held at once, cool-down
  after an action, when the rack counts as the problem, and protected QoS levels that are
  never held. Unsafe values are refused with a reason.
- Eligibility (`rules/checks.py`, #48): a node is held only if it is not already held, was
  not acted on recently, the job that would wait is not protected, and the hourly budget and
  share of the machine held have room.
- Hotspot (#49): if several nodes in a rack are warning, or the rest of the rack is already
  hot, holding one node would push work onto its neighbours, so cooling is requested for
  the rack instead (once per rack, then a cool-down).
- Decisions (`rules/engine.py`, #50): triggers are a warning that has lasted, or a risky job
  start. Actions are hold node, request cooling, or flag when an action is not allowed.
  Today's 75 C alert stays in place separately.
- Log (`rules/log.py`, #51): every decision is kept with its trigger, each check's result
  and reason, and the limits in force, as JSON lines ready for the tamper-evident log (M3).
- Tests for each rule (#52): 19 tests.
- Thresholds are defaults for now; the replay (#11) tunes them on the tuning days.
- Next: replay the rules (#11) and measure holds and added job delay.

## 2026-12-19 (final test, #103)
- Models refitted on 1 October 2021 to 10 January 2022 with every setting fixed in advance,
  then scored once on 11 January to 31 March 2022 (80 days, 15,110 threshold events).
  Alarm threshold 0.35 at 15 minutes (cross-validation, #112); 0.04 and 0.15 at 5 and 10
  minutes (tuning days, #107).
- Warnings 15 minutes ahead:

  | Warning from | Events warned | Alarms right | False alarms a day |
  |---|---|---|---|
  | alert at 75 C (today) | 0% | - | 0 |
  | alert at 70 C | 95.0% | 50.4% | 1,471 |
  | alert at 72 C | 91.0% | 58.1% | 1,106 |
  | warning classifier | 88.1% | 79.5% | 373 |

  The classifier warns 88% of crossings, 74% at least 5 minutes ahead (median lead 14
  minutes), with a quarter of the 70 C alert's false alarms (about 0.4 per node per day).
- At 5 and 10 minutes: 93.9% and 92.5% of events warned, 50.3% and 71.4% of alarms right.
- Forecast error beats persistence at every horizon (15 min: 1.366 against 1.390 C;
  5 min: 0.981 against 1.036 C), meeting N1, but not when the node is hot (15 min: 1.692
  against 1.524 C). Forecasts are not used to raise warnings: they warn under 10% of
  events.
- At each job start (831,349 starts, 1.3% went hot): average precision 0.396 with job inputs,
  0.333 without, 0.051 for the temperature now. Flagging enough starts to catch half the hot
  ones, 45.6% of flags are right with job inputs, 18.3% without.
- The results are in line with cross-validation: the test period does not undo any of the
  earlier findings.
- Running notes: about 2 hours of scoring on this machine. The workspace restarted twice
  during the run; predictions are kept on disk block by block, so the run resumed rather than
  restarted. Scoring then ran out of memory once and now scores one model at a time (the
  predictions themselves were unchanged; made at 24b6eb9, scored at ce58bde).
- M1 (forecasting proof of concept) is complete once this is merged.
- Next: M2, the rule layer (#10) and the dashboard.

## 2026-12-18 (job inputs, experiment 11 of #95)
- Until now the model knew only whether a job was running on a node and for how long. The job
  table also records what each job asked for, all known when it starts: nodes, GPUs per node,
  time limit, partition and QoS. These are now kept (`gpus_per_node` parsed from
  `tres_per_node`) and laid out per node and minute (`cassandra.data.job_features`), with
  the most recently started job describing a shared node. Job-array ids are pseudonymised
  like job ids; no user information is used.
- A first look over 700,000 jobs: jobs on one node pushed GPU 0 to 75 C 0.7% of the time,
  jobs on more than 16 nodes 17% of the time.
- Job arrays are only recorded from December 2021, so the sibling inputs (how hot finished
  jobs of the same array ran) were empty in folds 1-3 and set to 0 there.
- Check 1, at each job start: will the node reach 75 C in the job's first hour? 676,444 starts
  in the four folds, 0.9% went hot.

  | Score at the start | ROC AUC | Average precision |
  |---|---|---|
  | temperature now | 0.667 | 0.094 |
  | classifier, current inputs | 0.703 | 0.128 |
  | classifier + job inputs | 0.760 | 0.189 |

  Flagging the riskiest starts to catch 1 in 5 hot ones, about 45% of flags are right with
  job inputs against about 15% without. Catching most hot starts still means many flags.
- Check 2, the usual minute-by-minute warning, 15 minutes ahead: no meaningful difference
  (at 0.30: 83.2% of events warned against 84.3%, 80.7% of alarms right against 79.4%, 262
  false alarms a day against 285; best F1 0.819 against 0.818). Once a job is running, its
  effect is already in the node's own readings.
- Proposed: keep the minute-by-minute warning as it is, and add the job-start classifier for
  the rule layer's hold decision, where the job inputs help.
- Next: the final test run (#103).

## 2026-12-17 (a year of extra training data, experiment 10 of #95)
- Added October 2020 to March 2021 (GPU 0 temperature covered for 76-98% of node-minutes;
  March 2021 only 4 days). April to August 2021 were not downloaded: the timeline reads
  them as missing (`config.NO_DATA_MONTHS`), and samples are only drawn where readings exist.
- Job tables for October and November 2020 and February 2021 are incomplete (November 2020:
  a job on 28% of node-minutes, and node power almost the same with or without one); March
  2021 has none. Those months' job inputs are marked unknown rather than idle.
- Four versions on the four cross-validation folds, 15 minutes ahead at 75 C, each from
  500,000 sampled node-minutes; both networks may train for up to 20 passes. Pooled, at each
  version's best threshold:

  | Version | Events warned | Alarms right | False alarms a day |
  |---|---|---|---|
  | gradient boosting | 84.4% | 79.3% | 286 |
  | gradient boosting + a year | 85.2% | 76.7% | 326 |
  | TCN | 69.0% | 70.7% | 409 |
  | TCN + a year | 76.3% | 70.2% | 441 |

- The extra year helps the network (7 points more events warned; best F1 0.730 against
  0.692) but it stays well behind gradient boosting (0.818). Gradient boosting does slightly
  worse with the extra year (F1 0.807): more false alarms, likely from older, different
  workloads and the gaps in job information.
- Gradient boosting as now reproduces the cross-validation result at the same threshold
  (0.35: 83.0% warned, 80.6% right, 265 false alarms a day).
- Proposed for the final model (#103): gradient boosting, trained on October 2021 to
  10 January 2022, current inputs.
- Running notes: the first two runs ran out of memory when the network's sensor scaling
  read the whole year at once; it now reads in blocks, with identical results on #102's
  periods.
- Next: the final test run (#103).

## 2026-12-13 (neural network sequence model, experiment 9 of #95)
- A temporal convolutional network (four causal layers, 32 channels, dilations 1-8) reads
  the last 31 minutes of the 7 raw sensors, each scaled with the training months' mean and
  spread, plus a missing-reading flag per sensor. It is trained on the same sampled
  node-minutes and labels as gradient boosting, with up to 8 passes and the last 10% of the
  training period held out to choose when to stop. Tests check that it uses only past
  readings and that scoring a whole month in one pass equals scoring each window.
- Pooled over the four folds, 15 minutes ahead at 75 C, at each model's best threshold:
  - gradient boosting: 82.9% of events warned, 80.6% of alarms right, 264 false alarms a day;
  - TCN: 65.7%, 71.4%, 380.
- Gradient boosting is ahead along the whole trade-off curve.
- The gap closes as training data grows: fold 1 (September only) 25.7% against 68.7% of
  events warned; fold 4 (October to December) 89.4% against 89.3%, with 80.7% of alarms
  right against 83.5%.
- In folds 3 and 4 the held-out loss was still falling at the 8-pass limit, so the network
  was not fully trained.
- Because the network improves with more data, it gets one more attempt before the final
  model is chosen: October 2020 to March 2021 added, and trained for longer (#120). Until
  then gradient boosting stays the model to beat.
- Running notes: CPU only, about 11 s per pass over 500,000 windows. The first full run ran
  out of memory starting fold 4; training now indexes the data in batches instead of
  copying it, and each finished fold is saved so an interrupted run resumes.
- Next: the network with a year of training data (#120), then the final test run (#103).

## 2026-12-13 (shared vs per-rack and per-group models, experiment 8 of #95)
- Four versions on the four cross-validation folds, 15 minutes ahead at 75 C, all from the
  same 500,000 sampled node-minutes:
  - one shared model (as now);
  - one model per rack (49);
  - one model per group, with nodes split into quartiles by mean GPU 0 temperature in
    training;
  - one shared model plus two node-profile inputs (the node's mean temperature and share
    of minutes at 70 C or more in training).
- A rack or group with fewer than 20 threshold crossings, or an input missing in all its
  rows, uses the shared model. Up to 19 racks per fold (mostly September); no groups.
- Pooled, at each version's best threshold:

  | Version | Events warned | Alarms right | False alarms a day |
  |---|---|---|---|
  | shared | 82.9% | 80.6% | 264 |
  | per rack | 76.7% | 72.2% | 394 |
  | per group | 81.6% | 78.6% | 295 |
  | shared + node profile | 74.3% | 75.7% | 303 |

- The shared model is best along the whole trade-off curve, and has the lowest forecast
  error in every fold but one (node profile in fold 4: 1.027 against 1.030 C).
- Splitting leaves each model with fewer examples (about 10,000 per rack), which costs
  more than any difference between racks gains. The node profile from earlier months does
  not carry over: a node's workload, and so its temperature, changes from month to month.
- Proposed: keep one shared model.
- The first run stopped in fold 3: one group had a single crossing, too few for the
  classifier's internal validation split. Fixed by the 20-crossing minimum above.
- Next: the sequence model (#102), then the final test run (#103).

## 2026-12-12 (rack and neighbour inputs, experiment 7 of #95)
- Rack layout: the dataset authors publish it (ExaData repository,
  `documentation/racks_spatial_distribution.md`). 49 racks of 20 nodes in three rows, lower
  node numbers lower in the rack, using the same anonymised node IDs as the data. Checked
  against inlet air: for 90.3% of nodes the most similar node is in the same rack. Inferring
  racks (#98) was closed as not needed.
- 8 optional rack inputs (`FeatureBuilder(rack=True)`):
  - the rest of the rack's average and hottest GPU temperature, and how fast it is heating;
  - the rack's average power;
  - the nodes directly above and below;
  - the racks beside it in the row;
  - the node's height in the rack.
- Compared over the four cross-validation folds, 15 minutes ahead at 75 C, same samples and
  settings. No meaningful difference:
  - at 0.35: 83.0% of events warned against 82.9%, 80.7% of alarms right against 80.6%,
    263 false alarms a day against 264;
  - forecast error within 0.02 C in every fold.
- The node's own readings already carry what the neighbours add: a node heats because of its
  own job far more than because of the rack around it.
- The input comparison (`extra_inputs.py`) now runs for either set of inputs
  (`--inputs rack`). The extra-inputs report is reproduced unchanged from its saved results.
- Proposed: no rack inputs in the final model.
- Next: per-node and per-rack models (#101), then the sequence model (#102).

## 2026-12-11 (cooling change, experiment 6 of #95)
- The change happened around 11:00 UTC on 29 November 2021 (fleet inlet air rose from about
  19.5 to 22 C within two hours).
- Three versions, 15 minutes ahead at 75 C, checked on 25 days after the change in two folds
  (17-31 December; 1-10 January), same sample size, settings and seed:
  - trained from 1 October (as now);
  - trained only on data after the change;
  - trained from 1 October with an input saying which cooling setup a minute belongs to.
- Supply air temperature was not added: node inlet air temperature, which moved with it, is
  already an input in every version.
- At the same alarm threshold (0.25):
  - from 1 October: 89.2% of events warned, 79.5% of alarms right, 397 false alarms a day;
  - after the change only: 86.9%, 80.3%, 374;
  - with the cooling-setup input: 88.8%, 80.1%, 381.
- Training only after the change gives a slightly smaller forecast error (1.191 against 1.218
  C in late December, 1.018 against 1.030 C in early January) but warns about 2 points fewer
  events. The cooling-setup input changes the balance slightly; its best F1 (0.842) is level
  with training from 1 October (0.841).
- Conclusion: mixing the two cooling setups does not hurt the warnings. Keep training from
  1 October with no extra input.
- Next: the remaining experiments in #95 (#98, #99, #101, #102), then the final test run
  (#103).

## 2026-12-11 (extra inputs, experiment 5 of #95)
- New data: the node's other three GPU temperatures and GPU 0 memory temperature (IPMI), and
  each GPU's power use and clock speed (Ganglia). The Ganglia files are 23 GB, so
  `scripts/reduce_ganglia.py` averages them into one-minute grids where they were extracted
  (1.6 GB) and `python -m cassandra.data.ganglia` puts them in place.
- Ganglia uses the same node numbers as IPMI, but numbers the GPUs differently. Matched by
  correlating each GPU's power with each temperature (0.94-0.97): Ganglia Gpu0, Gpu1, Gpu2,
  Gpu3 = IPMI gpu0, gpu1, gpu3, gpu4. GPU 0 power against GPU 0 temperature: 0.965.
- Ganglia coverage: 89-99% of minutes from October to January, 67% in September, 43% in
  February.
- 12 extra features, off by default (`FeatureBuilder(extra=True)`). Compared over the four
  cross-validation folds, 15 minutes ahead at 75 C, same samples and settings:
  - At the same alarm threshold the extra inputs do slightly better on every measure, e.g.
    at 0.35: 83.5% of events warned (82.9% without), 81.2% of alarms right (80.6%), 256
    false alarms a day (264). The pooled best threshold moves from 0.35 to 0.30.
  - More events warned in all four folds (+1.3 to +3.2 points); forecast error unchanged
    (within 0.01 C in every fold).
  - The current-inputs results match `cross_validation.md` exactly.
- The gain is small, about the size of the differences sampling alone produced in #111.
  February, inside the test period, has Ganglia data for only 43% of minutes, and a live
  site would need the Ganglia feed as well as IPMI.
- Open for review: whether the final model (#103) uses the extra inputs.
- Next: cooling change (#97).

## 2026-12-06 (time-series cross-validation, experiment 4 of #95)
- Four folds, each training fresh models on earlier months and checking a later month:
  September -> October, October -> November, October-November -> December, October-December
  -> 1-10 January. 102 days checked in all, against 10 on the tuning days alone. Warning
  counts are added up across folds and the threshold chosen on the pooled results.
- 15 minutes ahead, pooled:
  - 75 C (15,626 events): classifier warns 82.9% of events with 80.6% of alarms right and
    264 false alarms a day; the alert at 70 C warns 80.0% with 55.0% right and 930 a day.
  - 78 C (2,337 events): classifier 56.4% warned, 65.5% right; alert at 73 C 51.1%, 9.0%.
  - 80 C (1,367 events): classifier 64.6% warned, 68.9% right; alert at 75 C warns more
    (70.4%) but only 6.6% of its alarms are right.
- At 75 C the classifier is steady across folds (76-84% of alarms right). Fold 1, trained on
  patchy September alone, warns least (68.7%); folds after the cooling change warn ~90%.
  The forecast beats persistence in folds 2-4 but not fold 1 (1.295 against 1.213 C).
- The pooled best threshold at 75 C is 0.35, against 0.25 chosen on the tuning days alone;
  10 days were too few to pin it down. 78 and 80 C still warn far fewer events than 75 C.
- Proposed: 75 C stays the warning level, and the threshold for the final model (#103) is taken
  from the pooled curve rather than the tuning days.
- Commit references in the earlier results files updated.
- Next: extra GPU inputs (#100).

## 2026-12-06 (more training data, experiment 3 of #95)
- September 2021 added to the processed data. It is patchy: 733 of 980 nodes report GPU
  readings and there is almost no data from 14 to 22 September (50% coverage overall). It is
  cool (0.07% of minutes at 75 C) and its room air (22.6 C) is closer to the post-November
  level than to October's.
- Three versions of the training data scored on the tuning days: October to December
  (current); September to December with the same 500,000 samples; September to December with
  a third more samples. 15 minutes ahead:
  - forecast error 1.030 / 1.033 / 1.030 C;
  - events warned 93.3% / 93.7% / 94.1%, alarms right 82.0% / 80.7% / 80.4%, false alarms
    313 / 344 / 351 a day.
  September makes no meaningful difference to the forecast and slightly raises false alarms.
- Decision: models keep training from 1 October 2021. September stays in the processed data
  because it gives the cross-validation (#112) an extra fold (train September, check October).
- Noise floor: the "current" version differs slightly from `evaluation_tune.md` (e.g. 93.3%
  against 92.8% events warned, 313 against 298 false alarms a day) because adding September
  moved the start of the timeline and so changed which minutes the seeded sampler drew. This
  shows how much results move from sampling alone (about 0.002 C of error, half a point of
  events warned, about 15 false alarms a day); an experiment has to beat that to count. The
  cross-validation will make such comparisons firmer.
- Next: time-series cross-validation (#112).

## 2026-12-06 (threshold study, experiment 2 of #95)
- Question: is 75 C the right level to warn about? It was set in Assessment 001 as roughly
  the 99th percentile of readings. NVIDIA's V100 limits are higher: thermal qualification
  80 C, maximum operating 83 C, slowdown 87 C, shutdown 90 C.
- In the data, GPUs appear to be held at around 76-77 C: monthly crossings at 78 C are about
  a tenth of those at 75 C (e.g. 354 against 7,936 in March 2022) and 83 C is almost never
  reached. The cause (cooling or the GPU's own control) cannot be confirmed from this data.
- The warning classifier was retrained for 78 C and 80 C with the same settings and sample.
  On the tuning days there are only 43 events at 78 C and 16 at 80 C (1,353 at 75 C), so the
  stricter results rest on very few events. At 78 C the classifier warned about 33% of events;
  at 80 C about 81% (13 of 16) with about 3 false alarms a day. A simple alert 5 C below each
  stricter level is useless: under 1% of its alarms are right.
- Decision: keep 75 C. It has enough events to tune and evaluate reliably, sits just below the
  level GPUs are held at, and leaves a margin below the hardware limits. The reasoning is now
  in `config.py` and the README.
- The 80 C result is promising but too thin to rely on. The test period has more 80 C events
  (about 300), so the final run (#103) can report it as a secondary result.
- Next: extra inputs (#100), which needs Ganglia and extra IPMI files from the archives.

## 2026-12-05 (error analysis, experiment 1 of #95)
- Experiments now run on one branch, `feature/95-experiments`, with one PR per experiment so
  each attempt is reviewed as it happens (noted in CLAUDE.md).
- Repeat alarms: 90% of the classifier's alarms come on nodes that were at 75 C in the hour
  before, i.e. nodes hovering around the limit. If a node only raises a new alarm after 10
  minutes without a warning, alarms fall from about 1,700 to 440 a day across the fleet
  (false alarms from about 300 to 76) with the same share right and the same events warned.
  This belongs in the rule layer (#10), not the model.
- False alarms are mostly near misses: 77% peaked at 73-75 C within 15 minutes.
- Missed events (97 of 1,353) are different from warned ones: they start cooler (median
  63.5 C against 73.0 C fifteen minutes before) and rise fast (median 12 C in 15 minutes)
  while node power barely changes (median 33 W). Job starts are not the main cause (10% of
  misses against 14% of warned events). Ten nodes account for 55% of all misses.
- Forecast errors are largest after big power changes and in a job's first 15 minutes,
  where the model is barely better than persistence (3.00 against 3.11 C). On idle nodes it
  is worse than persistence (1.70 against 1.47 C). Error is spread fairly evenly over nodes:
  the worst 10% of nodes hold 15% of the error.
- What this suggests for the next experiments, in order:
  1. Extra inputs (#100): the misses heat fast without a node power change, so GPU-level
     power and clock speed (Ganglia) and the node's other GPUs are the most direct gap.
  2. Node behaviour (#101, #98-#99): misses cluster on ten nodes, so per-node information
     or neighbour and rack effects may explain them.
  3. Cooling change (#97): cheap to try; not pointed to directly by these results.
- Next: experiment 2, extra inputs (#100). It needs Ganglia GPU power and clock files and
  the other GPU temperatures extracted from the archives.

## 2026-12-04 (warning classifier)
- The processed data was rebuilt from the raw archives in a fresh environment. The data
  summary, job summary, forecaster tuning and evaluation came out the same to every
  reported decimal place (only run times differ), so the pipeline reproduces from raw. A new pseudonymisation key was
  generated, so job and user pseudonyms differ from before; no stored result uses them.
- Warning classifier: gradient boosting trained directly on "will this GPU cross 75 C within
  h minutes", using only minutes when the node is below 75 C. Settings chosen by average
  precision on the tuning days; alarm threshold chosen on every node-minute of the tuning
  days by F1 of events warned and alarms that were right.
- At 15 minutes ahead it warns about 92.8% of threshold events (81.8% at least 5 minutes
  early) with 82.6% of alarms right and about 300 false alarms a day across the fleet. An
  alert at 70 C warns about 93.9% but with 52.8% right and about 1,300 false alarms a day,
  so the classifier keeps the same coverage with about a quarter of the false alarms. The
  gradient-boosting forecast warned about 11.5%.
- The trade-off chart (`reports/warning_tradeoff.png`) shows the classifier's curve above
  every baseline at every horizon. The threshold can be moved along it if operators prefer
  fewer alarms.
- Alarms far outnumber events (about 17,000 against 1,353) because nodes hovering near 75 C
  cross it repeatedly; those repeat crossings count as correct alarms but not as new events.
  The same rule applies to every baseline, so the comparison is fair, but the rule layer
  should not raise an alarm on every repeat. To look at in the error analysis (#96).
- Next: experiments in #95, starting with the error analysis (#96).

## 2026-12-01 (evaluation)
- One scoring tool for the whole project, run on every node-minute of the tuning days
  (1-10 January 2022, 1,354 threshold events). The test period stays locked until the final
  run (#103), so experiments cannot be tuned to it.
- Baselines: persistence, trend (carry on the last 5 minutes' rate), today's 75 C alert and
  lower alert levels of 70 C and 72 C.
- Accuracy matches the tuning run: gradient boosting beats persistence at every horizon; the
  trend baseline is much worse than both, so recent slopes overshoot.
- Warnings tell a different story. Today's alert warns about 0% of events in advance. An alert
  at 70 C warns about 94% but raises about 1,300-1,700 false alarms a day across the fleet.
  The gradient-boosting forecast is the opposite: its alarms are almost always right (86-99%)
  but it warns about only 8-12% of events, because a model trained to minimise average error
  predicts cautious changes and rarely forecasts a jump to 75 C.
- This is the case for the warning classifier (#5): train directly on "will it cross 75 C"
  and choose the alarm level on the tuning days, aiming between those two extremes.
- Found while checking the facility data: room cooling changed on 29 November 2021 (air
  conditioners' supply air from about 14 C to 19.5 C and their power from about 70 kW to
  22 kW; node inlet air from about 19 C to 22 C the same day). Set points did not change.
  Tracked as an experiment (#97). Measured room PUE averaged about 1.46.
- Next: warning classifier (#5), then the experiments in #95.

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
