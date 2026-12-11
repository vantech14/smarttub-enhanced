"""Offline tests for the thermostat command queue, with no live spa access."""

import asyncio
from importlib import import_module
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced"
package = ModuleType("smarttub_thermostat_test")
package.__path__ = [str(path)]
sys.modules[package.__name__] = package
cm = import_module(f"{package.__name__}.command_manager")
temperature_failure_notification = import_module(
    f"{package.__name__}.thermostat_notifications"
).temperature_failure_notification
TEMP, MODE = cm.CONFIG_TEMPERATURE, cm.CONFIG_HEAT_MODE


class Spa:
    def __init__(self):
        self.temp = 39.0
        self.mode = "AUTO"
        self.writes = []
        self.reads = 0
        self.status_reads = 0
        self.delayed = 0
        self.pending = None
        self.ignore_write = False
        self.fail_after_write = False
        self.alternative = None
        self.missing = False
        self.missing_mode = False
        self.missing_status = False

    async def get_status_full(self):
        self.reads += 1
        if self.pending:
            if self.delayed:
                self.delayed -= 1
            else:
                self.apply(self.pending)
                self.pending = None
        return SimpleNamespace(
            set_temperature=None if self.missing else self.temp,
            heat_mode=None if self.missing_mode else SimpleNamespace(name=self.mode),
        )

    async def get_status(self):
        self.status_reads += 1
        if self.missing_status:
            return SimpleNamespace()
        return SimpleNamespace(
            set_temperature=self.alternative if self.alternative is not None else self.temp,
            heat_mode=SimpleNamespace(name=self.mode),
        )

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
        self.tasks = []

        def failure(record):
            self.failures.append(record)
            alert = temperature_failure_notification("Jacuzzi J-375", "entry-private", "spa-private", record)
            self.alerts[alert["notification_id"]] = alert

        async def refresh():
            self.refreshes += 1

        def spawn(coro, name):
            task = asyncio.create_task(coro, name=name)
            self.tasks.append(task)
            return task

        self.manager = cm.CommandManager(
            self.spa, lambda: self.notifications.append(self.manager.pending_count),
            spawn,
            debounce=0, confirmation=0.15, refresh=refresh, temperature_failure=failure)
        self.enterContext(patch.multiple(cm, POLL_SECONDS=0.005, FULL_GUARD_SECONDS=0))
        await self.poll()

    async def asyncTearDown(self):
        for task in self.tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def poll(self):
        revision = self.manager.snapshot()
        await self.manager.async_observe_config(await self.spa.get_status_full(), revision)

    async def finish(self):
        await asyncio.gather(*self.manager._tasks.values())
        await asyncio.gather(*self.tasks)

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
        self.assertEqual(self.spa.status_reads, 0)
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
        await self.manager.async_observe_config(SimpleNamespace(set_temperature=39.0), revision)
        self.assertEqual(self.manager.displayed("config", TEMP), 36.0)

    async def test_missing_preflight_is_not_written(self):
        self.spa.missing = True
        self.spa.missing_status = True
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.results["config:" + TEMP], "preflight_failed")
        self.assertEqual(len(self.failures), 1)
        self.assertIn("Not available", next(iter(self.alerts.values()))["message"])

    async def test_confirmation_uses_status_when_full_status_omits_setting(self):
        self.spa.missing = True
        self.spa.missing_mode = True
        self.manager.submit("config", TEMP, 36.0)
        self.manager.submit("config", MODE, "ECONOMY")
        await self.finish()
        self.assertEqual(
            self.spa.writes,
            [("PATCH", "config", {TEMP: 36.0}), ("PATCH", "config", {MODE: "ECONOMY"})],
        )
        for key, value in ((TEMP, 36.0), (MODE, "ECONOMY")):
            self.assertEqual(self.manager.results[f"config:{key}"], "confirmed")
            self.assertEqual(self.manager.actual("config", key), value)
        self.assertEqual([record["actual_source"] for record in self.manager.history], ["status", "status"])
        self.assertEqual(self.spa.status_reads, 6)

    async def test_one_matching_read_does_not_replace_confirmed_setting(self):
        self.spa.ignore_write = True
        self.spa.missing_status = True
        self.manager.confirmation = 0.025
        after_write = iter((36.0, None))

        async def read():
            if not self.spa.writes:
                return SimpleNamespace(set_temperature=39.0)
            return SimpleNamespace(set_temperature=next(after_write, None))

        with patch.object(self.spa, "get_status_full", read):
            self.manager.submit("config", TEMP, 36.0)
            await self.finish()
        self.assertEqual(self.manager.displayed("config", TEMP), 39.0)
        self.assertEqual(self.manager.results[f"config:{TEMP}"], "confirmation_timeout")
        self.assertEqual(self.failures[0]["actual"], 36.0)
        self.assertIn("fullStatus): **36.0 °C**", next(iter(self.alerts.values()))["message"])

    async def test_matching_reads_from_different_endpoints_do_not_confirm(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        full_values = iter((39.0, 36.0))
        status_values = iter((36.0, 39.0))

        async def read_full():
            return SimpleNamespace(set_temperature=next(full_values, None))

        async def read_status():
            return SimpleNamespace(set_temperature=next(status_values, 39.0))

        with (
            patch.object(self.spa, "get_status_full", read_full),
            patch.object(self.spa, "get_status", read_status),
        ):
            self.manager.submit("config", TEMP, 36.0)
            await self.finish()
        self.assertEqual(self.manager.results[f"config:{TEMP}"], "confirmation_timeout")
        self.assertEqual(self.manager.actual("config", TEMP), 39.0)
        self.assertEqual(self.failures[0]["full_status_actual"], 36.0)

    async def test_regular_poll_reconciles_late_setpoint(self):
        self.spa.ignore_write = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.spa.temp = 36.0
        await self.poll()
        self.assertEqual(self.manager.unresolved_commands, [f"config:{TEMP}"])
        self.assertEqual(self.manager.displayed("config", TEMP), 39.0)
        await self.poll()
        self.assertEqual(self.manager.unresolved_commands, [])
        self.assertEqual(self.manager.displayed("config", TEMP), 36.0)
        self.assertEqual(self.manager.results[f"config:{TEMP}"], "confirmation_timeout")
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(len(self.alerts), 1)

    async def test_regular_fallback_poll_reconciles_stable_different_setpoint(self):
        self.spa.ignore_write = True
        self.spa.missing = True
        self.manager.confirmation = 0.025
        self.manager.submit("config", TEMP, 36.0)
        await self.finish()
        self.spa.temp = 38.0
        await self.poll()
        self.assertTrue(self.manager.unresolved_commands)
        self.spa.missing_status = True
        await self.poll()
        self.spa.missing_status = False
        await self.poll()
        self.assertTrue(self.manager.unresolved_commands)
        await self.poll()
        self.assertEqual(self.manager.unresolved_commands, [])
        self.assertEqual(self.manager.displayed("config", TEMP), 38.0)
        self.assertEqual(len(self.spa.writes), 1)

    async def test_in_progress_fallback_poll_cannot_replace_confirmed_command(self):
        fallback_started = asyncio.Event()
        release_fallback = asyncio.Event()

        async def old_status():
            fallback_started.set()
            await release_fallback.wait()
            return SimpleNamespace(set_temperature=39.0)

        revision = self.manager.snapshot()
        with patch.object(self.spa, "get_status", old_status):
            poll = asyncio.create_task(
                self.manager.async_observe_config(SimpleNamespace(heat_mode="AUTO"), revision)
            )
            try:
                await asyncio.wait_for(fallback_started.wait(), timeout=1)
                self.manager.submit("config", TEMP, 36.0)
                await self.finish()
            finally:
                release_fallback.set()
                await poll
        self.assertEqual(self.manager.displayed("config", TEMP), 36.0)

    async def test_new_command_proceeds_during_slow_refresh(self):
        refresh_started = asyncio.Event()
        release_refresh = asyncio.Event()

        async def refresh():
            refresh_started.set()
            await release_refresh.wait()

        self.manager._refresh = refresh
        try:
            self.manager.submit("config", TEMP, 36.0)
            await asyncio.wait_for(refresh_started.wait(), timeout=1)
            self.manager.submit("config", TEMP, 34.0)
            await asyncio.wait_for(self.manager._tasks["config"], timeout=1)
            self.assertEqual([write[2] for write in self.spa.writes], [{TEMP: 36.0}, {TEMP: 34.0}])
            self.assertEqual(self.manager.actual("config", TEMP), 34.0)
        finally:
            release_refresh.set()
        await self.finish()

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
        for value in (True, float("nan"), float("inf"), 18.0, 40.1, "36", 10**500):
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
