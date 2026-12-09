"""Offline tests for UTC period calculations and persistent energy ledger."""
import importlib.util
from datetime import date, timedelta
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/energy.py"
spec = importlib.util.spec_from_file_location("smarttub_energy_test", path)
energy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(energy)


class EnergyTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 8)
        self.raw = [0.226909090909090908, 0.6381818181818181816,
                    0.2585454545454545448, 0.936, 0.4723636363636363632,
                    0.5901818181818181816, 0.2127272727272727264]
        self.buckets = [{"key": f"2026-12-{i:02d}", "value": v}
                        for i, v in enumerate(self.raw, 1)]

    def test_verified_app_values(self):
        daily = energy.parse_buckets(self.buckets, date(2026, 12, 1), self.today, 22)
        monthly = energy.parse_buckets([
            {"key": "2026-12", "value": 3.334909090909090908},
            {"key": "2026-11", "value": 10.4105454545454545448},
        ], date(2026, 11, 1), self.today, 22, monthly=True)
        values = energy.energy_periods(daily, monthly, self.today)
        self.assertAlmostEqual(values["energy_yesterday"], 4.68)
        self.assertAlmostEqual(values["energy_last_7_days"], 73.368)
        self.assertAlmostEqual(values["energy_this_month"], 73.368)
        self.assertAlmostEqual(values["energy_last_month"], 229.032)
        self.assertNotIn("energy_today", values)
        self.assertIsNone(values["energy_last_14_days"])
        self.assertIsNone(values["energy_this_year"])

    def test_current_day_is_not_exposed(self):
        values = energy.energy_periods({"2026-12-07": 4.68, "2026-12-08": 9.0}, {}, self.today)
        self.assertNotIn("energy_today", values)
        self.assertEqual(values["energy_yesterday"], 4.68)
        self.assertIsNone(values["energy_last_7_days"])

    def test_missing_is_not_zero(self):
        values = energy.energy_periods({"2026-12-07": 0.0}, {}, self.today)
        self.assertEqual(values["energy_yesterday"], 0)
        self.assertIsNone(values["energy_last_7_days"])
        self.assertIsNone(energy.energy_periods({}, {}, self.today)["energy_yesterday"])

    def test_explicit_duplicate_and_invalid(self):
        day = {"key": "2026-12-07", "value": 1}
        self.assertEqual(energy.parse_buckets([day, day], date(2026, 12, 1), self.today, 22),
                         {"2026-12-07": 22})
        with self.assertRaises(ValueError):
            energy.parse_buckets([day, {**day, "value": 2}], date(2026, 12, 1), self.today, 22)
        for value in (-1, True, float("nan"), None, "1"):
            with self.assertRaises(ValueError):
                energy.parse_buckets([{**day, "value": value}], date(2026, 12, 1), self.today, 22)

    def test_cumulative_restart_and_signed_corrections(self):
        ledger = energy.EnergyLedger.restore(None, self.today, 22)
        ledger.merge({"2026-12-07": 10, "2026-12-08": 20}, self.today)
        self.assertEqual(ledger.total, 0)
        self.assertEqual(ledger.start, date(2026, 12, 9))
        later = date(2026, 12, 11)
        data = {"2026-12-09": 5, "2026-12-10": 7, "2026-12-11": 8}
        ledger.merge(data, later)
        ledger.merge(data, later)
        self.assertEqual(ledger.total, 12)
        restored = energy.EnergyLedger.restore(ledger.export(), later, 22)
        restored.merge({"2026-12-09": 4}, later)
        self.assertEqual(restored.total, 11)
        self.assertEqual(restored.missing(later), 0)
        with self.assertRaises(ValueError):
            energy.EnergyLedger.restore(ledger.export(), later, 24)

    def test_gap_recovery_and_month_rollover(self):
        ledger = energy.EnergyLedger(date(2026, 10, 1), 22, {"2026-10-01": 3})
        self.assertEqual(ledger.catchup(self.today), (date(2026, 10, 2), date(2026, 11, 2)))
        self.assertEqual(ledger.missing(self.today), (self.today-date(2026, 10, 1)).days-1)
        self.assertEqual(energy.previous_month(date(2027, 1, 1)), date(2026, 12, 1))
        result = energy.energy_periods({}, {"2026-12": 70, "2027-01": 5}, date(2027, 1, 3))
        self.assertEqual(result["energy_last_month"], 70)
        self.assertEqual(result["energy_this_year"], 5)

    def test_fixed_energy_settings(self):
        self.assertEqual(energy.ENERGY_CONVERSION_FACTOR, 22)
        self.assertEqual(energy.ENERGY_POLL_INTERVAL_MINUTES, 60)
        ledger = energy.EnergyLedger.restore(None, self.today, energy.ENERGY_CONVERSION_FACTOR)
        self.assertEqual(ledger.factor, 22)
        incompatible = ledger.export()
        incompatible["factor"] = 24
        with self.assertRaises(ValueError):
            energy.EnergyLedger.restore(incompatible, self.today, energy.ENERGY_CONVERSION_FACTOR)
