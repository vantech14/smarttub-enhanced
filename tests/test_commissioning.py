"""Offline commissioning model and session tests."""
import asyncio
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/commissioning.py"
spec = importlib.util.spec_from_file_location("smarttub_commissioning_test", path)
cm = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cm
spec.loader.exec_module(cm)


class Profiles(unittest.TestCase):
    def test_scan_plan_and_classification(self):
        self.assertEqual(cm.scan_plan({"RED": "verified", "BLUE": "verified", "HIGH_SPEED_WHEEL": "verified",
                                       "LOW_SPEED_WHEEL": "accepted_physical_no"}, "INTERIOR"),
                         ("RED", "HIGH_SPEED_WHEEL"))
        self.assertEqual(cm.classify_samples({str(x): 60 for x in cm.PROBES})["dimming"], "unverified")
        self.assertEqual(cm.classify_samples({str(x): max(25, min(75, x)) for x in cm.PROBES})["dimming"], "restricted")

    def test_ignored_and_uncertain_are_distinct(self):
        records = [{"requested": level, "before": 60, "actual": 60, "outcome": "unchanged"}
                   for level in cm.FIRST_PROBES]
        self.assertEqual(cm.recommend_dimming(records)["dimming"], "mode_only")
        records[-1]["outcome"] = "uncertain"
        self.assertEqual(cm.recommend_dimming(records)["dimming"], "unverified")

    def test_continuous(self):
        profile = cm.build_profile({"RED": "verified", "WHITE": "accepted_physical_no"},
                                   {str(x): x for x in cm.PROBES}, True)
        self.assertEqual(profile["modes"], ["RED"])
        self.assertEqual(profile["dimming"], "continuous")

    def test_stepped(self):
        samples = {str(x): 33 if x <= 33 else 66 if x <= 66 else 100 for x in cm.PROBES}
        profile = cm.build_profile({"ON": "verified"}, samples, True)
        self.assertEqual(profile["steps"], [33, 66, 100])
        self.assertEqual(profile["dimming"], "stepped")

    def test_ambiguous_falls_back(self):
        samples = {str(x): x for x in cm.PROBES}
        samples["34"] = None
        self.assertEqual(cm.build_profile({"ON": "verified"}, samples, True)["dimming"], "on_off")

    def test_physical_required(self):
        self.assertEqual(cm.build_profile({"ON": "accepted_physical_no"}, {}, False)["modes"], [])
        self.assertEqual(cm.build_profile({"ON": "verified"}, {str(x): x for x in cm.PROBES}, False)["dimming"], "on_off")

    def test_order(self):
        lights = [SimpleNamespace(zone=i, properties={"type": name})
                  for i, name in [(2, "EXTERIOR"), (3, "OTHER"), (1, "INTERIOR")]]
        self.assertEqual([x.zone for x in cm.ordered_zones(lights)], [1, 3, 2])
        self.assertEqual(cm.mode_plan("EXTERIOR")[0], "ON")
        self.assertEqual(cm.mode_plan("INTERIOR")[0], "RED")
        self.assertNotIn("AUTO_TIMER_EXTERIOR", cm.mode_plan("EXTERIOR"))


    def test_dimming_never_uses_dynamic_mode(self):
        outcomes = {"RED": "accepted_physical_yes_readback_unconfirmed", "LOW_SPEED_WHEEL": "verified"}
        self.assertEqual(cm.dimming_candidates(outcomes, "INTERIOR"), ())
        outcomes["BLUE"] = "verified"
        self.assertEqual(cm.dimming_candidates(outcomes, "INTERIOR"), ("BLUE",))
        outcomes["RED"] = "verified"
        outcomes["ON"] = "verified"
        self.assertEqual(cm.dimming_candidates(outcomes, "INTERIOR")[0], "RED")
        self.assertEqual(cm.dimming_candidates(outcomes, "EXTERIOR")[0], "ON")

    def test_stage_progress(self):
        for label in ("INTERIOR", "EXTERIOR"):
            plan = cm.mode_plan(label)
            self.assertEqual(cm.mode_progress(plan[0], plan), (1, 1, 10))
            self.assertEqual(cm.mode_progress(plan[9], plan), (1, 10, 10))
            self.assertEqual(cm.mode_progress(plan[10], plan), (2, 1, 6))
            self.assertEqual(cm.mode_progress(plan[-1], plan), (2, 6, 6))


    def test_dimming_summary(self):
        self.assertEqual(cm.dimming_summary({"dimming": "continuous"}), "Continuous dimming (1–100%, sampled)")
        self.assertEqual(cm.dimming_summary({"dimming": "stepped", "steps": [33, 66, 100]}),
                         "Stepped dimming (33%, 66%, 100%)")
        self.assertIn("not fully verified", cm.dimming_summary({"dimming": "on_off"}))


    def test_white_only_plan(self):
        self.assertEqual(cm.mode_plan("INTERIOR", False), ("ON", "WHITE"))
        self.assertEqual(cm.mode_plan("EXTERIOR", False), ("ON", "WHITE"))
        self.assertEqual(cm.dimming_candidates({"RED": "verified", "WHITE": "verified"}, "INTERIOR", False), ("WHITE",))
        profile = cm.build_profile({"WHITE": "verified", "RED": "verified"}, {}, False, False)
        self.assertEqual(profile["modes"], ["WHITE"])
        self.assertFalse(profile["colour_changing"])


