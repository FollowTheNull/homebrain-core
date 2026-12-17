"""Morning-only counterfactual forecasts. No HA or actuator dependencies."""

import itertools
from datetime import date, datetime, timedelta


def minutes(value):
    h, m = map(int, value.split(":"))
    if not (0 <= h < 24 and 0 <= m < 60 and value == f"{h:02}:{m:02}"):
        raise ValueError("Expected HH:MM")
    return 60 * h + m


def clock(n):
    return f"{n // 60:02}:{n % 60:02}"


def make_intent(data, now, program):
    day = date.fromisoformat(data["date"])
    wake, end, until = [minutes(data[k]) for k in ("wake", "wake_end", "home_until")]
    if (
        day not in (now.date(), now.date() + timedelta(days=1))
        or not 300 <= wake <= end < until <= 1380
        or end > 720
    ):
        raise ValueError("Invalid morning window")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
        days=(day - now.date()).days
    )
    at = lambda n: midnight + timedelta(minutes=n)
    if (
        now.tzinfo is None
        or at(wake) <= now
        or now.utcoffset() != at(until).utcoffset()
    ):
        raise ValueError("Past wake time or clock change")
    if program["isactive"] is not True or program["thermostat_mode"] != "auto":
        raise ValueError("Expected active automatic schedule")
    key = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][day.weekday()]
    first, second, *_ = program["week"][key]
    if (
        first["start"] != "00:00"
        or first["profile"] != "t1"
        or second["profile"] != "t2"
        or first["end"] != second["start"]
    ):
        raise ValueError("Expected a low to high transition")
    actual = minutes(second["start"])
    base = minutes(data.get("original_start", second["start"]))
    if not (
        actual % 30 == base % 30 == 0
        and 90 <= actual <= base <= actual + 90
        and base <= 720
        and max(base, end) < minutes(second["end"])
    ):
        raise ValueError("Incompatible schedule")
    following = None
    if until > minutes(second["end"]):
        slots = program["week"][key]
        if len(slots) < 3 or slots[2]["start"] != second["end"]:
            raise ValueError("Missing transition after morning")
        third = slots[2]
        if third["profile"] != "t1" or (
            third["end"] != "24:00" and minutes(third["end"]) < until
        ):
            raise ValueError("Unsupported profile after morning")
        following = "t1"
    low, high = [float(program["profiles_c"][k]) for k in ("t1", "t2")]
    if not 5 <= low < high <= 30:
        raise ValueError("Invalid temperature profiles")
    return {
        "date": day.isoformat(),
        "source": data["source"],
        "created": now.isoformat(),
        "wake": clock(wake),
        "wake_end": clock(end),
        "home_until": clock(until),
        "expires": at(until).isoformat(),
        "original_start": clock(base),
        "scheduled_start": clock(actual),
        "scheduled_end": second["end"],
        "following_profile": following,
        "t1": low,
        "t2": high,
        "day": key,
        "priority": {"habit": 1, "calendar": 2, "explicit": 3}[data["source"]],
    }


def accept(old, new, now):
    if (
        old
        and datetime.fromisoformat(old["expires"]) > now
        and old["priority"] > new["priority"]
    ):
        raise ValueError("Higher priority intent is active")
    return new


