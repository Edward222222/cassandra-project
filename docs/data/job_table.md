# Job table: what is used, what is dropped

Source: `year_month=YY-MM/plugin=job_table/metric=job_info_marconi100/a_0.parquet` in each
monthly M100 ExaData archive. One row per Slurm job, 89 columns.

## Processed job list (`jobs.parquet`)

Only these columns are kept, and identifiers are replaced before anything is written:

| Column | Type | From raw column | Notes |
|---|---|---|---|
| `job` | string | `job_id` | Keyed pseudonym (`j_` + 16 hex), HMAC-SHA256 |
| `user` | string | `user_id` | Keyed pseudonym (`u_` + 16 hex), HMAC-SHA256 |
| `job_state` | string | `job_state` | COMPLETED, CANCELLED, FAILED, TIMEOUT, ... |
| `partition` | string | `partition` | Scheduler partition (numeric label in the dataset) |
| `qos` | string | `qos` | Quality-of-service class (numeric label in the dataset) |
| `submit_time` | timestamp UTC | `submit_time` | When the job entered the queue |
| `start_time` | timestamp UTC | `start_time` | When it started running |
| `end_time` | timestamp UTC | `end_time` | When it finished |
| `time_limit_min` | float | `time_limit_str` | Requested time limit in minutes (Slurm format parsed) |
| `num_nodes` | int | `num_nodes` | Nodes requested |
| `nodes` | list[int] | `nodes` | Nodes the job ran on; empty if it never started |

## Job-node rows (`job_nodes.parquet`)

One row per (job, node): `job`, `node`, `submit_min`, `start_min`, `end_min`, `job_state`,
with times as minute indexes on the same timeline as the sensor grids.

## Dropped

Everything else, including `group_id`, `array_job_id`, `alloc_node`, `batch_host`,
`wckey`, `resv_name`, `dependency` and `exit_code`. None are needed by the rule layer,
and several identify users or groups. The raw `job_id` and `user_id` are never written.

## Why re-key identifiers that are already numbers?

The dataset publishers replaced usernames with numbers, but those numbers are identical in
every public copy of M100 ExaData, so a raw `user_id` can be looked up in the public table.
Re-keying with a secret key (kept in `.secrets/`, never in git) breaks that link while still
letting jobs from the same user be grouped.