class FakeManager:
    def __init__(self):
        self.commissioning = None
        self.reload_pending = False
        self._tasks = {}
        self._pending = {"lights": {}}
        self._uncertain = {"lights": {}}
        self._revision = {"lights": 0}
        self.writes = []
        self.spa = self
        self.level = 0
        self.mode = "OFF"

    def _spawn(self, coro, name):
        return asyncio.create_task(coro, name=name)

    def _notify(self):
        pass

    def _error_label(self, error):
        return type(error).__name__

    async def _read(self, kind):
        return {1: SimpleNamespace(intensity=self.level, mode=SimpleNamespace(name=self.mode))}

    async def request(self, method, path, body):
        self.writes.append(body)
        self.level = body["intensity"]
        self.mode = body["mode"]


class Session(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.manager = FakeManager()
        self.session = cm.CommissioningSession(self.manager, [1])
        self.assertTrue(self.session.acquire())

    async def asyncTearDown(self):
        await self.session.close(cleanup=False)

    async def test_initial_verification_does_not_write(self):
        self.manager.level = 100
        self.assertFalse(await self.session.verify_off())
        self.assertEqual(self.manager.writes, [])
        await self.session.close(cleanup=True)
        self.assertEqual(self.manager.writes, [])

    async def test_exclusive(self):
        other = cm.CommissioningSession(self.manager, [1])
        self.assertFalse(other.acquire())

    async def test_verified_cleanup(self):
        self.session.started = True
        self.manager.level = 100
        self.assertTrue(await self.session.close(cleanup=True))
        self.assertEqual(self.manager.level, 0)
        self.assertIsNone(self.manager.commissioning)

    async def test_stale_brightness_is_not_rounded(self):
        self.assertTrue(await self.session.verify_off())
        self.manager.level = 100
        self.manager.mode = "RED"
        async def ignored(*args, **kwargs):
            pass
        self.manager.request = ignored
        with patch.object(cm, "SETTLE_SECONDS", 0), patch.object(cm, "READBACK_SECONDS", 0.03):
            self.assertIsNone(await self.session.probe(1, "RED", 25))

    async def test_no_write_without_gate(self):
        self.assertIsNotNone(await self.session.send_mode(1, "RED"))
        self.assertIsNone(await self.session.probe(1, "RED", 25))
        self.assertEqual(self.manager.writes, [])

    async def test_dynamic_probe_allowed(self):
        self.assertTrue(await self.session.verify_off())
        with patch.object(cm, "SETTLE_SECONDS", 0):
            self.assertEqual(await self.session.probe(1, "LOW_SPEED_WHEEL", 50), 50)
        self.assertEqual(self.manager.writes, [{"mode": "LOW_SPEED_WHEEL", "intensity": 50}])

    async def test_automatic_scan_mixed_modes(self):
        async def activate(zone, mode):
            return ("combined" if mode == "RED" else "mode_only", 100 if mode == "RED" else 60)
        baselines = {"RED": 100, "HIGH_SPEED_WHEEL": 100, "LOW_SPEED_WHEEL": 60}
        async def probe(zone, mode, level):
            before = baselines[mode]
            if mode == "RED":
                value = level
            elif mode == "HIGH_SPEED_WHEEL":
                value = level if level in (33, 66, 100) else before
            else:
                value = before
            baselines[mode] = value
            return {"requested": level, "before": before, "actual": value,
                    "outcome": "changed" if value != before else
                               "already_at_target" if value == level else "unchanged"}
        self.session._activate_for_scan = activate
        self.session._probe_evidence = probe
        progress = []
        result = await self.session.assess_all(1, ("RED", "HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL"), progress.append)
        self.assertEqual(result["RED"]["dimming"], "continuous")
        self.assertEqual(result["HIGH_SPEED_WHEEL"]["steps"], [33, 66, 100])
        self.assertEqual(result["LOW_SPEED_WHEEL"]["dimming"], "mode_only")
        self.assertEqual(result["LOW_SPEED_WHEEL"]["recommended_dimming"], "mode_only")
        self.assertEqual(progress[-1], 1.0)

    async def test_probe_ignored_requires_both_endpoints(self):
        self.assertTrue(await self.session.verify_off())
        self.manager.level, self.manager.mode = 60, "HIGH_SPEED_WHEEL"
        async def ignored(*args, **kwargs):
            pass
        async def full():
            return SimpleNamespace(lights_complete=True, lights=[SimpleNamespace(zone=1, intensity=60,
                                    mode=SimpleNamespace(name="HIGH_SPEED_WHEEL"))])
        self.manager.request = ignored
        self.manager.get_status_full = full
        real_sleep = asyncio.sleep
        async def fast_sleep(_):
            await real_sleep(0.001)
        with patch.object(cm, "SETTLE_SECONDS", 0), patch.object(cm, "DIMMING_READBACK_SECONDS", 0.04), patch.object(cm.asyncio, "sleep", fast_sleep):
            record = await self.session._probe_evidence(1, "HIGH_SPEED_WHEEL", 33)
            self.assertEqual(record["outcome"], "unchanged")
            self.assertEqual(record["actual"], 60)
            async def conflicting():
                return SimpleNamespace(lights_complete=True, lights=[SimpleNamespace(zone=1, intensity=33,
                                        mode=SimpleNamespace(name="HIGH_SPEED_WHEEL"))])
            self.manager.get_status_full = conflicting
            record = await self.session._probe_evidence(1, "HIGH_SPEED_WHEEL", 33)
            self.assertEqual(record["outcome"], "uncertain")

    async def test_auto_scan_continuous(self):
        self.assertTrue(await self.session.verify_off())
        async def probe(zone, mode, level):
            return level
        self.session.probe = probe
        progress = []
        samples = await self.session.scan_brightness(1, "RED", {"100": 100, "1": 1}, progress.append)
        self.assertEqual(cm.build_profile({"RED": "verified"}, samples, True)["dimming"], "continuous")
        self.assertEqual(progress[-1], 1.0)

    async def test_auto_scan_stepped(self):
        self.assertTrue(await self.session.verify_off())
        async def probe(zone, mode, level):
            return 33 if level <= 33 else 66 if level <= 66 else 100
        self.session.probe = probe
        samples = await self.session.scan_brightness(1, "ON", {"100": 100, "1": 33}, lambda v: None)
        self.assertEqual(cm.build_profile({"ON": "verified"}, samples, True)["steps"], [33, 66, 100])

    async def test_auto_scan_retry_and_unresolved(self):
        probe = AsyncMock(side_effect=[None, 1, 99, None, None] + [67, 34, 75, 25, 66, 10, 50])
        self.session.probe = probe
        samples = await self.session.scan_brightness(1, "RED", {"100": 100, "1": 1}, lambda v: None)
        self.assertEqual(samples["99"], 99)
        self.assertIsNone(samples["33"])
        self.assertEqual(cm.build_profile({"RED": "verified"}, samples, True)["dimming"], "on_off")


class CommissioningReadback(unittest.IsolatedAsyncioTestCase):
    """Exercise both cloud parsers and the commissioning gate together."""

    async def asyncSetUp(self):
        from custom_components.smarttub_enhanced.api import Spa
        from custom_components.smarttub_enhanced.command_manager import CommandManager

        self.spa = Spa(None, None, id="test", brand="Test", model="Spa")
        self.light = {"zone": 1, "mode": "OFF", "intensity": 0.0}
        self.rows = [self.light]
        self.writes = []

        async def request(method, path, body=None):
            if method == "PATCH":
                self.writes.append(body)
                self.light.update(mode=body["mode"], intensity=float(body["intensity"]))
            return {"lights": list(self.rows)}

        self.spa.request = request
        self.manager = CommandManager(
            self.spa, lambda: None, lambda coro, name: asyncio.create_task(coro, name=name)
        )
        self.session = cm.CommissioningSession(self.manager, [1])
        self.assertTrue(self.session.acquire())
        self.addAsyncCleanup(self.session.close, cleanup=False)
        sleep = asyncio.sleep

        async def brief(_):
            await sleep(0.002)

        self.enterContext(patch.object(cm.asyncio, "sleep", brief))
        self.enterContext(patch.object(cm, "SETTLE_SECONDS", 0))
        self.enterContext(patch.object(cm, "READBACK_SECONDS", 0.1))
        self.enterContext(patch.object(cm, "DIMMING_READBACK_SECONDS", 0.1))

    async def test_filtered_rows_cannot_hide_active_zones(self):
        for extra in (
            [{"zone": 2, "mode": "ON"}],
            [{"zone": 2, "intensity": 0}, {"zone": "2", "intensity": 100}],
            [{"zone": "../bad", "intensity": 50}],
            [None],
        ):
            with self.subTest(extra=extra):
                self.rows = [self.light, *extra]
                full = await self.spa.get_status_full()
                self.assertFalse(full.lights_complete)
                self.assertEqual([light.zone for light in full.lights], [1])
                self.assertEqual([light.zone for light in await self.spa.get_lights()], [1])
                self.assertFalse(await self.session.verify_off())
                self.assertIsNotNone(await self.session.send_mode(1, "RED"))
                self.assertEqual(self.writes, [])

    async def test_ambiguous_second_read_blocks_save_and_cleanup_confirmation(self):
        self.assertTrue(await self.session.verify_off())
        self.assertIsNone(await self.session.send_mode(1, "RED"))
        self.light.update(mode="OFF", intensity=0)
        complete = {"lights": [self.light]}
        incomplete = {"lights": [self.light, {"zone": 2}]}
        with patch.object(self.spa, "request", AsyncMock(side_effect=[complete, incomplete])):
            self.assertFalse(await self.session.verify_off())
        self.assertIsNotNone(await self.session.send_mode(1, "BLUE"))
        self.rows = incomplete["lights"]
        with self.assertLogs(cm.__name__, level="WARNING"):
            self.assertFalse(await self.session.close(cleanup=True))
        self.assertEqual([body["mode"] for body in self.writes], ["OFF", "RED", "OFF"])

    async def test_changed_zone_set_stops_brightness_activation(self):
        self.assertTrue(await self.session.verify_off())
        self.rows.append({"zone": 2, "mode": "OFF", "intensity": 0})
        result = await self.session.assess_all(1, ["RED"], lambda value: None)
        self.assertFalse(result["RED"]["activation_verified"])
        self.assertEqual(self.writes, [])

    async def test_whole_decimal_readbacks_verify_dimming_without_rounding_fractions(self):
        self.assertTrue(await self.session.verify_off())
        result = await self.session.assess_all(1, ["RED"], lambda value: None)
        self.assertEqual(result["RED"]["dimming"], "continuous")
        self.assertIs(type(result["RED"]["samples"]["66"]), int)
        self.assertEqual(result["RED"]["samples"]["66"], 66)
        self.light["intensity"] = 66.5
        self.assertEqual((await self.spa.get_lights())[0].intensity, 66.5)
        self.assertEqual((await self.spa.get_status_full()).lights[0].intensity, 66.5)
        writes = len(self.writes)
        result = await self.session._probe_evidence(1, "RED", 33)
        self.assertEqual(result["outcome"], "uncertain")
        self.assertEqual(len(self.writes), writes)


class LightingOptions(unittest.IsolatedAsyncioTestCase):
    """Exercise the actual HA options flow with two offline command managers."""

    async def asyncSetUp(self):
        from custom_components.smarttub_enhanced.command_manager import CommandManager
        from custom_components.smarttub_enhanced.config_flow import SmartTubLightOptionsFlow

        managers = {
            key: CommandManager(
                SimpleNamespace(id=key), lambda: None,
                lambda coro, name: asyncio.create_task(coro, name=name),
            )
            for key in ("spa1", "spa2")
        }
        self.first, self.second = managers.values()
        controller = SimpleNamespace(commands=managers)
        self.entry = SimpleNamespace(runtime_data=controller, options={})
        flow = self.flow = SmartTubLightOptionsFlow()
        flow.hass = Mock()
        flow.handler = "entry"
        flow.hass.config_entries.async_get_known_entry.return_value = self.entry
        flow._spa = self.first.spa
        flow._zone = SimpleNamespace(zone=1, properties={})
        flow._selected = [flow._zone]
        flow._index = 0
        flow._profiles = {}
        flow._outcomes = {"RED": "verified"}
        flow._colour_changing = True
        flow._assessments = {"RED": {"dimming": "continuous"}}
        flow._physical_review = True
        flow._session = cm.CommissioningSession(self.first, [1])
        self.assertTrue(flow._session.acquire())
        self.addAsyncCleanup(flow._session.close, cleanup=False)
        flow._session.verify_off = AsyncMock(return_value=True)
        flow._session.reset_all = AsyncMock(return_value=True)
        await flow._finish_zone()

    async def test_save_rechecks_activity_after_verification_and_allows_retry(self):
        async def start_command_during_readback():
            self.second._pending["pumps"][1] = object()
            return True

        flow = self.flow
        flow._session.verify_off.side_effect = start_command_during_readback
        result = await flow.async_step_boundary({"answer": "yes"})
        self.assertEqual(result["errors"], {"base": "lighting_save_busy"})
        self.assertEqual(result["step_id"], "boundary")
        self.assertEqual(flow._index, 0)
        self.assertFalse(flow._session.closed)
        self.assertEqual(self.entry.options, {})
        self.assertFalse(self.first.reload_pending)
        self.assertFalse(self.second.reload_pending)

        flow._session.verify_off.side_effect = None
        self.second._pending["pumps"].clear()
        result = await flow.async_step_boundary({"answer": "yes"})
        self.assertEqual(flow._session.verify_off.await_count, 2)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["light_profiles"], flow._profiles)
        self.assertTrue(flow._session.closed)
        for manager in (self.first, self.second):
            self.assertTrue(manager.reload_pending)
            with self.assertRaisesRegex(ValueError, "reload pending"):
                manager.submit("config", "setTemperature", 38)
            self.assertFalse(cm.CommissioningSession(manager, [1]).acquire())

    async def test_all_managers_must_be_idle_and_reconciled(self):
        for manager in (self.first, self.second):
            for commands in (manager._pending["config"], manager._uncertain["pumps"]):
                commands[1] = object()
                result = await self.flow.async_step_boundary({"answer": "yes"})
                self.assertEqual(result["errors"], {"base": "lighting_save_busy"})
                commands.clear()
        self.second.commissioning = object()
        result = await self.flow.async_step_boundary({"answer": "yes"})
        self.assertEqual(result["errors"], {"base": "lighting_save_busy"})
        self.assertFalse(self.flow._session.closed)

    async def test_unchanged_options_do_not_block_commands(self):
        self.entry.options = {"light_profiles": self.flow._profiles}
        result = await self.flow.async_step_boundary({"answer": "yes"})
        self.assertEqual(result["type"], "create_entry")
        self.assertFalse(self.first.reload_pending)
        self.assertFalse(self.second.reload_pending)

    async def test_unresolved_light_write_blocks_commissioning(self):
        self.second._uncertain["lights"][1] = object()
        self.assertFalse(cm.CommissioningSession(self.second, [1]).acquire())
        self.assertIsNone(self.second.commissioning)
