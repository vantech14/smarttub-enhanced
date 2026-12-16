"""Offline command manager tests; no Home Assistant or live API required.

Run: python -m unittest discover -s tests -p test_commands.py
"""
import asyncio
from datetime import UTC, datetime, timedelta
from enum import Enum
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/command_manager.py"
package = ModuleType("smarttub_test")
package.__path__ = [str(path.parent)]
sys.modules[package.__name__] = package
spec = importlib.util.spec_from_file_location("smarttub_test.command_manager", path)
cm = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cm
spec.loader.exec_module(cm)


Mode = Enum("Mode", "OFF ON WHITE RED BLUE HIGH_SPEED_WHEEL LOW_SPEED_WHEEL")


class Spa:
    def __init__(self):
        self.pump_on = False
        self.writes = []
        self.light = (Mode.OFF, 0)
        self.fail_write = False
        self.change = True
        self.light_auto = False
        self.ignore_combined = False
        self.full_override = None

    def pump(self):
        return SimpleNamespace(id="P1", type=SimpleNamespace(name="JET"), speed="ONE_SPEED", state=SimpleNamespace(name="HIGH" if self.pump_on else "OFF"))

    async def get_pumps(self):
        return [self.pump()]

    async def get_lights(self):
        return [SimpleNamespace(zone=1, mode=self.light[0], intensity=self.light[1])]

    async def get_status_full(self):
        return SimpleNamespace(lights=self.full_override if self.full_override is not None else await self.get_lights())

    async def request(self, method, path, body=None):
        self.writes.append((method, path, body))
        if self.fail_write:
            raise OSError("simulated ambiguous write")
        if self.change and method == "POST":
            self.pump_on = not self.pump_on
        if self.light_auto and method == "PATCH":
            mode = Mode[body["mode"]] if "mode" in body else self.light[0]
            if self.ignore_combined and "mode" in body and mode == self.light[0] and self.light[1] > 0:
                return
            self.light = (mode, body.get("intensity", 60))


