"""Offline tests for the thermostat command queue, with no live spa access."""
import asyncio
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/command_manager.py"
package = ModuleType("smarttub_thermostat_test")
package.__path__ = [str(path.parent)]
sys.modules[package.__name__] = package
spec = importlib.util.spec_from_file_location(package.__name__ + ".command_manager", path)
cm = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cm
spec.loader.exec_module(cm)
TEMP, MODE = cm.CONFIG_TEMPERATURE, cm.CONFIG_HEAT_MODE
from smarttub_thermostat_test.thermostat_notifications import temperature_failure_notification


class Spa:
    def __init__(self):
        self.temp = 39.0
        self.mode = "AUTO"
        self.writes = []
        self.reads = 0
        self.delayed = 0
        self.pending = None
        self.ignore_write = False
        self.fail_after_write = False
        self.alternative = None
        self.missing = False

    async def get_status_full(self):
        self.reads += 1
        if self.pending:
            if self.delayed:
                self.delayed -= 1
            else:
                self.apply(self.pending)
                self.pending = None
        return SimpleNamespace(set_temperature=None if self.missing else self.temp,
                               heat_mode=SimpleNamespace(name=self.mode))

    async def get_status(self):
        return SimpleNamespace(set_temperature=self.alternative if self.alternative is not None else self.temp,
                               heat_mode=SimpleNamespace(name=self.mode))

    def apply(self, body):
        if TEMP in body:
            self.temp = body[TEMP]
        if MODE in body:
            self.mode = body[MODE]

    async def request(self, method, resource, body=None):
        self.writes.append((method, resource, body))
        if not self.ignore_write:
            if self.delayed:
                self.pending = body
            else:
                self.apply(body)
        if self.fail_after_write:
            raise OSError("response lost")


