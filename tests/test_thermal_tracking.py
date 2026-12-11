"""Offline tests for thermal rate learning with simulated 30- and 60-second snapshots."""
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
                 sample_interval=900, legacy_online=True, rate=2.0, poll_seconds=30):
        for seconds in range(0, hours * 3600 + 1, poll_seconds):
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

    def test_minute_polling_uses_distinct_samples(self):
        for mode in ("ON", "OFF"):
            history = thermal.ThermalHistory()
            now = self.simulate(history, mode, poll_seconds=60)
            self.assertEqual(history.observation_counts["distinct_water_samples"], 5)
            self.assertEqual(len(history.rates), 4)
            self.assertAlmostEqual(history.rate(mode, now), 2)
            history.status_at = now - timedelta(minutes=61)
            self.assertIsNone(history.values(now)["time_to_setpoint"])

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
        self.assertEqual(len(h.rates), 1)
        self.assertAlmostEqual(h.rate("OFF", now), 0.1)
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)
        self.assertIsNone(h.values(now)["estimated_ready_time"])

    def test_stale_status_and_explicit_offline(self):
        h = thermal.ThermalHistory()
        now = self.start
        p = {"online": None, "heater": "ON", "setTemperature": 39,
             "lastUpdated": (now - timedelta(hours=49)).isoformat(),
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

    def observe(self, h, seconds, temp, sample_seconds, mode, status_seconds=None):
        now = self.start + timedelta(seconds=seconds)
        at = self.start + timedelta(seconds=sample_seconds)
        status = self.start + timedelta(seconds=seconds if status_seconds is None else status_seconds)
        h.observe({"online": None, "heater": mode, "setTemperature": 39,
                   "lastUpdated": status.isoformat(),
                   "water": {"temperature": temp, "temperatureLastUpdated": at.isoformat()}}, now)
        return now

    def test_summer_cooling_one_half_degree_over_twelve_hours(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 12 * 3600 + 1, 30):
            final = seconds == 12 * 3600
            now = self.observe(h, seconds, 38.5 if final else 39,
                               seconds if final else 0, "OFF", 0 if not final else seconds)
        self.assertEqual(len(h.rates), 1)
        self.assertAlmostEqual(h.rate("OFF", now), 0.5 / 12)
        self.assertTrue(h.diagnostics()["cooling_rate_provisional"])

    def test_heating_cycle_ends_on_final_temperature_poll(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 3601, 30):
            temp, at = (37.5, 0) if seconds < 1800 else (38.0, 1800) if seconds < 3600 else (39.0, 3600)
            now = self.observe(h, seconds, temp, at, "ON" if 300 <= seconds < 3600 else "OFF")
        self.assertEqual(len(h.rates), 2)
        self.assertAlmostEqual(h.rate("ON", now), 1.5)
        self.assertEqual(h.mode, "OFF")
        self.assertEqual(h.values(now)["time_to_setpoint"], 0)

    def test_passive_warming_excluded_from_heating(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 3601, 30):
            now = self.observe(h, seconds, 37.5 if seconds < 3600 else 38,
                               0 if seconds < 3600 else 3600, "OFF")
        self.assertIsNone(h.rate("ON", now))
        self.assertEqual(h.rejection_counts["warming_without_sufficient_heater_evidence"], 1)

    def test_cooling_with_significant_intervening_heat_is_excluded(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 7201, 30):
            now = self.observe(h, seconds, 39 if seconds < 7200 else 38.5,
                               0 if seconds < 7200 else 7200,
                               "ON" if 1800 <= seconds < 3600 else "OFF")
        self.assertIsNone(h.rate("OFF", now))
        self.assertEqual(h.rejection_counts["cooling_with_intervening_heating"], 1)

    def test_unchanged_distinct_samples_keep_reference(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 3601, 30):
            at = seconds // 900 * 900
            now = self.observe(h, seconds, 39 if seconds < 3600 else 38.5, at, "OFF")
        self.assertEqual(len(h.rates), 1)
        self.assertAlmostEqual(h.rate("OFF", now), 0.5)

    def test_delayed_sample_not_attributed_to_new_heater_state(self):
        h = thermal.ThermalHistory()
        for seconds in range(0, 3631, 30):
            now = self.observe(h, seconds, 38 if seconds < 3630 else 38.5,
                               0 if seconds < 3630 else 3600, "ON" if seconds == 3630 else "OFF")
        self.assertIsNone(h.rate("ON", now))
        self.assertEqual(h.last_interval["observed_heater_on_seconds"], 0)

    def test_unknown_heater_allows_net_cooling_not_heating_eta(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h, mode=None, initial=39, target=40, rate=2)
        self.assertAlmostEqual(h.rate("OFF", now), 2)
        self.assertIsNone(h.values(now)["time_to_setpoint"])

    def test_old_temperature_does_not_produce_live_eta(self):
        h = thermal.ThermalHistory()
        now = self.simulate(h)
        for seconds in range(3630, 4 * 3600 + 1, 30):
            now = self.observe(h, seconds, 32, 3600, "ON")
        self.assertIsNotNone(h.rate("ON", now))
        self.assertIsNone(h.values(now)["time_to_setpoint"])