class Commands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.spa = Spa()
        self.notifications = []
        self.poll_patch = patch.object(cm, "POLL_SECONDS", 0.005)
        self.poll_patch.start()
        self.addCleanup(self.poll_patch.stop)
        self.manager = cm.CommandManager(
            self.spa, lambda: self.notifications.append(self.manager.pending_count),
            lambda coro, name: asyncio.create_task(coro, name=name), debounce=0
        )
        self.manager.observe_full("pumps", {"P1": self.spa.pump()}, self.manager.snapshot())
        self.manager.observe_full("lights", {1: (await self.spa.get_lights())[0]}, self.manager.snapshot())

    async def finish(self):
        await asyncio.gather(*self.manager._tasks.values())

    async def test_optimistic_then_confirm(self):
        self.manager.submit("pumps", "P1", True)
        self.assertTrue(self.manager.displayed("pumps", "P1"))
        self.assertFalse(self.spa.pump_on)
        self.assertEqual(self.manager.pending_count, 1)
        await self.finish()
        self.assertTrue(self.spa.pump_on)
        self.assertEqual(self.manager.pending_count, 0)
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")

    async def test_stale_full_poll(self):
        old = self.spa.pump()
        rev = self.manager.snapshot()
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.manager.observe_full("pumps", {"P1": old}, rev)
        self.assertTrue(self.manager.displayed("pumps", "P1"))
        self.manager.observe_full("pumps", {"P1": old}, self.manager.snapshot())
        self.assertTrue(self.manager.displayed("pumps", "P1"))

    async def test_no_duplicate_toggle(self):
        self.manager.submit("pumps", "P1", True)
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)

    async def test_stale_preflight_does_not_reverse_confirmed_on_or_off(self):
        for target in (True, False):
            with self.subTest(target=target):
                stale = self.spa.pump()
                self.manager.submit("pumps", "P1", target)
                await self.finish()
                self.assertEqual(self.spa.pump_on, target)
                writes = len(self.spa.writes)
                reads = AsyncMock(side_effect=[[stale], [self.spa.pump()]])
                with patch.object(self.spa, "get_pumps", reads):
                    self.manager.submit("pumps", "P1", target)
                    await self.finish()
                self.assertEqual(reads.await_count, 2)
                self.assertEqual(len(self.spa.writes), writes)
                self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")
                self.assertEqual(self.manager.history[-1]["actual"], target)

    async def test_repeated_target_after_stale_background_poll(self):
        stale = self.spa.pump()
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.manager._guard_until["pumps"] = 0
        self.manager.observe_full("pumps", {"P1": stale}, self.manager.snapshot())
        self.assertFalse(self.manager.displayed("pumps", "P1"))
        reads = AsyncMock(side_effect=[[stale], [self.spa.pump()], [self.spa.pump()]])
        with patch.object(self.spa, "get_pumps", reads):
            self.manager.submit("pumps", "P1", True)
            await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertTrue(self.spa.pump_on)
        self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")

    async def test_two_stale_reads_cannot_reverse_confirmed_on_or_off(self):
        self.manager.confirmation = 0.03
        for target in (True, False):
            with self.subTest(target=target):
                stale = self.spa.pump()
                self.manager.submit("pumps", "P1", target)
                await self.finish()
                writes = len(self.spa.writes)
                full = AsyncMock(return_value=SimpleNamespace(
                    properties={"lastUpdated": datetime.now(UTC).isoformat()},
                    pumps=[self.spa.pump()],
                ))
                reads = AsyncMock(side_effect=[[stale], [stale]])
                with (
                    patch.object(self.spa, "get_pumps", reads),
                    patch.object(self.spa, "get_status_full", full),
                ):
                    self.manager.submit("pumps", "P1", target)
                    await self.finish()
                self.assertEqual(len(self.spa.writes), writes)
                self.assertEqual(self.spa.pump_on, target)
                self.assertEqual(self.manager.displayed("pumps", "P1"), target)
                self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
                self.assertEqual(self.manager.unresolved_commands, [])
                self.assertEqual(reads.await_count, 2)
                full.assert_awaited_once()

    async def test_repeated_off_requires_newer_matching_full_status_after_panel_start(self):
        before = datetime.now(UTC)
        self.spa.pump_on = True
        self.manager.observe_full("pumps", {"P1": self.spa.pump()}, self.manager.snapshot())
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.spa.pump_on = True  # Manual panel change after confirmed Off
        self.manager._guard_until["pumps"] = 0
        self.manager.observe_full("pumps", {"P1": self.spa.pump()}, self.manager.snapshot())
        current = {"lastUpdated": datetime.now(UTC).isoformat()}
        changed = self.spa.pump()
        changed.type.name = "CIRCULATION"
        for properties, pumps in (
            ({}, [self.spa.pump()]),
            ({"lastUpdated": before.isoformat()}, [self.spa.pump()]),
            ({"lastUpdated": (before + timedelta(days=1)).isoformat()}, [self.spa.pump()]),
            ({**current, "fieldsLastUpdated": {"pumps": before.isoformat()}}, [self.spa.pump()]),
            ({**current, "online": False}, [self.spa.pump()]),
            (current, []),
            (current, [changed]),
        ):
            with self.subTest(properties=properties, pumps=pumps):
                self.spa.get_status_full = AsyncMock(
                    return_value=SimpleNamespace(properties=properties, pumps=pumps)
                )
                self.manager.submit("pumps", "P1", False)
                await self.finish()
                self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
                self.assertEqual(len(self.spa.writes), 1)
        self.spa.get_status_full = AsyncMock(side_effect=TimeoutError())
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
        self.assertEqual(len(self.spa.writes), 1)

        current["fieldsLastUpdated"] = {"pumps": current["lastUpdated"]}
        self.spa.get_status_full = AsyncMock(
            return_value=SimpleNamespace(properties=current, pumps=[self.spa.pump()])
        )
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")
        self.assertFalse(self.spa.pump_on)
        self.assertEqual(len(self.spa.writes), 2)

    async def test_new_target_survives_superseded_pump_check(self):
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.spa.pump_on = True

        async def supersede():
            self.manager.submit("pumps", "P1", True)
            raise TimeoutError

        self.spa.get_status_full = supersede
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.manager.history[-2]["result"], "superseded")
        self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")
        self.assertTrue(self.manager.displayed("pumps", "P1"))
        self.assertEqual(self.spa.writes, [])

    async def test_first_off_requires_newer_evidence_when_targeted_reads_contradict_startup(self):
        startup = datetime.now(UTC) - timedelta(seconds=10)
        self.manager.observe_full(
            "pumps", {"P1": self.spa.pump()}, self.manager.snapshot(), observed_at=startup
        )
        stale = self.spa.pump()
        stale.state.name = "HIGH"
        self.spa.get_pumps = AsyncMock(return_value=[stale])
        for properties, pump in (
            ({"lastUpdated": datetime.now(UTC).isoformat()}, self.spa.pump()),
            ({"lastUpdated": startup.isoformat()}, stale),
            ({}, stale),
        ):
            with self.subTest(properties=properties):
                self.spa.get_status_full = AsyncMock(
                    return_value=SimpleNamespace(properties=properties, pumps=[pump])
                )
                self.manager.submit("pumps", "P1", False)
                await self.finish()
                self.spa.get_status_full.assert_awaited_once()
                self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
                self.assertFalse(self.manager.displayed("pumps", "P1"))
                self.assertEqual(self.spa.writes, [])

    async def test_panel_change_accepts_two_consistent_preflight_readings_and_new_status(self):
        # A manual start after the last poll must still allow an explicit OFF.
        self.spa.pump_on = True
        self.spa.get_status_full = AsyncMock(return_value=SimpleNamespace(
            properties={"lastUpdated": datetime.now(UTC).isoformat()}, pumps=[self.spa.pump()]
        ))
        reads = AsyncMock(wraps=self.spa.get_pumps)
        with patch.object(self.spa, "get_pumps", reads):
            self.manager.submit("pumps", "P1", False)
            await self.finish()
        self.assertEqual(reads.await_count, 4)  # two preflight and two post-write
        self.spa.get_status_full.assert_awaited_once()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertFalse(self.spa.pump_on)

    async def test_failed_preflight_recheck_keeps_trusted_pump_state(self):
        stale = self.spa.pump()
        stale.state.name = "HIGH"
        self.spa.get_pumps = AsyncMock(side_effect=[[stale], TimeoutError()])
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
        self.assertFalse(self.manager.displayed("pumps", "P1"))
        self.assertEqual(self.spa.writes, [])

    async def test_superseded_during_preflight_recheck_does_not_write(self):
        self.spa.pump_on = True
        reads = 0

        async def read():
            nonlocal reads
            reads += 1
            if reads == 2:
                self.manager.submit("pumps", "P1", True)
            return [self.spa.pump()]

        self.spa.get_pumps = read
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.history[0]["result"], "superseded")
        self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")

    async def test_single_speed_changed_to_circulation_cannot_confirm(self):
        changed = self.spa.pump()
        changed.type.name = "CIRCULATION"
        changed.state.name = "HIGH"
        self.spa.get_pumps = AsyncMock(side_effect=[[self.spa.pump()], [changed], [changed]])
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.spa.get_pumps.await_count, 2)
        self.assertEqual(self.manager.results["pumps:P1"], "unexpected_readback")
        self.assertEqual(self.manager.unresolved_commands, ["pumps:P1"])

    async def test_late_light_readback_requires_two_matching_polls(self):
        self.manager.confirmation = 0.03
        self.manager.submit("lights", 1, (Mode.RED, 100), light_method="mode_only")
        await self.finish()
        self.manager._guard_until["lights"] = 0
        self.assertEqual(self.manager.unresolved_commands, ["lights:1"])
        async def poll(mode, intensity):
            self.spa.light = mode, intensity
            light, = await self.spa.get_lights()
            self.manager.observe_full("lights", {1: light}, self.manager.snapshot(),
                                      observed_at=datetime.now(UTC))

        await poll(Mode.RED, 80)
        await poll(Mode.BLUE, 80)
        await poll(Mode.RED, 80)
        await poll(Mode.RED, 60)
        self.assertEqual(self.manager.unresolved_commands, ["lights:1"])
        await poll(Mode.RED, 60)
        self.assertEqual(self.manager.unresolved_commands, [])
        self.assertEqual(self.manager.history[-1]["result"], "confirmation_timeout")
        self.assertEqual(len(self.spa.writes), 1)

    async def test_uncertain_write_not_retried(self):
        self.spa.fail_write = True
        with patch.object(cm, "CONFIRM_SECONDS", 0.025), patch.object(cm, "POLL_SECONDS", 0.005):
            self.manager.submit("pumps", "P1", True)
            await asyncio.sleep(0.005)
            self.manager.submit("pumps", "P1", False)
            await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertFalse(self.manager.displayed("pumps", "P1"))
        self.assertEqual(self.manager.pending_count, 0)
        self.assertEqual(self.manager.results["pumps:P1"], "write_unconfirmed")

    async def test_light_debounce_latest(self):
        mode = Mode.RED
        self.spa.light = (mode, 100)
        self.spa.light_auto = True
        self.manager.debounce = 0.015
        with patch.object(cm, "CONFIRM_SECONDS", 0.025):
            self.manager.submit("lights", 1, (mode, 20))
            self.manager.submit("lights", 1, (mode, 70))
            self.assertEqual(self.manager.displayed("lights", 1), (mode, 70))
            await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.spa.writes[0][2]["intensity"], 70)
        self.assertEqual(self.manager.pending_count, 0)

    async def test_debounce_cancels_opposite_before_write(self):
        self.manager.debounce = 0.03
        self.manager.submit("pumps", "P1", True)
        self.assertEqual(self.manager.icon("pumps", "P1", "normal"), "mdi:timer-sand")
        await asyncio.sleep(0.01)
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")
        self.assertEqual(self.manager.icon("pumps", "P1", "normal"), "normal")

    async def test_queued_pump_waits_for_confirmed_first_write(self):
        self.spa.change = False
        self.manager.confirmation = 0.2
        self.manager.submit("pumps", "P1", True)
        for _ in range(50):
            if self.spa.writes:
                break
            await asyncio.sleep(0.001)
        self.assertEqual(len(self.spa.writes), 1)
        self.manager.submit("pumps", "P1", False)
        self.assertEqual(self.manager.status("pumps", "P1"), "queued")
        self.assertFalse(self.manager.displayed("pumps", "P1"))
        await asyncio.sleep(0.01)
        self.assertEqual(len(self.spa.writes), 1)
        self.spa.pump_on = True
        self.spa.change = True
        await self.finish()
        self.assertEqual(len(self.spa.writes), 2)
        self.assertFalse(self.spa.pump_on)
        self.assertEqual(self.manager.status("pumps", "P1"), "confirmed")

    async def test_unresolved_pump_blocks_new_toggle_until_matching_readback(self):
        self.spa.change = False
        self.manager.confirmation = 0.025
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.assertEqual(self.manager.status("pumps", "P1"), "failed")
        self.assertEqual(self.manager.icon("pumps", "P1", "normal"), "mdi:alert-circle-outline")
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.results["pumps:P1"], "previous_unconfirmed")
        self.spa.pump_on = True
        self.spa.change = True
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(len(self.spa.writes), 2)
        self.assertFalse(self.spa.pump_on)

    async def test_light_latest_target_after_confirmed_write(self):
        mode = Mode.RED
        self.spa.light = (mode, 100)
        self.manager.confirmation = 0.2
        self.manager.submit("lights", 1, (mode, 20))
        for _ in range(50):
            if self.spa.writes:
                break
            await asyncio.sleep(0.001)
        self.assertEqual(len(self.spa.writes), 1)
        self.manager.submit("lights", 1, (mode, 40))
        self.manager.submit("lights", 1, (mode, 80))
        self.assertEqual(self.manager.status("lights", 1), "queued")
        self.assertEqual(len(self.spa.writes), 1)
        self.spa.light = (mode, 20)
        for _ in range(100):
            if len(self.spa.writes) == 2:
                break
            await asyncio.sleep(0.001)
        self.assertEqual([x[2]["intensity"] for x in self.spa.writes], [20, 80])
        self.spa.light = (mode, 80)
        await self.finish()
        self.assertEqual(self.manager.status("lights", 1), "confirmed")
        self.assertFalse(self.manager.entity_attributes("lights", 1)["command_pending"])

    async def test_explicit_light_request_recovers_after_timeout(self):
        mode = Mode.RED
        self.spa.light = (mode, 100)
        self.spa.full_override = [SimpleNamespace(zone=1, mode=mode, intensity=99)]
        self.manager.confirmation = 0.025
        self.manager.submit("lights", 1, (mode, 50))
        await self.finish()
        self.assertEqual(self.manager.results["lights:1"], "confirmation_timeout")
        self.assertEqual(self.manager.details["lights:1"]["actual"], {"mode": "RED", "brightness_pct": 100})
        # New explicit absolute command, unlike a pump toggle, may proceed
        # after two stable actual readbacks.
        self.manager.confirmation = 0.2
        self.manager.submit("lights", 1, (mode, 20))
        for _ in range(100):
            if len(self.spa.writes) == 2:
                break
            await asyncio.sleep(0.001)
        self.assertEqual(len(self.spa.writes), 2)
        self.spa.light = (mode, 20)
        await self.finish()
        self.assertEqual(self.manager.results["lights:1"], "confirmed")
        self.assertFalse(self.manager.entity_attributes("lights", 1)["previous_write_unresolved"])

    async def test_staged_effect_change_without_off(self):
        self.spa.light = (Mode.RED, 60)
        self.spa.light_auto = True
        self.manager.confirmation = 0.2
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 26), light_method="staged")
        await self.finish()
        self.assertEqual([x[2] for x in self.spa.writes], [
            {"mode": "HIGH_SPEED_WHEEL"}, {"mode": "HIGH_SPEED_WHEEL", "intensity": 26},
        ])
        self.assertEqual(self.manager.results["lights:1"], "confirmed")

    async def test_mode_only_ignores_unverified_brightness(self):
        self.spa.light_auto = True
        self.manager.confirmation = 0.2
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 100), light_method="mode_only")
        await self.finish()
        self.assertEqual([x[2] for x in self.spa.writes], [{"mode": "HIGH_SPEED_WHEEL"}])
        self.assertEqual(self.manager.displayed("lights", 1), (Mode.HIGH_SPEED_WHEEL, 60))
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 1), light_method="mode_only")
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)

    async def test_legacy_activation_fallback_is_not_brightness_success(self):
        self.manager.confirmation = 0.04
        async def activation(method, path, body=None):
            self.spa.writes.append((method, path, body))
            self.spa.light = (Mode.HIGH_SPEED_WHEEL, 60)
        self.spa.request = activation
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 100), light_method="legacy_fallback")
        await self.finish()
        self.assertEqual(self.manager.results["lights:1"], "confirmed_mode_only")
        self.assertEqual(self.manager.displayed("lights", 1), (Mode.HIGH_SPEED_WHEEL, 60))
        self.assertEqual(len(self.spa.writes), 1)
        self.assertTrue(self.manager.details["lights:1"]["brightness_not_confirmed"])
        # A subsequent same-mode brightness request remains a real attempt.
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 33), light_method="legacy_fallback")
        await self.finish()
        self.assertEqual(self.manager.results["lights:1"], "confirmation_timeout")
        self.assertEqual(len(self.spa.writes), 2)

    async def test_white_light_direct(self):
        self.spa.light_auto = True
        self.manager.confirmation = 0.2
        self.manager.submit("lights", 1, (Mode.ON, 33))
        await self.finish()
        self.assertEqual([x[2] for x in self.spa.writes], [{"mode": "ON", "intensity": 33}])

    async def test_no_intensity_only_fallback(self):
        self.spa.light = (Mode.HIGH_SPEED_WHEEL, 60)
        self.spa.light_auto = True
        self.spa.ignore_combined = True
        self.manager.confirmation = 0.04
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 12))
        await self.finish()
        self.assertEqual([x[2] for x in self.spa.writes], [
            {"mode": "HIGH_SPEED_WHEEL", "intensity": 12}
        ])
        self.assertEqual(self.manager.results["lights:1"], "confirmation_timeout")

    async def test_queued_off_survives_failed_brightness(self):
        self.spa.light = (Mode.HIGH_SPEED_WHEEL, 60)
        self.spa.light_auto = True
        self.spa.ignore_combined = True
        self.manager.confirmation = 0.08
        self.manager.submit("lights", 1, (Mode.HIGH_SPEED_WHEEL, 12))
        for _ in range(50):
            if self.spa.writes:
                break
            await asyncio.sleep(0.001)
        self.manager.submit("lights", 1, (Mode.OFF, 0))
        await self.finish()
        self.assertEqual([x[2] for x in self.spa.writes], [
            {"mode": "HIGH_SPEED_WHEEL", "intensity": 12}, {"mode": "OFF", "intensity": 0},
        ])
        self.assertEqual(self.manager.results["lights:1"], "confirmed")

    async def test_command_history_snapshots_and_limit(self):
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        first = self.manager.history[-1]
        self.assertEqual(first["result"], "confirmed")
        self.assertEqual(first["previous_cached_state"], False)
        self.assertEqual(first["requested"], True)
        self.assertEqual(first["actual"], True)
        self.assertGreaterEqual(first["queue_seconds"], 0)
        self.manager.submit("pumps", "P1", False)
        await self.finish()
        self.assertEqual(first["actual"], True)
        self.assertEqual(self.manager.history[-1]["actual"], False)
        for _ in range(105):
            self.manager.submit("pumps", "P1", False)
            await self.finish()
        self.assertEqual(len(self.manager.history), 100)
        self.assertEqual(self.manager.history[-1]["result"], "already_confirmed")

    async def test_missing_pump_never_toggled(self):
        async def empty():
            return []
        self.spa.get_pumps = empty
        self.manager.submit("pumps", "P1", True)
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertFalse(self.manager.displayed("pumps", "P1"))


