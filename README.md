# Project Cassandra

**Short-term thermal prediction to support proactive workload decisions in HPC systems.**

Cassandra forecasts when a GPU node in a supercomputer is about to overheat, early enough for a
transparent, operator-controlled rule layer to act (hold new work off the node, request cooling,
or flag it) before today's reactive 75 °C threshold alert would fire.

Built for QMUL IOT6000U *Digital Innovation and Product Development*, Assessment 002, using the
public **M100 ExaData** telemetry from CINECA's Marconi100 supercomputer
([Borghesi et al., 2023](https://doi.org/10.1038/s41597-023-02174-3)).

## Why 75 °C
75 °C marks the hottest ~1% of GPU readings. In this data GPUs appear to be held at around
76-77 °C (crossings fall about tenfold above 77 °C), so 75 °C warns as a GPU approaches that
level, with a margin below NVIDIA's V100 limits: thermal qualification 80 °C, maximum operating
83 °C, slowdown 87 °C. Stricter levels (78 °C and 80 °C) were tested and have too few events to
tune or evaluate reliably; see [`reports/threshold_study.md`](reports/threshold_study.md).

## Research question
*To what extent can machine-learning-based thermal prediction support proactive
workload-management decisions in high-performance computing systems?*

## Status
In development. Progress is tracked in GitHub issues and milestones, and in
[`docs/STATUS.md`](docs/STATUS.md).

## Repository layout
```
src/cassandra/
  data/     raw M100 data -> node x minute grids, job tables, pseudonymisation
  ml/       features, models, evaluation, alarm-threshold tuning
  rules/    rule engine: warnings -> actions within operator limits
  replay/   steps through historical data as if it were live
  audit/    tamper-evident audit log
  web/      FastAPI web application for operators
tests/      pytest suite; CI also runs lint, security scans and a build check
docs/       project log and AI usage log
```

## Getting started
```bash
pip install -r requirements-dev.txt
pytest -q --cov        # tests with coverage
ruff check .           # lint
```
The raw data is not included (tens of GB per month, and not ours to redistribute). Monthly archives
are available from Zenodo via the dataset paper above.

## Use of AI
Generative and agentic AI is used in this project, as the assessment brief requires. Code is written
with Anthropic's Claude and reviewed, run and tested by the author before every merge. AI-assisted
commits carry a `Co-Authored-By: Claude` trailer, and each use is recorded in
[`docs/AI_LOG.md`](docs/AI_LOG.md). All results come from running the code on the real data.
