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

    def simulate(self, history, mode="ON", initial=30.0, target=38.0, hours=1,
                 sample_interval=900, legacy_online=True, rate=2.0):
        for seconds in range(0, hours * 3600 + 1, 30):
            now = self.start + timedelta(seconds=seconds)
            # Temperature only updates every 15 minutes. Repeated polls
            # must not create additional independent temperature samples.
            sample_seconds = seconds // sample_interval * sample_interval
            water_at = self.start + timedelta(seconds=sample_seconds)
            temp = initial + (1 if mode == "ON" else -1) * sample_seconds * rate / 3600
            history.observe({"online": legacy_online, "heater": mode, "setTemperature": target,
                             "lastUpdated": now.isoformat(),
                             "fieldsLastUpdated": {"online": None if legacy_online is None else now.isoformat()},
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
                       "lastUpdated": now.isoformat(),
                       "water": {"temperature": temp, "temperatureLastUpdated": now.isoformat()}}, now)
        self.assertEqual(h.rates, [])
        h = thermal.ThermalHistory()
        now = self.simulate(h)
        self.assertIsNone(h.values(now + timedelta(minutes=6))["time_to_setpoint"])
        h.disconnect()
        self.assertIsNone(h.values(now)["time_to_setpoint"])

    def test_bad_data_and_target_reached(self):
        h = thermal.ThermalHistory()
        self.assertFalse(h.observe({}, self.start))
        self.assertIsNone(h.values(self.start)["time_to_setpoint"])
        now = self.simulate(h, target=31)
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)
        self.assertIsNone(h.values(now)["estimated_ready_time"])

    def test_missing_legacy_online_learns_heating(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h, legacy_online=None)
        self.assertAlmostEqual(h.rate("ON", now), 2)
        self.assertEqual(len(h.rates), 4)

    def test_sparse_cooling_samples(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h, "OFF", 39, 26, hours=10,
                            sample_interval=4 * 3600, legacy_online=None, rate=0.1)
        self.assertEqual(len(h.rates), 2)
        self.assertAlmostEqual(h.rate("OFF", now), 0.1)
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)
        self.assertIsNone(h.values(now)["estimated_ready_time"])

    def test_stale_status_and_explicit_offline(self):
        h = thermal.ThermalHistory()
        now = self.start
        p = {"online": None, "heater": "ON", "setTemperature": 39,
             "lastUpdated": (now - timedelta(hours=7)).isoformat(),
             "water": {"temperature": 32, "temperatureLastUpdated": now.isoformat()}}
        h.observe(p, now)
        self.assertEqual(h.learning_status, "missing_or_stale_spa_status")
        self.assertIsNone(h.anchor)
        p.update(online=False, lastUpdated=now.isoformat())
        h.observe(p, now)
        self.assertEqual(h.learning_status, "spa_reports_offline")
        self.assertIsNone(h.anchor)

    def test_realistic_cached_temperature_target_reached(self):
        h = thermal.ThermalHistory()
        now = self.start
        h.observe({"online": None, "fieldsLastUpdated": {"online": None},
                   "heater": "OFF", "setTemperature": 26,
                   "lastUpdated": (now - timedelta(minutes=15)).isoformat(),
                   "water": {"temperature": 38, "temperatureLastUpdated":
                             (now - timedelta(hours=2, minutes=15)).isoformat()}}, now)
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)
        self.assertEqual(h.rates, [])
        self.assertIsNone(h.values(now)["estimated_ready_time"])

    def test_disconnect_breaks_continuity(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h, legacy_online=None)
        before = list(h.rates)
        h.disconnect()
        now += timedelta(minutes=30)
        h.observe({"heater": "ON", "lastUpdated": now.isoformat(),
                   "water": {"temperature": 35, "temperatureLastUpdated": now.isoformat()}}, now)
        self.assertEqual(h.rates, before)
        self.assertEqual(h.diagnostics()["thermal_rejection_counts"]["operational_poll_failed"], 1)
