"""Stateless, local MCP interface to the HomeBrain morning simulator."""

from datetime import datetime, timedelta
from importlib.metadata import version
from statistics import mean
from typing import Annotated, Any

from homebrain_core import clock, make_intent, minutes, plan

try:
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    from pydantic import BaseModel, ConfigDict, Field
except ModuleNotFoundError as exc:
    raise SystemExit(
        "Install the optional MCP extra with python -m pip install '.[mcp]'"
    ) from exc

server = FastMCP(
    "HomeBrain Core",
    instructions="Offline hypothetical mornings only. No sensors, stored history or device commands.",
    log_level="ERROR",
)
readonly = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
Time = Annotated[str, Field(pattern=r"^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$")]


class Scenario(BaseModel):
    """Fictional fixed-offset day, constant forecast from 03:00. Temperatures in Celsius."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)
    wake: Time = Field("07:00", description="05:00 to 11:40. End is 20 minutes later.")
    scheduled_start: Time = Field("06:30", description="05:00 to 12:00 on a half hour.")
    indoor_c: float = Field(18.3, ge=5, le=35)
    forecast_c: float = Field(6, ge=-40, le=55)
    outside_c: float = Field(
        3,
        ge=-30,
        le=50,
        description="Outdoor reading at simulation start, used for cold sensitivity.",
    )
    night_c: float = Field(16, ge=5, lt=30)
    target_c: float = Field(20, gt=5, le=30)
    heating_rate_c_per_h: float = Field(1.7, ge=0.1, le=5)
    cooling_k_per_h: float = Field(0.02, ge=0.001, le=0.2)
    heating: bool = False


def run(s):
    wake, start = minutes(s.wake), minutes(s.scheduled_start)
    if not 300 <= wake <= 700 or not 300 <= start <= 720 or start % 30:
        raise ValueError(
            "Wake must be 05:00–11:40 and schedule 05:00–12:00 on a half hour"
        )
    now = datetime.fromisoformat("2030-01-14T03:00:00+00:00")
    program = {
        "isactive": True,
        "thermostat_mode": "auto",
        "profiles_c": {"t1": s.night_c, "t2": s.target_c},
        "week": {
            "mon": [
                {"start": "00:00", "end": s.scheduled_start, "profile": "t1"},
                {"start": s.scheduled_start, "end": "13:00", "profile": "t2"},
            ]
        },
    }
    intent = make_intent(
        {
            "date": now.date().isoformat(),
            "source": "explicit",
            "wake": s.wake,
            "wake_end": clock(wake + 20),
            "home_until": "12:30",
        },
        now,
        program,
    )
    report = {
        "thermal_contract": {
            "heating_rate_c_per_h": s.heating_rate_c_per_h,
            "cooling_k_per_h": s.cooling_k_per_h,
            "model_updated_utc": now.isoformat(),
        },
        "baseline_hourly": [
            {"at": (now + timedelta(hours=i)).isoformat(), "outside_c": s.forecast_c}
            for i in range(10)
        ],
    }
    return plan(intent, now, report, s.indoor_c, s.outside_c, s.heating)


def decision(f):
    chosen = next(row for row in f["candidates"] if row["start"] == f["start"])
    return {
        "selected": chosen,
        "threshold_c": f["threshold_c"],
        "target_reachable": f["target_reachable"],
        "cold_case_below_threshold": f["cold_case_below_threshold"],
    }


@server.tool(annotations=readonly)
def homebrain_get_status() -> dict[str, Any]:
    """Describe the installed simulator and its limits."""
    return {
        "version": version("homebrain-core"),
        "mode": "simulation",
        "transport": "stdio",
        "device_access": False,
        "persistence": False,
    }


@server.tool(annotations=readonly)
def homebrain_simulate_scenario(scenario: Scenario) -> dict[str, Any]:
    """Run a complete simulation. Pass scenario={} for the synthetic example."""
    return {
        "simulation": True,
        "inputs": scenario.model_dump(),
        "forecast": run(scenario),
    }


@server.tool(annotations=readonly)
def homebrain_predict_comfort(scenario: Scenario) -> dict[str, Any]:
    """Predict temperature at wake and 20 minutes later for the selected start."""
    return {"wake": scenario.wake, **decision(run(scenario))}


@server.tool(annotations=readonly)
def homebrain_compare_schedules(scenario: Scenario) -> dict[str, Any]:
    """Compare four starts against the scheduled wake temperature and demand minutes."""
    f = run(scenario)
    base = f["scheduled"]
    return {
        "scheduled_start": base["start"],
        "candidates": [
            {
                **r,
                "delta_wake_c": round(r["wake_c"] - base["wake_c"], 2),
                "delta_demand_min": round(r["heat_min"] - base["heat_min"], 1),
            }
            for r in f["candidates"]
        ],
    }


@server.tool(annotations=readonly)
def homebrain_explain_decision(scenario: Scenario) -> dict[str, Any]:
    """Explain the latest feasible start or the warmest fallback, including margins."""
    f = run(scenario)
    return {
        **decision(f),
        "reason": "latest_start_meeting_threshold"
        if f["target_reachable"]
        else "no_feasible_start_warmest_fallback",
        "margin_c_by_start": {
            r["start"]: round(r["wake_c"] - f["threshold_c"], 2)
            for r in f["candidates"]
        },
    }


@server.tool(annotations=readonly)
def homebrain_preview_intention(scenario: Scenario, new_wake: Time) -> dict[str, Any]:
    """Compare a temporary wake preference with the original. Neither is stored."""
    changed = Scenario(**{**scenario.model_dump(), "wake": new_wake})
    return {
        "before": homebrain_predict_comfort(scenario),
        "after": homebrain_predict_comfort(changed),
        "applied": False,
    }


@server.tool(annotations=readonly)
def homebrain_get_recommendations(scenario: Scenario) -> dict[str, Any]:
    """Return advisory guidance for baseline and colder conditions. Never changes devices."""
    f = run(scenario)
    cold = next(
        (r["start"] for r in f["candidates"] if r["cold_wake_c"] >= f["threshold_c"]),
        None,
    )
    return {
        "baseline_start": f["start"] if f["target_reachable"] else None,
        "cold_case_start": cold,
        "guidance": "review_model_or_target"
        if not f["target_reachable"]
        else "review_cold_case"
        if f["cold_case_below_threshold"]
        else "baseline_choice_meets_both_thresholds",
        "applied": False,
    }


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    predicted_c: float = Field(ge=-50, le=70)
    observed_c: float = Field(ge=-50, le=70)


@server.tool(annotations=readonly)
def homebrain_evaluate_accuracy(
    samples: Annotated[list[Sample], Field(min_length=1, max_length=366)],
) -> dict[str, Any]:
    """Score paired wake temperatures for schedules actually run. Bias is observed minus predicted."""
    errors = [s.observed_c - s.predicted_c for s in samples]
    return {
        "count": len(errors),
        "bias_c": round(mean(errors), 4),
        "mae_c": round(mean(map(abs, errors)), 4),
        "rmse_c": round(mean(x * x for x in errors) ** 0.5, 4),
    }


def main():
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
