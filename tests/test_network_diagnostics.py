"""Offline tests for confirmed cellular and historical Wi-Fi fields."""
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

    def test_wifi_association_does_not_imply_active_bearer_or_signal(self):
        result = network.network_values({"lastWifi": {"ssid": "Example Wi-Fi",
                                        "lastConnectionTimestamp": "2026-12-08T12:21:15.129766Z",
                                        "strength": -70}, "signal": {"strength": 64}})
        self.assertEqual(result["wifi_network_name"], "Example Wi-Fi")
        self.assertEqual(result["wifi_last_connection"].isoformat(), "2026-12-08T12:21:15.129766+00:00")
        self.assertEqual(result["cellular_signal_strength"], 64)
        self.assertIsNone(result["wifi_signal_strength"])
        self.assertNotIn("network_connection_type", result)

    def test_missing_or_invalid_wifi_fields(self):
        for wifi in (None, [], "invalid", {}, {"ssid": 123}, {"ssid": ""}):
            result = network.network_values({"lastWifi": wifi})
            self.assertIsNone(result["wifi_network_name"])
            self.assertIsNone(result["wifi_last_connection"])
            self.assertIsNone(result["wifi_signal_strength"])
        result = network.network_values({"lastWifi": {"ssid": " Wi-Fi ",
                                        "lastConnectionTimestamp": "invalid"}})
        self.assertEqual(result["wifi_network_name"], " Wi-Fi ")
        self.assertIsNone(result["wifi_last_connection"])

    def test_provisional_wifi_signal_percentage(self):
        for strength in (0, 37, 64.5, 100):
            result = network.network_values({"lastWifi": {"strength": strength},
                                            "signal": {"strength": 91}})
            self.assertEqual(result["wifi_signal_strength"], strength)
            self.assertEqual(result["cellular_signal_strength"], 91)
        for strength in (None, -70, 101, True, "64", float("nan"), float("inf")):
            result = network.network_values({"lastWifi": {"strength": strength},
                                            "signal": {"strength": 91}})
            self.assertIsNone(result["wifi_signal_strength"])
            self.assertEqual(result["cellular_signal_strength"], 91)
