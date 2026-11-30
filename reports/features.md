# Features and labels

Generated from a random sample of node-minutes in each period. A crossing means
the node is below 75 C now and reaches it within the horizon.

| Period | Dates | Node-minutes | Crossing within 5 min | 10 min | 15 min |
|---|---|---|---|---|---|
| train_final | 01 Oct 2021 to 10 Jan 2022 | 143,942,400 | 0.23% | 0.32% | 0.36% |
| tune | 01 Jan 2022 to 10 Jan 2022 | 14,112,000 | 0.27% | 0.37% | 0.41% |
| test | 11 Jan 2022 to 31 Mar 2022 | 112,896,000 | 0.30% | 0.39% | 0.43% |

## The 29 features

All use readings at or before the sample minute only.

| Feature | Meaning | Missing (train) | Median (train) | Median (test) |
|---|---|---|---|---|
| `temp` | GPU 0 temperature now (C) | 8.3% | 40.00 | 42.67 |
| `temp_d1` | Change in GPU temperature over the last 1 min | 8.3% | 0.00 | 0.00 |
| `temp_d2` | Change in GPU temperature over the last 2 min | 8.3% | 0.00 | 0.00 |
| `temp_d5` | Change in GPU temperature over the last 5 min | 8.4% | 0.00 | 0.00 |
| `temp_d10` | Change in GPU temperature over the last 10 min | 8.4% | 0.00 | 0.00 |
| `temp_d15` | Change in GPU temperature over the last 15 min | 8.4% | 0.00 | 0.00 |
| `temp_d30` | Change in GPU temperature over the last 30 min | 8.4% | 0.00 | 0.00 |
| `temp_mean5` | Average GPU temperature over the last 5 min | 8.3% | 40.13 | 42.80 |
| `temp_std5` | Variability of GPU temperature over the last 5 min | 8.3% | 0.27 | 0.27 |
| `temp_max30` | Highest GPU temperature in the last 30 min | 8.3% | 42.00 | 44.67 |
| `power` | Node power now (W) | 1.8% | 620.00 | 666.67 |
| `power_d1` | Change in node power over the last 1 min | 1.8% | 0.00 | 0.00 |
| `power_d2` | Change in node power over the last 2 min | 1.8% | 0.00 | 0.00 |
| `power_d5` | Change in node power over the last 5 min | 1.9% | 0.00 | 0.00 |
| `power_d10` | Change in node power over the last 10 min | 1.9% | 0.00 | 0.00 |
| `power_d15` | Change in node power over the last 15 min | 1.9% | 0.00 | 0.00 |
| `power_mean5` | Average node power over the last 5 min | 1.8% | 630.67 | 670.67 |
| `cpu_power` | CPU 0 power now (W) | 1.8% | 52.67 | 54.67 |
| `cpu_power_d5` | Change in CPU power over the last 5 min | 1.9% | 0.00 | 0.00 |
| `fan` | Fan 0 speed now (RPM) | 1.4% | 4366.67 | 4366.67 |
| `fan_d5` | Change in fan speed over the last 5 min | 1.5% | 0.00 | 0.00 |
| `ambient` | Air temperature at the node inlet (C) | 1.4% | 20.87 | 22.80 |
| `vdd_temp` | CPU voltage-regulator temperature (C) | 1.4% | 33.33 | 35.00 |
| `vdd_temp_d5` | Change in voltage-regulator temperature over the last 5 min | 1.5% | 0.00 | 0.00 |
| `cpu_temp` | CPU 0 core temperature (C); often missing | 60.4% | 46.00 | 48.67 |
| `job_running` | 1 if a job is running on the node now | 0.0% | 1.00 | 1.00 |
| `job_age` | Minutes since the current job started (capped at 1 day) | 11.1% | 406.00 | 380.00 |
| `hour_sin` | Time of day (sine) | 0.0% | 0.00 | 0.01 |
| `hour_cos` | Time of day (cosine) | 0.0% | 0.00 | 0.00 |
