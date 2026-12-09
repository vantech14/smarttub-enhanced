"""Offline tests for confirmed cellular fields and provisional network sensors."""
import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/network_diagnostics.py"
spec = importlib.util.spec_from_file_location("smarttub_network_test", path)
network = importlib.util.module_from_spec(spec)
spec.loader.exec_module(network)


class NetworkTests(unittest.TestCase):
    def test_confirmed_fields(self):
        result = network.network_values({
            "signal": {"strength": 37, "quality": 45, "networkName": "Vodafone",
                       "country": "UK", "updateAt": "2026-12-08T05:51:11.409Z"},
            "lastWifi": None,
        })
        self.assertEqual(result["cellular_signal_strength"], 37)
        self.assertEqual(result["cellular_signal_quality"], 45)
        self.assertEqual(result["network_operator"], "Vodafone")
        self.assertEqual(result["network_country"], "UK")
        self.assertEqual(result["signal_last_updated"].isoformat(), "2026-12-08T05:51:11.409000+00:00")
        self.assertNotIn("network_connection_type", result)
        self.assertIsNone(result["wifi_network_name"])

    def test_invalid_and_missing_values(self):
        for properties in ({}, {"signal": None}, {"signal": "invalid"}):
            self.assertTrue(all(v is None for v in network.network_values(properties).values()))
        result = network.network_values({"signal": {"strength": -1, "quality": True,
                                          "updateAt": "invalid", "networkName": ""}})
        self.assertTrue(all(v is None for v in result.values()))
        self.assertIsNone(network.percentage(101))
        self.assertIsNone(network.percentage(float("nan")))
        self.assertEqual(network.percentage(0), 0)
        self.assertEqual(network.percentage(100), 100)
        self.assertIsNone(network.timestamp("2026-12-08T05:51:11"))

    def test_unknown_wifi_schema_is_not_guessed(self):
        result = network.network_values({"lastWifi": {"ssid": "example", "strength": -70}})
        self.assertIsNone(result["wifi_network_name"])
        self.assertIsNone(result["wifi_signal_strength"])
        self.assertNotIn("network_connection_type", result)
