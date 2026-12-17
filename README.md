# HomeBrain Core

**How late can heating start and still reach a comfortable temperature at wake-up?**

HomeBrain Core is an offline Python simulator extracted from a Home Assistant project.
It compares four possible starts, shows how a colder morning changes the forecast,
and measures error against the schedule that actually ran. It sends no device commands.

## Try a morning in 30 seconds

On Python 3.12+ with a system time zone database, run from the source directory.
No account, hardware, dependencies or network connection is needed for the demo.

```sh
python3 demo.py
python3 -m unittest -v
```

For library use, run `python3 -m pip install .` in a virtual environment.
The module is named `homebrain_core`. See [demo.py](demo.py) for the full input schema.

### A synthetic Monday

Five fictional wake times suggest a 07:20–07:40 window. A one-day request
moves wake-up to 07:00. The room starts at 18.3 °C at 03:00. The outdoor
reading is 3 °C below forecast. The daytime target is 20 °C.

| Start | At wake | Colder case | At 07:20 | Heat demand |
|:---|---:|---:|---:|---:|
| 06:30 (scheduled) | 18.34 °C | 18.11 °C | 18.92 °C | 50 min |
| 06:00 | 19.32 °C | 19.09 °C | 19.89 °C | 80 min |
| **05:30** | **20.29 °C** | **20.05 °C** | **20.19 °C** | **90 min** |
| 05:00 | 20.26 °C | 20.02 °C | 20.16 °C | 90 min |

05:30 is the latest start that clears 19.8 °C in the baseline forecast.
If the original schedule runs and the measured temperature is 18.70 °C,
the forecast error is +0.36 °C. The alternative starts remain unobserved.

## Optional local MCP server

A client can launch HomeBrain as a child process over standard input/output.
Use Python 3.12+ from the repository root on macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[mcp]'
.venv/bin/python -m unittest -v
.venv/bin/python -c 'from pathlib import Path; print(Path(".venv/bin/homebrain-mcp").absolute())'
```

For clients using this JSON format, replace the command with the absolute path printed above.
On Windows use the launcher in `.venv\\Scripts`. The client starts the process on demand.

```json
{
  "mcpServers": {
    "homebrain-core": {
      "command": "/absolute/path/to/.venv/bin/homebrain-mcp",
      "args": []
    }
  }
}
```

Try asking *“Using HomeBrain Core's synthetic example, what changes if I wake up at
06:30 instead of 07:00? Explain the choice and the colder case.”*

| Tool | Arguments | Result |
|---|---|---|
| `homebrain_get_status` | `{}` | Version and simulation limits |
| `homebrain_simulate_scenario` | `{"scenario":{}}` | Inputs and complete forecast |
| `homebrain_predict_comfort` | `{"scenario":{"wake":"06:30"}}` | Temperatures at wake and 20 minutes later |
| `homebrain_compare_schedules` | `{"scenario":{}}` | Temperature and heat demand deltas |
| `homebrain_explain_decision` | `{"scenario":{}}` | Rule and margin per candidate |
| `homebrain_preview_intention` | `{"scenario":{},"new_wake":"06:30"}` | Before and after without saving |
| `homebrain_get_recommendations` | `{"scenario":{"outside_c":-8}}` | Latest feasible starts, null when unreachable |
| `homebrain_evaluate_accuracy` | `{"samples":[{"predicted_c":18.34,"observed_c":18.7}]}` | Bias, MAE and RMSE in °C for 1–366 pairs |

Every call is independent. Reuse the same scenario across calls. Defaults match the
demo. The simulation starts at 03:00 on a fictional fixed-offset Monday. Specify
`wake` from 05:00 to 11:40 and `scheduled_start` from 05:00 to 12:00 on the half hour.
Other optional fields are `indoor_c`, `night_c`, `target_c`, `heating` (initial state),
`heating_rate_c_per_h`, `cooling_k_per_h`, `forecast_c` (constant forecast) and
`outside_c` (initial reading for the colder case). No weather or household data is fetched.
The server does not listen on a network port. Client and model providers may process
arguments and results. Use fictional inputs for demonstrations.

## How it works

1. **Estimate a routine.** Pass comparable mornings keyed by ISO date to
   `habit_window`. It uses up to 28 recent samples, a median and a median
   absolute deviation with a ten-minute minimum half-width. Five samples
   are required by default. Separate workdays and weekends yourself.
2. **Resolve a preference.** Use `make_intent` and `accept` with local,
   timezone-aware timestamps. Explicit requests outrank calendar hints,
   then habits. A request expires at home_until. Only automatic two-level
   morning schedules are supported. Clock changes are rejected.
3. **Simulate.** Call `plan` before the earliest candidate and wake-up.
   Supply outdoor points beginning at the simulation time, covering the
   window with gaps of at most 90 minutes. Steps last at most 15 minutes.
   Heat loss scales with the indoor–outdoor difference. Heating input is
   the supplied net warming rate plus loss at a 14 °C reference difference.
   The colder case shifts the forecast by the negative part of the current
   outdoor discrepancy. It is a sensitivity check, not a confidence bound.
4. **Review.** If the target is unreachable, the warmest candidate is flagged
   with `target_reachable=False`. Store the final forecast as `frozen` and
   call `observe` near wake-up. `summary` excludes sampling gaps over eight
   minutes from coverage. `learn` summarizes up to 14 eligible mornings
   without changing the model or the schedule.

## Scope and contributions

This experimental release runs independently of Home Assistant. It contains
no HA adapter, occupancy tracker, persistent store or actuator. Supply your
own calibrated coefficients. Demand minutes cannot establish energy savings.
Results have not been validated across homes. The tests use synthetic inputs.

Contributions are welcome via pull request. Include a small synthetic example
and a regression test. Keep real schedules, exports and device identifiers
out of issues and patches. See [SECURITY.md](SECURITY.md).

Apache-2.0 · Copyright 2026 FollowTheNull and HomeBrain Core contributors.
