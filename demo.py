"""A fictional winter morning. No connection to a home or weather service."""

from datetime import datetime, timedelta

from homebrain_core import accept, habit_window, make_intent, observe, plan


def example():
    now = datetime.fromisoformat("2030-01-14T03:00:00+00:00")
    program = {
        "isactive": True,
        "thermostat_mode": "auto",
        "profiles_c": {"t1": 16, "t2": 20},
        "week": {
            "mon": [
                {"start": "00:00", "end": "06:30", "profile": "t1"},
                {"start": "06:30", "end": "10:00", "profile": "t2"},
            ]
        },
    }
    history = {
        f"2030-01-{day:02d}": wake
        for day, wake in enumerate(["07:30", "07:35", "07:20", "07:25", "09:15"], 1)
    }
    data = {
        "date": now.date().isoformat(),
        "home_until": "09:30",
        **habit_window(history),
    }
    habit = make_intent(data, now, program)
    request = make_intent(
        dict(data, source="explicit", wake="07:00", wake_end="07:20"), now, program
    )
    intent = accept(habit, request, now)
    report = {
        "thermal_contract": {
            "heating_rate_c_per_h": 1.7,
            "cooling_k_per_h": 0.02,
            "model_updated_utc": now.isoformat(),
        },
        "baseline_hourly": [
            {"at": (now + timedelta(hours=i)).isoformat(), "outside_c": 6.0}
            for i in range(6)
        ],
    }
    return intent, now, report, 18.3, 3.0, False


if __name__ == "__main__":
    args = example()
    forecast = plan(*args)
    print("Synthetic morning | explicit wake 07:00 | no device commands")
    print("Start    Wake °C    Cold °C    End °C    Heat min")
    for row in forecast["candidates"]:
        print(
            "{start}    {wake_c:7.2f}    {cold_wake_c:7.2f}   {end_c:7.2f}    {heat_min:7.1f}".format(
                **row
            )
        )
    print(
        "Suggested start:",
        forecast["start"],
        "| reachable:",
        forecast["target_reachable"],
    )
    session = {"intent": args[0], "frozen": forecast}
    observe(session, args[1].replace(hour=7), 18.7, True)
    print(
        "Scheduled wake error (observed minus predicted):",
        session["actual"]["wake"]["frozen_error_c"],
        "°C",
    )
