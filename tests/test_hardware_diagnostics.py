"""Offline tests for hardware diagnostic values and polling options."""
import importlib.util
from datetime import timedelta
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/hardware_diagnostics.py"
spec = importlib.util.spec_from_file_location("smarttub_hardware_test", path)
hardware = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hardware)


class HardwareTests(unittest.TestCase):
    def test_observed_uptime_seconds(self):
        values = hardware.uptime_values({
            "uptime": {"system": 11384533, "connection": 11382647, "tubController": 11380268},
            "powerStatus": "DC", "freeMemory": 2528928,
        })
        self.assertEqual(values, {"module_uptime": 11384533, "network_uptime": 11382647,
                                  "controller_uptime": 11380268})

    def test_missing_invalid_and_reset(self):
        for raw in (None, {}, {"uptime": None}, {"uptime": "unknown"}):
            self.assertTrue(all(v is None for v in hardware.uptime_values(raw).values()))
        self.assertEqual(hardware.uptime_values({"uptime": {"system": 0, "connection": -1,
                         "tubController": True}}),
                         {"module_uptime": 0, "network_uptime": None, "controller_uptime": None})
        self.assertIsNone(hardware.uptime_values({"uptime": {"system": float("inf")}})["module_uptime"])

    def test_polling_is_opt_in(self):
        self.assertIsNone(hardware.hardware_interval({}))
        self.assertIsNone(hardware.hardware_interval({hardware.OPTION_HARDWARE: False}))
        self.assertIsNone(hardware.hardware_interval({hardware.OPTION_HARDWARE: "on"}))
        self.assertEqual(hardware.hardware_interval({hardware.OPTION_HARDWARE: True}), timedelta(minutes=15))
        for minutes in (5, 15, 30, 60):
            self.assertEqual(hardware.hardware_interval({hardware.OPTION_HARDWARE: True,
                             hardware.OPTION_HARDWARE_INTERVAL: minutes}), timedelta(minutes=minutes))
        self.assertEqual(hardware.hardware_interval({hardware.OPTION_HARDWARE: True,
                         hardware.OPTION_HARDWARE_INTERVAL: 1}), timedelta(minutes=15))
