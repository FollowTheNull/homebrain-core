import unittest
from datetime import timedelta
from zoneinfo import ZoneInfo

from demo import example
from homebrain_core import (
    accept,
    habit_window,
    learn,
    make_intent,
    minutes,
    observe,
    plan,
    summary,
)


class Morning(unittest.TestCase):
    def setUp(self):
        self.intent, self.now, self.report, *self.inputs = example()

    def forecast(self):
        return plan(self.intent, self.now, self.report, *self.inputs)

    def test_latest_feasible(self):
        result = self.forecast()
        self.assertEqual(result["start"], "05:30")
        self.assertEqual(result["scheduled"]["wake_c"], 18.34)
        self.assertEqual(len(result["candidates"]), 4)
        self.assertTrue(result["target_reachable"])

    def test_unreachable(self):
        self.inputs[0] = 12
        self.assertFalse(self.forecast()["target_reachable"])

    def test_cold_stress(self):
        self.inputs[1] = -8
        self.assertTrue(self.forecast()["cold_case_below_threshold"])

    def test_closed(self):
        self.now = self.now.replace(hour=5)
        self.assertEqual(self.forecast(), {"state": "closed"})

    def test_weather_gaps(self):
        del self.report["baseline_hourly"][2]
        with self.assertRaisesRegex(ValueError, "weather_gaps"):
            self.forecast()

    def test_missing_end(self):
        self.report["baseline_hourly"].pop()
        with self.assertRaisesRegex(ValueError, "weather_coverage"):
            self.forecast()

    def test_invalid_rate(self):
        self.report["thermal_contract"]["heating_rate_c_per_h"] = float("nan")
        with self.assertRaises(ValueError):
            self.forecast()

    def test_override_expires(self):
        lower = dict(self.intent, source="habit", priority=1)
        with self.assertRaises(ValueError):
            accept(self.intent, lower, self.now)
        later = self.now.replace(hour=10)
        self.assertEqual(
            accept(
                self.intent,
                dict(lower, expires=(later + timedelta(days=1)).isoformat()),
                later,
            )["priority"],
            1,
        )

    def test_dst(self):
        now = self.now.replace(
            year=2025, month=3, day=29, hour=22, tzinfo=ZoneInfo("Europe/Paris")
        )
        with self.assertRaisesRegex(ValueError, "clock change"):
            make_intent(dict(self.intent, date="2025-03-30"), now, {})

    def test_manual(self):
        with self.assertRaisesRegex(ValueError, "automatic"):
            make_intent(
                self.intent, self.now, {"isactive": True, "thermostat_mode": "manual"}
            )

    def test_time(self):
        for value in ("24:00", "09:60", "6:00"):
            with self.assertRaises(ValueError):
                minutes(value)

    def test_outlier(self):
        self.assertIsNone(habit_window({}))
        history = {f"2030-01-0{i}": "07:00" for i in range(1, 5)}
        history["2030-01-05"] = "11:00"
        self.assertEqual(habit_window(history)["wake"], "06:50")

    def test_observation(self):
        session = {"intent": self.intent, "frozen": self.forecast()}
        for minute in [0, 1, 5, 20]:
            observe(session, self.now.replace(hour=7, minute=minute), 18.7, True)
        self.assertEqual(session["actual"]["wake"]["frozen_error_c"], 0.36)
        self.assertEqual(summary(session)["coverage_min"], 5)
        self.assertEqual(summary(session)["samples"], 3)

    def test_feedback(self):
        sessions = [
            {
                "state": "expired",
                "intent": {"date": f"2030-01-0{i}"},
                "actual": {"wake": {"frozen_error_c": 0.2}},
                "feedback": {"value": "cold"},
            }
            for i in (1, 1, 2, 3)
        ]
        self.assertEqual(learn(sessions)["valid_mornings"], 3)
        self.assertEqual(learn(sessions)["comfort_pattern"], "cold")
        sessions[-1]["comparison_requires_review"] = True
        self.assertEqual(learn(sessions)["comfort_pattern"], "insufficient_evidence")
        self.assertFalse(learn(sessions)["applied_automatically"])