def plan(intent, now, report, indoor, outside, heating):
    midnight = datetime.fromisoformat(intent["expires"]).replace(hour=0, minute=0)
    stamp = lambda n: midnight + timedelta(minutes=n)
    base = minutes(intent["original_start"])
    actual = minutes(intent["scheduled_start"])
    wake = minutes(intent["wake"])
    end = minutes(intent["wake_end"])
    target = intent["t2"]
    threshold = round(target - 0.2, 2)
    if now >= min(stamp(wake), stamp(base - 90)):
        return {"state": "closed"}
    contract = report["thermal_contract"]
    rate = float(contract["heating_rate_c_per_h"])
    k = float(contract["cooling_k_per_h"])
    if not (
        0.1 <= rate <= 5
        and 0.001 <= k <= 0.2
        and 5 <= indoor <= 35
        and -30 <= outside <= 50
    ):
        raise ValueError("invalid_model_inputs")
    points = [
        (datetime.fromisoformat(p["at"]), float(p["outside_c"]))
        for p in report["baseline_hourly"]
    ]
    if (
        not points
        or points[0][0] != now
        or points[-1][0] < stamp(end)
        or any(not -40 <= x <= 55 for _, x in points)
    ):
        raise ValueError("weather_coverage")
    if any(
        not 0 < (b[0] - a[0]).total_seconds() <= 5400
        for a, b in itertools.pairwise(points)
    ):
        raise ValueError("weather_gaps")
    mismatch = outside - points[0][1]

    # Align to 15-minute boundaries, including exact wake and end points.
    def run(start, offset):
        t = indoor
        on = heating
        heat = 0
        at = now
        values = {}
        j = 0
        while at <= stamp(end):
            if at in (stamp(wake), stamp(end)):
                values[at] = round(t, 2)
            if at == stamp(end):
                break
            while j + 1 < len(points) and points[j + 1][0] <= at:
                j += 1
            ambient = points[j][1] + offset
            nxt = at.replace(second=0, microsecond=0) + timedelta(
                minutes=15 - at.minute % 15
            )
            nxt = min(nxt, stamp(end))
            if at < stamp(wake):
                nxt = min(nxt, stamp(wake))
            dt = (nxt - at).total_seconds() / 60
            setpoint = intent["t1"] if at < stamp(start) else target
            on = t < setpoint + 0.08 if on else t <= setpoint - 0.12
            heat += dt if on else 0
            t += max(
                -0.8,
                min(0.8, ((rate + 14 * k if on else 0) - k * (t - ambient)) * dt / 60),
            )
            at = nxt
        return values[stamp(wake)], values[stamp(end)], round(heat, 1)

    rows = []
    for start in range(base, base - 91, -30):
        a, b, h = run(start, 0)
        stress = run(start, min(0, mismatch))[0]
        rows.append(
            {
                "start": clock(start),
                "wake_c": a,
                "end_c": b,
                "heat_min": h,
                "cold_wake_c": stress,
            }
        )
    ok = [r for r in rows if r["wake_c"] >= threshold]
    best = ok[0] if ok else max(rows, key=lambda r: r["wake_c"])
    planned = next(r for r in rows if r["start"] == clock(actual))
    return {
        "state": "forecast",
        "at": now.isoformat(),
        "start": best["start"],
        "threshold_c": threshold,
        "target_reachable": bool(ok),
        "weather_delta_c": round(mismatch, 2),
        "cold_case_below_threshold": best["cold_wake_c"] < threshold,
        "scheduled": planned,
        "candidates": rows,
        "model_utc": contract["model_updated_utc"],
    }


def observe(session, now, indoor, heating):
    intent = session["intent"]
    if now.date().isoformat() != intent["date"]:
        return
    m = now.hour * 60 + now.minute
    if m < minutes(intent["original_start"]) - 90:
        return
    series = session.setdefault("observations", [])
    if not series or now.timestamp() - series[-1]["ts"] >= 240:
        series.append(
            {"ts": now.timestamp(), "at": now.isoformat(), "c": indoor, "heat": heating}
        )
    for label in ("wake", "wake_end"):
        if 0 <= m - minutes(intent[label]) < 6 and label not in session.get(
            "actual", {}
        ):
            result = {"time": now.isoformat(), "c": indoor}
            for name in ("initial", "frozen"):
                if session.get(name):
                    key = "wake_c" if label == "wake" else "end_c"
                    result[name + "_error_c"] = round(
                        indoor - session[name]["scheduled"][key], 2
                    )
            session.setdefault("actual", {})[label] = result


def summary(session):
    info = {k: v for k, v in session.items() if k not in ("observations", "forecasts")}
    series = session.get("observations", [])
    spans = [(a, (b["ts"] - a["ts"]) / 60) for a, b in itertools.pairwise(series)]
    info.update(
        samples=len(series),
        forecast_count=len(session.get("forecasts", [])),
        heat_min_approx=round(
            sum(dt for a, dt in spans if 0 < dt <= 8 and a["heat"]), 1
        ),
        coverage_min=round(sum(dt for a, dt in spans if 0 < dt <= 8), 1),
    )
    return info


def learn(sessions):
    """One vote per date. Recommendations only, never feed back into control."""
    from statistics import median

    days = {}
    for s in sessions:
        if s["state"] != "expired" or s.get("comparison_requires_review"):
            continue
        wake = s.get("actual", {}).get("wake", {})
        if "frozen_error_c" in wake:
            days[s["intent"]["date"]] = (
                wake["frozen_error_c"],
                s.get("feedback", {}).get("value"),
            )
    values = [days[d] for d in sorted(days)[-14:]]
    votes = [v for _, v in values if v]
    advice = "insufficient_evidence"
    if len(votes) >= 3:
        advice = "mixed"
        for label in ("cold", "hot", "comfortable"):
            if votes.count(label) >= max(3, len(votes) * 0.75):
                advice = label
    return {
        "valid_mornings": len(values),
        "feedback_count": len(votes),
        "comfort_pattern": advice,
        "median_prediction_residual_c": median(e for e, _ in values)
        if len(values) >= 3
        else None,
        "applied_automatically": False,
    }


def habit_window(wakes, minimum=5):
    """Estimate a typical window from comparable days, one HH:MM per date."""
    from statistics import median

    if minimum < 3:
        raise ValueError("At least three mornings required")
    samples = [minutes(wakes[d]) for d in sorted(wakes, key=date.fromisoformat)[-28:]]
    if len(samples) < minimum:
        return None
    center = round(median(samples))
    spread = max(10, round(median(abs(x - center) for x in samples)))
    if center - spread < 300 or center + spread > 720:
        return None
    return {
        "wake": clock(center - spread),
        "wake_end": clock(center + spread),
        "source": "habit",
    }
