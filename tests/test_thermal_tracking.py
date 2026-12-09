"""Offline tests for thermal rate learning with simulated 30-second snapshots."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/thermal_tracking.py"
spec = importlib.util.spec_from_file_location("smarttub_thermal_test", path)
thermal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thermal)


class ThermalTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 8, 10, tzinfo=timezone.utc)

    def simulate(self, history, mode="ON", initial=30.0, target=38.0, hours=1):
        for seconds in range(0, hours * 3600 + 1, 30):
            now = self.start + timedelta(seconds=seconds)
            # Temperature only updates every 15 minutes. Repeated polls
            # must not create additional independent temperature samples.
            sample_seconds = seconds // 900 * 900
            water_at = self.start + timedelta(seconds=sample_seconds)
            temp = initial + (1 if mode == "ON" else -1) * sample_seconds / 1800
            history.observe({"online": True, "heater": mode, "setTemperature": target,
                             "fieldsLastUpdated": {"online": now.isoformat()},
                             "water": {"temperature": temp, "temperatureLastUpdated": water_at.isoformat()}}, now)
        return now

    def test_heating_and_eta(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h)
        self.assertEqual(len(h.rates), 4)
        self.assertAlmostEqual(h.rate("ON", now), 2)
        values = h.values(now)
        self.assertAlmostEqual(values["time_to_setpoint"], 180)
        self.assertEqual(values["estimated_ready_time"], now + timedelta(hours=3))
        self.assertIsNone(values["water_cooling_rate"])

    def test_cooling_no_eta(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h, "OFF", 38, 40)
        self.assertEqual(h.rate("OFF", now), 2)
        self.assertIsNone(h.values(now)["time_to_setpoint"])

    def test_restart_retains_rate_not_continuity(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h)
        restored = thermal.ThermalHistory(h.export())
        self.assertEqual(restored.rate("ON", now), 2)
        self.assertIsNone(restored.values(now)["time_to_setpoint"])
        self.assertIsNone(restored.anchor)
        self.assertIsNone(restored.rate("ON", now + timedelta(days=15)))

    def test_poll_gaps_and_stale_data(self):
        h = thermal.ThermalHistory()
        for minutes, temp in ((0, 30), (20, 31), (40, 32)):
            now = self.start + timedelta(minutes=minutes)
            h.observe({"online": True, "heater": "ON", "setTemperature": 38,
                       "fieldsLastUpdated": {"online": now.isoformat()},
                       "water": {"temperature": temp, "temperatureLastUpdated": now.isoformat()}}, now)
        self.assertEqual(h.rates, [])
        h = thermal.ThermalHistory()
        now = self.simulate(h)
        self.assertIsNone(h.values(now + timedelta(minutes=2))["time_to_setpoint"])
        h.disconnect()
        self.assertIsNone(h.values(now)["time_to_setpoint"])

    def test_bad_data_and_target_reached(self):
        h = thermal.ThermalHistory()
        self.assertFalse(h.observe({}, self.start))
        self.assertIsNone(h.values(self.start)["time_to_setpoint"])
        now = self.simulate(h, target=31)
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)
        self.assertIsNone(h.values(now)["estimated_ready_time"])