class TwoSpeedSpa(Spa):
    def __init__(self):
        super().__init__()
        self.speed = "OFF"
        self.unexpected = False
        self.reads = []

    def pump(self, state=None):
        return SimpleNamespace(id="P1", type=SimpleNamespace(name="JET"),
                               speed="TWO_SPEED", state=SimpleNamespace(name=state or self.speed))

    async def get_pumps(self):
        self.reads.append(self.speed)
        return [self.pump()]

    async def request(self, method, path, body=None):
        self.writes.append((method, path, body))
        if self.unexpected:
            self.speed = "HIGH"
        else:
            self.speed = cm.next_speed(self.speed)


class SpeedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.poll_patch = patch.object(cm, "POLL_SECONDS", 0.005)
        self.poll_patch.start()
        self.addCleanup(self.poll_patch.stop)
        self.setup_pump()

    def setup_pump(self, speed="OFF"):
        self.spa = TwoSpeedSpa()
        self.spa.speed = speed
        self.manager = cm.CommandManager(self.spa, lambda: None,
                                         lambda coro, name: asyncio.create_task(coro),
                                         debounce=0, confirmation=0.2)
        self.manager.observe_full("pumps", {"P1": self.spa.pump()}, self.manager.snapshot())

    async def finish(self):
        await asyncio.gather(*self.manager._tasks.values())

    async def test_late_intermediate_confirmation_never_resumes_a_sequence(self):
        self.spa.unexpected = True
        self.manager.submit("pumps", "P1", "HIGH")
        await self.finish()
        self.manager._guard_until["pumps"] = 0
        now = datetime.now(UTC)
        low = self.spa.pump("LOW")
        changed = self.spa.pump("LOW")
        changed.type.name = "BLOWER"

        def poll(item, at=now):
            self.manager.observe_full("pumps", {"P1": item} if item else {},
                                      self.manager.snapshot(), observed_at=at)

        for invalid in (self.spa.pump("HIGH"), changed, None):
            poll(low)
            poll(invalid)
        poll(low)
        poll(low, now - timedelta(minutes=1))
        poll(low)
        self.assertEqual(self.manager.unresolved_commands, ["pumps:P1"])
        poll(low)
        self.assertEqual(self.manager.unresolved_commands, [])
        self.assertEqual(self.manager.displayed("pumps", "P1"), "LOW")
        self.assertEqual(self.manager.results["pumps:P1"], "unexpected_readback")
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.pending_count, 0)

    async def test_two_confirmed_steps(self):
        self.manager.submit("pumps", "P1", "HIGH")
        self.assertEqual(self.manager.displayed("pumps", "P1"), "HIGH")
        self.assertEqual(self.spa.speed, "OFF")
        await self.finish()
        self.assertEqual(len(self.spa.writes), 2)
        self.assertEqual(self.spa.speed, "HIGH")
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")

    async def test_each_speed_transition_confirms_each_stage(self):
        for start, target, expected in (
            ("OFF", "LOW", ["LOW"]),
            ("OFF", "HIGH", ["LOW", "HIGH"]),
            ("LOW", "HIGH", ["HIGH"]),
            ("LOW", "OFF", ["HIGH", "OFF"]),
            ("HIGH", "OFF", ["OFF"]),
            ("HIGH", "LOW", ["OFF", "LOW"]),
        ):
            with self.subTest(start=start, target=target):
                self.setup_pump(start)
                self.manager.submit("pumps", "P1", target)
                await self.finish()
                self.assertEqual(len(self.spa.writes), len(expected))
                self.assertEqual(self.spa.reads, [start] + [speed for speed in expected for _ in range(2)])
                self.assertEqual(self.manager.results["pumps:P1"], "confirmed")

    async def test_first_two_speed_off_preserves_startup_evidence_across_shared_reads(self):
        self.spa.get_pumps = AsyncMock(return_value=[self.spa.pump("HIGH")])
        self.spa.get_status_full = AsyncMock(return_value=SimpleNamespace(
            properties={"lastUpdated": datetime.now(UTC).isoformat()}, pumps=[self.spa.pump()]
        ))
        # A shared /pumps read for a different command also sees stale HIGH.
        await self.manager._read("pumps")
        self.manager.submit("pumps", "P1", "OFF")
        await self.finish()
        self.assertEqual(self.spa.get_pumps.await_count, 3)
        self.spa.get_status_full.assert_awaited_once()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.spa.speed, "OFF")
        self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")

    async def test_repeated_speed_with_two_stale_reads_never_restarts_cycle(self):
        for start, target in (("HIGH", "OFF"), ("OFF", "LOW"), ("LOW", "HIGH")):
            with self.subTest(target=target):
                self.setup_pump(start)
                old = self.spa.pump()
                snapshot = SimpleNamespace(
                    properties={"lastUpdated": datetime.now(UTC).isoformat()}, pumps=[old]
                )
                self.spa.get_status_full = AsyncMock(return_value=snapshot)
                self.manager.submit("pumps", "P1", target)
                await self.finish()
                self.spa.get_status_full.assert_not_awaited()
                self.spa.get_pumps = AsyncMock(return_value=[old])
                self.manager.submit("pumps", "P1", target)
                await self.finish()
                self.assertEqual(len(self.spa.writes), 1)
                self.assertEqual(self.spa.speed, target)
                self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
                self.spa.get_status_full.assert_awaited_once()

    async def test_panel_change_corroborated_before_repeated_staged_off(self):
        self.setup_pump("HIGH")
        self.manager.submit("pumps", "P1", "OFF")
        await self.finish()
        self.spa.speed = "LOW"
        self.spa.get_status_full = AsyncMock(return_value=SimpleNamespace(
            properties={"lastUpdated": datetime.now(UTC).isoformat()}, pumps=[self.spa.pump()]
        ))
        self.manager.submit("pumps", "P1", "OFF")
        await self.finish()
        self.spa.get_status_full.assert_awaited_once()
        self.assertEqual(self.spa.reads[-6:], ["LOW", "LOW", "HIGH", "HIGH", "OFF", "OFF"])
        self.assertEqual(len(self.spa.writes), 3)
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")

    async def test_unexpected_intermediate_stops(self):
        self.spa.unexpected = True
        self.manager.submit("pumps", "P1", "LOW")
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.displayed("pumps", "P1"), "HIGH")
        self.assertEqual(self.manager.results["pumps:P1"], "unexpected_readback")

    async def test_transient_unexpected_speed_stops_before_second_toggle(self):
        reads = AsyncMock(side_effect=[
            [self.spa.pump(state)] for state in ("OFF", "HIGH", "LOW", "LOW", "HIGH", "HIGH")
        ])
        with patch.object(self.spa, "get_pumps", reads):
            self.manager.submit("pumps", "P1", "HIGH")
            await self.finish()
        self.assertEqual(reads.await_count, 2)
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.results["pumps:P1"], "unexpected_readback")
        self.assertEqual(self.manager.unresolved_commands, ["pumps:P1"])
        self.assertIsNotNone(self.manager.last_unconfirmed_at)
        # A new explicit request must first establish the previous LOW step.
        self.manager.submit("pumps", "P1", "HIGH")
        await self.finish()
        self.assertEqual(self.spa.reads, ["LOW", "LOW", "LOW", "HIGH", "HIGH"])
        self.assertEqual(len(self.spa.writes), 2)
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")
        self.assertEqual(self.manager.unresolved_commands, [])

    async def test_capability_or_identity_change_stops_mid_sequence(self):
        for change in ("CIRCULATION", "BLOWER", "ONE_SPEED", "UNKNOWN", "other_id"):
            with self.subTest(change=change):
                self.setup_pump()
                changed = self.spa.pump("LOW")
                if change == "other_id":
                    changed.id = "P2"
                elif change in ("BLOWER", "CIRCULATION"):
                    changed.type.name = change
                else:
                    changed.speed = change
                normal = self.spa.pump("LOW")
                self.spa.get_pumps = AsyncMock(side_effect=[
                    [self.spa.pump()], [normal], [changed], [normal], [normal]
                ])
                self.manager.submit("pumps", "P1", "HIGH")
                await self.finish()
                self.assertEqual(self.spa.get_pumps.await_count, 3)
                self.assertEqual(len(self.spa.writes), 1)
                self.assertEqual(self.manager.results["pumps:P1"], "unexpected_readback")
                self.assertEqual(self.manager.unresolved_commands, ["pumps:P1"])

    async def test_inconsistent_preflight_never_stages_a_toggle(self):
        self.spa.get_pumps = AsyncMock(side_effect=[
            [self.spa.pump("LOW")], [self.spa.pump("OFF")]
        ])
        self.manager.submit("pumps", "P1", "HIGH")
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")

    async def test_superseded_high_stops_at_confirmed_low(self):
        read = self.spa.get_pumps

        async def supersede():
            if len(self.spa.reads) == 1:
                self.manager.submit("pumps", "P1", "LOW")
            return await read()

        self.spa.get_pumps = supersede
        self.manager.submit("pumps", "P1", "HIGH")
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.spa.speed, "LOW")
        self.assertEqual(self.manager.history[0]["result"], "superseded")
        self.assertEqual(self.manager.results["pumps:P1"], "already_confirmed")

    async def test_lagging_start_state_is_allowed_until_confirmed(self):
        initial = self.spa.pump()
        low = self.spa.pump("LOW")
        self.spa.get_pumps = AsyncMock(side_effect=[[initial], [initial], [low], [low]])
        self.manager.submit("pumps", "P1", "LOW")
        await self.finish()
        self.assertEqual(self.spa.get_pumps.await_count, 4)
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.manager.results["pumps:P1"], "confirmed")

    async def test_ambiguous_intermediate_write_never_repeats_toggle(self):
        write = self.spa.request

        async def lost_response(*args):
            await write(*args)
            raise TimeoutError

        self.spa.request = lost_response
        self.manager.submit("pumps", "P1", "HIGH")
        await self.finish()
        self.assertEqual(len(self.spa.writes), 1)
        self.assertEqual(self.spa.speed, "LOW")
        self.assertEqual(self.manager.results["pumps:P1"], "write_unconfirmed")

    async def test_no_write_when_already_at_speed(self):
        self.manager.submit("pumps", "P1", "OFF")
        await self.finish()
        self.assertEqual(self.spa.writes, [])

    def test_classification(self):
        for type_name, speed, expected in (
            ("JET", "ONE_SPEED", "switch"), ("JET", "TWO_SPEED", "select"),
            ("BLOWER", "ONE_SPEED", "switch"), ("CIRCULATION", "ONE_SPEED", "binary_sensor"),
            ("CIRCULATION", "TWO_SPEED", "binary_sensor"), ("JET", "UNKNOWN", "binary_sensor"),
            ("JET", "THREE_SPEED", "binary_sensor"), ("JET", "MULTI_SPEED", "binary_sensor"),
            ("JET", None, "binary_sensor"), ("BLOWER", "TWO_SPEED", "select"),
        ):
            pump = SimpleNamespace(type=SimpleNamespace(name=type_name), speed=speed)
            self.assertEqual(cm.pump_kind(pump), expected)

    def test_read_only_rejected(self):
        pump = self.spa.pump()
        pump.type.name = "CIRCULATION"
        self.manager.observe_full("pumps", {"P1": pump}, self.manager.snapshot())
        with self.assertRaises(ValueError):
            self.manager.submit("pumps", "P1", True)

    async def test_unknown_speed_rejects_all_commands(self):
        pump = self.spa.pump()
        pump.speed = "THREE_SPEED"
        self.manager.observe_full("pumps", {"P1": pump}, self.manager.snapshot())
        for target in (True, False, "OFF", "LOW", "HIGH"):
            with self.subTest(target=target):
                with self.assertRaisesRegex(ValueError, "Pump is read-only"):
                    self.manager.submit("pumps", "P1", target)
        await self.finish()
        self.assertEqual(self.spa.writes, [])

    def test_error_label(self):
        exc = RuntimeError(SimpleNamespace(status=500))
        self.assertEqual(cm.CommandManager._error_label(exc), "RuntimeError HTTP 500")

    async def test_changed_pump_type_rejects_write(self):
        self.manager.submit("pumps", "P1", "HIGH")
        pump = self.spa.pump()
        pump.type.name = "CIRCULATION"

        async def read_only():
            return [pump]

        self.spa.get_pumps = read_only
        await self.finish()
        self.assertEqual(self.spa.writes, [])
        self.assertEqual(self.manager.results["pumps:P1"], "preflight_failed")
