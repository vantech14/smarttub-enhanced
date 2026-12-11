"""Offline API telemetry tests, independent of Home Assistant."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/telemetry.py"
spec = importlib.util.spec_from_file_location("smarttub_telemetry_test", path)
tm = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tm
spec.loader.exec_module(tm)


class TelemetryTests(unittest.TestCase):
    def test_endpoint_sanitization(self):
        self.assertEqual(tm.endpoint_label("PATCH", "spas/private-id/lights/1"), "PATCH lights")
        self.assertEqual(tm.endpoint_label("GET", "accounts/private-id"), "GET accounts")
        self.assertEqual(tm.endpoint_label("GET", "spas/private-id/secret"), "GET other")

    def test_totals_and_auth(self):
        with patch.object(tm, "monotonic", return_value=120):
            monitor = tm.ApiTelemetry()
            monitor.record("GET lights", 119.5, "success", 200)
            monitor.record("GET lights", 119, "APIError HTTP 500", 500)
            monitor.record("POST authentication", 119, "success", 201)
            monitor.record("POST authentication", 119, "LoginFailed", 401)
            monitor.record("GET pumps", 119, "interrupted")
            data = monitor.snapshot()
        self.assertEqual(data["total"]["requests"], 5)
        self.assertEqual(data["total"]["successes"], 2)
        self.assertEqual(data["total"]["failures"], 2)
        self.assertEqual(data["total"]["interrupted"], 1)
        self.assertEqual(data["total"]["success_pct"], 50)
        self.assertEqual(data["endpoints"]["GET lights"]["mean_duration_ms"], 750)
        self.assertEqual(data["total"]["http_statuses"]["500"], 1)
        self.assertEqual(data["authentication_failures_since_load"], 1)
        self.assertIsNotNone(data["last_authentication"])

    def test_window_prunes_old_buckets(self):
        with patch.object(tm, "monotonic", return_value=60):
            monitor = tm.ApiTelemetry()
            monitor.record("GET lights", 59, "success", 200)
        with patch.object(tm, "monotonic", return_value=60 + 1440 * 60):
            monitor.record("GET pumps", 60 + 1440 * 60 - 1, "success", 200)
            data = monitor.snapshot()
        self.assertEqual(data["total"]["requests"], 1)
        self.assertNotIn("GET lights", data["endpoints"])

    def test_communication_failure_retains_last_success(self):
        health = tm.SpaCommunication()
        self.assertIsNone(health.connected)
        health.record(tm.monotonic())
        previous = health.last_success
        health.record(tm.monotonic(), "TimeoutError")
        health.record(tm.monotonic(), "TimeoutError")
        self.assertFalse(health.connected)
        self.assertEqual(health.last_success, previous)
        self.assertEqual(health.consecutive_failures, 2)
        health.record(tm.monotonic())
        self.assertTrue(health.connected)
        self.assertEqual(health.snapshot()["last_failure"]["error"], "TimeoutError")
        self.assertEqual(health.consecutive_failures, 0)

    def test_error_label_does_not_include_message(self):
        self.assertEqual(tm.error_label(RuntimeError(SimpleNamespace(status=500))), "RuntimeError HTTP 500")
        self.assertEqual(tm.error_label(RuntimeError("private secret")), "RuntimeError")