class ThermostatCommands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.spa = Spa()
        self.notifications = []
        self.refreshes = 0
        self.failures = []
        self.alerts = {}
        def failure(record):
            self.failures.append(record)
            alert = temperature_failure_notification("Jacuzzi J-375", "entry-private", "spa-private", record)
            self.alerts[alert["notification_id"]] = alert
        async def refresh():
            self.refreshes += 1
        self.manager = cm.CommandManager(
            self.spa, lambda: self.notifications.append(self.manager.pending_count),
            lambda coro, name: asyncio.create_task(coro, name=name),
            debounce=0, confirmation=0.15, refresh=refresh, temperature_failure=failure)
        p = patch.object(cm, "POLL_SECONDS", 0.005)
        p.start()
        self.addCleanup(p.stop)
        self.manager.observe_full("config", self.manager.config_values(await self.spa.get_status_full()),
                                  self.manager.snapshot())

    async def finish(self):
        await asyncio.gather(*self.manager._tasks.values())

    async def test_delayed_confirmation_and_optimistic_target(self):
        self.spa.delayed = 5
        self.manager.submit("config", TEMP, 36.0)
        self.assertEqual(self.manager.displayed("config", TEMP), 36.0)
        self.assertEqual(self.manager.actual("config", TEMP), 39.0)
        await self.finish()
        self.assertEqual(self.spa.writes, [("PATCH", "config", {TEMP: 36.0})])
        self.assertEqual(self.manager.results["config:" + TEMP], "confirmed")
        self.assertEqual(self.manager.actual("config", TEMP), 36.0)
        self.assertGreaterEqual(self.spa.reads, 9)
        self.assertEqual(self.refreshes, 1)
        self.assertEqual(self.failures, [])

    async def test_latest_debounced_target_and_no_duplicate_write(self):
        self.manager.debounce = 0.015
        self.manager.submit("config", TEMP, 37.0)
        self.manager.submit("config", TEMP, 36.34)
        await self.finish()
        self.assertEqual(self.spa.writes, [("PATCH", "config", {TEMP: 36.3})])
        self.manager.submit("config", TEMP, 36.3)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.results["config:" + TEMP], "already_confirmed")

    async def test_timeout_restores_actual_and_compares_status(self):
        self.spa.ignore_write = True
        self.spa.alternative = 35.0
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 35.0)
        await self.finish()
        self.assertEqual(self.manager.displayed("config", TEMP), 39.0)
        self.assertEqual(self.manager.status("config", TEMP), "failed")
        self.assertEqual(self.manager.results["config:" + TEMP], "confirmation_timeout")
        self.assertEqual(self.manager.entity_attributes("config", TEMP)["status_endpoint_readback"], 35.0)
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.refreshes, 1)
        self.assertEqual(self.manager.pending_count, 0)
        self.assertEqual(len(self.failures), 1)
        alert = next(iter(self.alerts.values()))
        self.assertIn("Temperature command not confirmed", alert["title"])
        self.assertIn("Requested target: **35.0 °C**", alert["message"])
        self.assertIn("fullStatus): **39.0 °C**", alert["message"])
        self.assertIn("/status: **35.0 °C**", alert["message"])
        self.assertIn("does not prove", alert["message"])
        self.assertNotIn("spa-private", str(alert))
        self.assertNotIn("entry-private", str(alert))

    async def test_lost_response_is_confirmed_by_readback(self):
        self.spa.fail_after_write = True
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.assertEqual(self.manager.results["config:" + TEMP], "confirmed_after_write_error")
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.failures, [])

    async def test_temperature_and_mode_serialised(self):
        self.manager.submit("config", TEMP, 36.0)
        self.manager.submit("config", MODE, "ECONOMY")
        await self.finish()
        self.assertEqual(self.spa.writes, [("PATCH", "config", {TEMP: 36.0}),
                                           ("PATCH", "config", {MODE: "ECONOMY"})])
        self.assertEqual(self.manager.actual("config", MODE), "ECONOMY")
        self.assertEqual(self.manager.pending_count, 0)
        self.assertEqual(len(self.manager.history), 2)

    async def test_older_full_poll_cannot_replace_new_target(self):
        revision = self.manager.snapshot()
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.manager.observe_full("config", {TEMP: 39.0}, revision)
        self.assertEqual(self.manager.displayed("config", TEMP), 36.0)

    async def test_missing_preflight_is_not_written(self):
        self.spa.missing = True
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.results["config:" + TEMP], "preflight_failed")
        self.assertEqual(len(self.failures), 1)
        self.assertIn("Not available", next(iter(self.alerts.values()))["message"])

    async def test_explicit_new_target_after_unconfirmed_write(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.spa.ignore_write = False
        self.manager.confirmation = 0.15
        self.manager.submit("config", TEMP, 34.0)
        await self.finish()
        self.assertEqual([w[2] for w in self.spa.writes], [{TEMP: 36.0}, {TEMP: 34.0}])
        self.assertEqual(self.manager.actual("config", TEMP), 34.0)
        self.assertEqual(self.manager.results["config:" + TEMP], "confirmed")

    async def test_invalid_targets_never_written(self):
        for value in (True, float("nan"), float("inf"), 18.0, 40.1, "36"):
            with self.assertRaises(ValueError):
                self.manager.submit("config", TEMP, value)
        with self.assertRaises(ValueError):
            self.manager.submit("config", MODE, "REST")
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.pending_count, 0)


    async def test_repeated_failure_updates_single_alert(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.manager.submit("config", TEMP, 34.0)
        await self.finish()
        self.assertEqual(len(self.failures), 2)
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("Requested target: **34.0 °C**", next(iter(self.alerts.values()))["message"])
        self.spa.ignore_write = False
        self.manager.submit("config", TEMP, 33.0)
        await self.finish()
        self.assertEqual(len(self.failures), 2)
        self.assertEqual(len(self.alerts), 1)

    async def test_heat_mode_failure_does_not_create_temperature_alert(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", MODE, "ECONOMY")
        await self.finish()
        self.assertEqual(self.manager.results["config:" + MODE], "confirmation_timeout")
        self.assertEqual(self.failures, [])

    async def test_notification_error_does_not_break_command_cleanup(self):
        def broken(record):
            raise RuntimeError("notification unavailable")
        self.manager._temperature_failure = broken
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.assertEqual(self.manager.pending_count, 0)
        self.assertEqual(self.manager.results["config:" + TEMP], "confirmation_timeout")
        self.assertEqual(self.refreshes, 1)

    async def test_cancelled_command_does_not_notify(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 1
        self.manager.submit("config", TEMP, 36.0)
        for _ in range(100):
            if self.spa.writes:
                break
            await asyncio.sleep(0.001)
        self.assertTrue(self.spa.writes)
        task = self.manager._tasks["config"]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.failures, [])

    def test_notification_ids_are_per_spa_and_entry(self):
        first = temperature_failure_notification("Spa", "entry1", "spa1", {})
        second = temperature_failure_notification("Spa", "entry1", "spa2", {})
        third = temperature_failure_notification("Spa", "entry2", "spa1", {})
        self.assertEqual(len({a["notification_id"] for a in (first, second, third)}), 3)
