"""Exercise real HA scheduling, config-entry lifetimes and isolated spa reads."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import storage
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util.file import WriteError

from custom_components import smarttub_enhanced as integration
from custom_components.smarttub_enhanced import (
    binary_sensor,
    button,
    climate,
    controller,
    diagnostics,
    light,
    select,
    sensor,
    switch,
)
from custom_components.smarttub_enhanced.api import (
    APIError,
    LoginFailed,
    Spa,
    SpaReminder,
    SpaStateFull,
)
from custom_components.smarttub_enhanced.const import DOMAIN
from custom_components.smarttub_enhanced.config_flow import SmartTubLightOptionsFlow
from custom_components.smarttub_enhanced.energy import ENERGY_POLL_INTERVAL_MINUTES, EnergyLedger
from custom_components.smarttub_enhanced.energy_coordinator import MONTHLY_SECONDS, EnergyMonitor
from custom_components.smarttub_enhanced.hardware_diagnostics import (
    OPTION_HARDWARE,
    OPTION_HARDWARE_INTERVAL,
)


def mock_spa(spa_id):
    spa = Spa(None, None, id=spa_id, brand="Test", model="Spa")
    status = SpaStateFull(
        spa,
        {
            "lastUpdated": datetime.now(UTC).isoformat(),
            "accountId": "private-account",
            "url": "https://private",
            "token": "private-token",
            "water": {"temperature": 37, "serialNumber": "private-serial"},
            "setTemperature": 38,
            "heatMode": "AUTO",
            "heater": "ON",
            "pumps": [
                {"id": i, "type": "JET", "speed": speed, "state": "OFF"}
                for i, speed in enumerate(("ONE_SPEED", "TWO_SPEED"), 1)
            ],
            "lights": [
                {
                    "zone": 1,
                    "intensity": 0,
                    "mode": "OFF",
                    "color": dict.fromkeys(("red", "green", "blue", "white"), 0),
                }
            ],
        },
    )
    spa.get_status_full = AsyncMock(return_value=status)
    spa.get_status = AsyncMock()
    spa.get_pumps = AsyncMock(return_value=status.pumps)
    spa.get_lights = AsyncMock(return_value=status.lights)
    spa.get_reminders = AsyncMock(
        return_value=[
            SimpleNamespace(
                id="filter",
                name="Filter",
                snoozed=False,
                remaining_days=1,
                reset=AsyncMock(),
                snooze=AsyncMock(),
            )
        ]
    )
    spa.get_debug_status = AsyncMock(return_value={"uptime": {"system": 7200}})
    spa.get_energy_usage = AsyncMock()
    spa.request = AsyncMock()
    return spa


class Coordinators(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.hass = HomeAssistant(directory)
        self.a, self.b = mock_spa("private-first"), mock_spa("private-second")
        self.profiles = {}
        self.entry = ConfigEntry(
            domain=DOMAIN,
            version=1,
            minor_version=1,
            source="user",
            title="Test",
            data={"email": "private-email", "password": "private-password"},
            options={"command_debounce_seconds": 0, "light_profiles": self.profiles},
            unique_id="private-account",
            state=ConfigEntryState.SETUP_IN_PROGRESS,
            discovery_keys=MappingProxyType({}),
            subentries_data=[],
        )
        self.addAsyncCleanup(self.entry._async_process_on_unload, self.hass)
        self.controller = controller.SmartTubController(self.hass)
        self.entry.runtime_data = self.controller
        self.controller.login = AsyncMock(
            return_value=SimpleNamespace(
                id="private-account", get_spas=AsyncMock(return_value=[self.a, self.b])
            )
        )
        self.controller.async_register_devices = Mock()
        self.enterContext(patch.object(controller, "matching_legacy_entries", return_value=[]))
        self.enterContext(
            patch.object(
                sensor.er,
                "async_get",
                return_value=Mock(async_get_entity_id=Mock(return_value=None)),
            )
        )

    async def setup_spas(self):
        await self.controller.async_setup_entry(self.entry)
        await asyncio.gather(*self.entry._background_tasks)
        self.entities = {}
        self.by_platform = {}

        def add(platform, entities):
            for entity in entities:
                # HA scopes unique IDs to each entity platform.
                key = (platform, entity.unique_id)
                self.assertNotIn(key, self.by_platform)
                self.by_platform[key] = entity
                self.entities[entity.unique_id] = entity

        for module in (button, binary_sensor, sensor, climate, light, switch, select):
            await module.async_setup_entry(self.hass, self.entry, partial(add, module))
        self.op = self.controller.coordinators[self.a.id]
        self.reminders = self.controller.reminder_coordinators[self.a.id]
        self.hardware = self.controller.hardware_coordinators[self.a.id]

    def entity(self, key):
        return self.entities[f"{self.a.id}-{key}"]

    async def test_gap_search_resumes_from_disk_after_failed_window(self):
        # As in the migration tests, exercise real Store files synchronously.
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        today = datetime.now(UTC).date()
        start = today - timedelta(days=70)
        later = start + timedelta(days=31)
        monitor = EnergyMonitor(self.hass, self.entry, self.a)
        await monitor.store.async_save(EnergyLedger(start, monitor.factor).export())
        monitor.query = AsyncMock(side_effect=[{}, TimeoutError(), {}])
        await monitor.update()
        self.assertEqual(monitor.query.await_count, 3)  # daily, one gap, monthly
        self.assertEqual(monitor.query.await_args_list[1].args, (start, later))

        restarted = EnergyMonitor(self.hass, self.entry, self.a)
        restarted.query = AsyncMock(side_effect=[{}, {later.isoformat(): 2.5}, {}])
        values = await restarted.update()
        self.assertEqual(restarted.query.await_count, 3)
        self.assertEqual(restarted.query.await_args_list[1].args[0], later)
        self.assertEqual(values["energy_cumulative"], 2.5)
        self.assertNotIn(start.isoformat(), restarted.ledger.daily)
        self.assertIsNone(values["energy_last_14_days"])

    async def test_damaged_energy_history_is_preserved_until_repaired(self):
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        monitor = EnergyMonitor(self.hass, self.entry, self.a)
        saved = EnergyLedger(yesterday, monitor.factor, {yesterday.isoformat(): 55.0})
        await monitor.store.async_save(saved.export())
        path = Path(monitor.store.path)
        original = path.read_bytes()
        envelope = json.loads(original)
        monitor.query = AsyncMock(return_value={})
        for invalid in (
            b"{", b"{}", json.dumps({**envelope, "data": None}).encode(),
            json.dumps({**envelope, "key": "other.spa"}).encode(),
            json.dumps({**envelope, "version": 2}).encode(),
        ):
            with self.subTest(invalid=invalid):
                path.write_bytes(invalid)
                for _ in range(2):
                    with self.assertRaises(UpdateFailed):
                        await monitor.update()
                    self.assertIsNone(monitor.ledger)
                    monitor.query.assert_not_awaited()
                    self.assertEqual(path.read_bytes(), invalid)
        path.write_bytes(original)
        self.assertEqual((await monitor.update())["energy_cumulative"], 55.0)

    async def test_failed_energy_write_retries_before_publishing_total_and_gap(self):
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        today = datetime.now(UTC).date()
        start = today - timedelta(days=70)
        yesterday = (today - timedelta(days=1)).isoformat()
        monitor = EnergyMonitor(self.hass, self.entry, self.a)
        saved = EnergyLedger(start, monitor.factor, {yesterday: 1.5})
        await monitor.store.async_save(saved.export())
        monitor.query = AsyncMock(side_effect=[
            {yesterday: 1.5}, {start.isoformat(): 2.0},
            {yesterday: 1.5}, {}, {},
        ])
        with (
            patch.object(storage, "write_utf8_file_atomic", side_effect=WriteError("disk full")),
            self.assertLogs(storage.__name__, level="ERROR"),
            self.assertRaises(UpdateFailed),
        ):
            await monitor.update()
        self.assertEqual(monitor.ledger.export(), saved.export())
        self.assertEqual(monitor.values(today)["energy_cumulative"], 1.5)
        self.assertIsNone(monitor.daily_at)
        self.assertEqual(await monitor.store.async_load(), saved.export())

        # No further API data is available for the first gap. Keep the missed save.
        values = await monitor.update()
        self.assertEqual(values["energy_cumulative"], 3.5)
        self.assertEqual(monitor.query.await_args_list[3].args[0], start + timedelta(days=31))
        restarted = EnergyMonitor(self.hass, self.entry, self.a)
        self.assertEqual(await restarted.store.async_load(), monitor.ledger.export())
        restarted.query = AsyncMock(return_value={})
        self.assertEqual((await restarted.update())["energy_cumulative"], 3.5)
        self.assertEqual(restarted.ledger.missing(today), 68)

    async def test_first_energy_save_must_succeed_and_unchanged_polls_skip_writes(self):
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        monitor = EnergyMonitor(self.hass, self.entry, self.a)
        monitor.query = AsyncMock(return_value={})
        with (
            patch.object(storage, "write_utf8_file_atomic", side_effect=WriteError("disk full")),
            self.assertLogs(storage.__name__, level="ERROR"),
            self.assertRaises(UpdateFailed),
        ):
            await monitor.update()
        self.assertIsNone(monitor.ledger)
        monitor.query.assert_not_awaited()
        with patch.object(storage, "write_utf8_file_atomic", wraps=storage.write_utf8_file_atomic) as write:
            await monitor.update()
            await monitor.update()
            self.assertEqual(write.call_count, 1)
        self.assertEqual(await monitor.store.async_load(), monitor.ledger.export())

    async def test_restart_during_storage_failure_recovers_from_last_verified_total(self):
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        monitor = EnergyMonitor(self.hass, self.entry, self.a)
        saved = EnergyLedger(yesterday, monitor.factor, {yesterday.isoformat(): 1.5})
        await monitor.store.async_save(saved.export())
        correction = {yesterday.isoformat(): 3.5}
        monitor.query = AsyncMock(return_value=correction)
        with (
            patch.object(storage, "write_utf8_file_atomic", side_effect=WriteError("disk full")),
            self.assertLogs(storage.__name__, level="ERROR"),
            self.assertRaises(UpdateFailed),
        ):
            await monitor.update()
        restarted = EnergyMonitor(self.hass, self.entry, self.a)
        restarted.query = AsyncMock(side_effect=[{}, {}, correction])
        self.assertEqual((await restarted.update())["energy_cumulative"], 1.5)
        self.assertEqual((await restarted.update())["energy_cumulative"], 3.5)
        self.assertEqual((await restarted.store.async_load())["daily"], correction)

    async def test_empty_inventory_retries_setup_and_recovers(self):
        self.controller.login.return_value.get_spas.side_effect = [[], [self.a, self.b]]
        with self.assertRaises(ConfigEntryNotReady) as failure:
            await self.controller.async_setup_entry(self.entry)
        self.assertEqual(failure.exception.translation_key, "no_spas")
        self.assertEqual(failure.exception.retry_after, 60)
        self.controller.async_register_devices.assert_not_called()
        self.assertFalse(self.controller.coordinators)
        self.assertFalse(self.entry._background_tasks)
        await self.setup_spas()
        self.assertTrue(self.entity("pump-1").available)
        self.controller.async_register_devices.assert_called_once()

    async def test_stalled_inventory_retries_setup_before_registering_devices(self):
        self.controller.login.return_value.get_spas.side_effect = asyncio.Event().wait
        with patch.object(controller, "POLLING_TIMEOUT", 0.01), self.assertRaises(ConfigEntryNotReady):
            await self.controller.async_setup_entry(self.entry)
        self.controller.async_register_devices.assert_not_called()
        self.assertFalse(self.controller.coordinators)

    async def test_filtration_discovery_and_edits(self):
        await self.setup_spas()
        self.assertNotIn(f"{self.a.id}-primary_filtration_duration", self.entities)
        primary = {"cycle": 1, "startHour": 0, "duration": 5, "mode": "NORMAL"}
        secondary = {"mode": "INFREQUENT", "enabled": False}

        def report():
            self.a.get_status_full.return_value = SpaStateFull(self.a, {
                "primaryFiltration": primary, "secondaryFiltration": secondary,
            })

        async def apply(method, path, body):
            if "primaryFiltrationConfig" in body:
                primary.update(body["primaryFiltrationConfig"])
            else:
                secondary["mode"] = body["secondaryFiltrationConfig"]
            report()

        report()
        await self.op.async_refresh()
        start = self.entity("primary_filtration_start_hour")
        duration = self.entity("primary_filtration_duration")
        mode = self.entity("secondary_filtration_mode")
        self.assertEqual(start.current_option, "00:00")
        self.assertEqual(duration.current_option, "5 h")
        self.assertEqual(mode.current_option, "infrequent")
        self.assertEqual(len(start.options), 24)
        self.assertEqual(len(duration.options), 23)
        self.a.request.side_effect = apply
        await start.async_select_option("23:00")
        await duration.async_select_option("6 h")
        self.a.request.assert_awaited_with("PATCH", "config", {"primaryFiltrationConfig": {
            "cycle": 1, "startHour": 23, "duration": 6, "mode": "NORMAL",
        }})
        await mode.async_select_option("away")
        self.a.request.assert_awaited_with("PATCH", "config", {"secondaryFiltrationConfig": "AWAY"})
        await mode.async_select_option("away")
        self.assertEqual(self.a.request.await_count, 3)
        with self.assertRaises(HomeAssistantError):
            await duration.async_select_option("1 h")
        self.a.request.side_effect = None
        for control, value in ((start, "09:00"), (duration, "3 h")):
            with self.assertRaises(HomeAssistantError):
                await control.async_select_option(value)
        self.assertEqual(self.a.request.await_count, 4)
        self.assertEqual(start.current_option, "23:00")
        primary.pop("duration")
        report()
        await self.op.async_refresh()
        self.assertFalse(start.available)
        self.assertFalse(duration.available)
        self.assertTrue(mode.available)

    async def test_spa_heating_presets(self):
        await self.setup_spas()
        thermostat = self.entity("Thermostat")
        self.assertEqual(thermostat.preset_modes, ["auto", "night", "day"])
        for mode in ("SMART", "READY", "REST"):
            with self.assertRaises(ValueError):
                thermostat.commands.submit("config", "heatMode", mode)
        with patch.object(thermostat, "commands") as commands:
            for preset, mode in (("auto", "AUTO"), ("night", "ECONOMY"), ("day", "DAY")):
                commands.displayed.return_value = mode
                self.assertEqual(thermostat.preset_mode, preset)
                await thermostat.async_set_preset_mode(preset)
                commands.submit.assert_called_once_with("config", "heatMode", mode)
                commands.submit.reset_mock()
            for mode in ("SMART", "READY", "REST", None):
                commands.displayed.return_value = mode
                self.assertIsNone(thermostat.preset_mode)
            for preset in ("smart", "ready", "eco", "none"):
                with self.assertRaises(HomeAssistantError):
                    await thermostat.async_set_preset_mode(preset)
            commands.submit.assert_not_called()

    async def test_nominal_schedule_and_ids(self):
        await self.setup_spas()
        self.assertEqual(self.op.update_interval, timedelta(seconds=60))
        self.assertEqual(self.reminders.update_interval, timedelta(hours=6))
        self.assertIsNone(self.hardware.update_interval)
        self.assertEqual(ENERGY_POLL_INTERVAL_MINUTES, 60)
        self.assertEqual(MONTHLY_SECONDS, 21600)
        self.assertEqual(self.entity("Thermostat").native_target_temperature, 38)
        self.assertFalse(self.entity("pump-1").is_on)
        self.assertEqual(self.entity("pump-2").current_option, "Off")
        self.assertFalse(self.entity("light-1").is_on)
        self.assertEqual(self.entity("water_temperature").native_value, 37)
        self.assertIsNotNone(self.entity("last_communication").native_value)
        self.assertIsNotNone(self.entity("last_spa_status_update").native_value)
        self.assertLess(self.entity("spa_status_age").native_value, 10)
        self.assertFalse(self.entity("stale_response").is_on)
        self.a.get_status_full.assert_awaited_once()
        self.a.get_reminders.assert_awaited_once()
        self.a.get_status.assert_not_awaited()
        self.a.get_lights.assert_not_awaited()
        self.a.get_pumps.assert_not_awaited()
        self.a.get_debug_status.assert_not_awaited()

    async def test_late_pump_confirmation_reopens_settings_without_writing(self):
        await self.setup_spas()
        manager = self.controller.commands[self.a.id]
        manager.confirmation = 0.03
        manager.submit("pumps", 1, True)
        await manager._tasks["pumps"]
        manager._guard_until["pumps"] = 0
        blocked = SmartTubLightOptionsFlow._reload_blocked
        self.assertTrue(blocked(self.controller))
        status = self.a.get_status_full.return_value
        status.pumps[0].state = status.pumps[0].PumpState.HIGH
        status.properties["lastUpdated"] = datetime.now(UTC).isoformat()
        await self.op.async_refresh()
        self.a.get_status_full.side_effect = TimeoutError
        await self.op.async_refresh()
        self.a.get_status_full.side_effect = None
        await self.op.async_refresh()
        self.assertTrue(blocked(self.controller))
        for online in (False, True):
            status.properties["online"] = online
            status.properties["lastUpdated"] = datetime.now(UTC).isoformat()
            await self.op.async_refresh()
            self.assertTrue(blocked(self.controller))
        status.properties["lastUpdated"] = datetime.now(UTC).isoformat()
        await self.op.async_refresh()
        self.assertFalse(blocked(self.controller))
        self.assertTrue(self.entity("pump-1").is_on)
        self.a.request.assert_awaited_once_with("POST", "pumps/1/toggle")
        self.assertEqual(self.a.get_pumps.await_count, 2)

    async def test_manual_isolation_and_recovery(self):
        await self.setup_spas()
        for key, request in (
            ("refresh_advanced_diagnostics", self.a.get_debug_status),
            ("refresh_maintenance_reminders", self.a.get_reminders),
            ("refresh_spa_status", self.a.get_status_full),
        ):
            entity = self.entity(key)
            count = request.await_count
            request.side_effect = TimeoutError
            with self.assertRaises(HomeAssistantError):
                await entity.async_press()
            self.assertTrue(entity.available)
            if key != "refresh_spa_status":
                self.assertTrue(self.op.last_update_success)
            request.side_effect = None
            await entity.async_press()
            self.assertEqual(request.await_count, count + 2)
        self.assertEqual(self.entity("module_uptime").native_value, 2)
        self.assertIsNone(self.hardware.update_interval)
        self.assertEqual(self.a.get_reminders.await_count, 3)
        self.assertEqual(self.a.get_status_full.await_count, 3)
        self.a.get_energy_usage.assert_not_awaited()
        self.b.get_reminders.assert_awaited_once()
        self.b.get_status_full.assert_awaited_once()
        self.b.get_debug_status.assert_not_awaited()

    async def test_startup_failure_then_discovery(self):
        self.a.get_reminders.side_effect = TimeoutError
        self.a.get_status_full.side_effect = APIError("fail", status=502)
        await self.setup_spas()
        self.assertNotIn(f"{self.a.id}-pump-1", self.entities)
        self.assertIn(f"{self.b.id}-pump-1", self.entities)
        self.assertFalse(self.entity("api_connected").is_on)
        self.assertIsNone(self.entity("stale_response").is_on)
        self.a.get_status_full.side_effect = None
        await self.entity("refresh_spa_status").async_press()
        self.assertTrue(self.entity("pump-1").available)
        self.a.get_reminders.side_effect = None
        await self.entity("refresh_maintenance_reminders").async_press()
        self.assertTrue(self.entity("reminder-filter").available)
        await self.reminders.async_refresh()
        await self.op.async_refresh()

    async def test_broken_profile_allows_off_diagnostics_and_recommissioning(self):
        self.hass.config_entries = Mock()
        self.hass.config_entries.async_get_known_entry.return_value = self.entry
        stored = {self.a.id: None, self.b.id: {"1": "j375_exterior"}}
        self.profiles.update(stored)
        await self.setup_spas()
        zone = self.entity("light-1")
        with self.assertRaises(HomeAssistantError):
            await zone.async_turn_on()
        with patch.object(zone.commands, "submit") as submit:
            await zone.async_turn_off()
            submit.assert_called_once()
        report = await diagnostics.async_get_config_entry_diagnostics(self.hass, self.entry)
        self.assertEqual(report["spas"][0]["lighting_commissioning"]["profiles"], {})
        flow = SmartTubLightOptionsFlow()
        flow.hass = self.hass
        flow.handler = self.entry.entry_id
        await flow.async_step_lighting()
        result = await flow.async_step_select_zones({"selection": "0"})
        self.addAsyncCleanup(flow._session.close, cleanup=False)
        self.assertEqual(result["step_id"], "start")
        self.assertEqual(flow._profiles[self.a.id]["1"], {"modes": []})
        self.assertEqual(flow._profiles[self.b.id], {"1": "j375_exterior"})
        self.assertIsNone(stored[self.a.id])
        self.a.request.assert_not_awaited()

    async def test_incomplete_discovery_blocks_commissioning_but_keeps_valid_lights(self):
        self.hass.config_entries = Mock()
        self.hass.config_entries.async_get_known_entry.return_value = self.entry
        self.a.get_status_full.return_value = SpaStateFull(self.a, {"lights": [
            {"zone": 1, "mode": "OFF", "intensity": 0}, {"zone": 2, "mode": "ON"}
        ]})
        await self.setup_spas()
        self.assertTrue(self.entity("light-1").available)
        flow = SmartTubLightOptionsFlow()
        flow.hass = self.hass
        flow.handler = self.entry.entry_id
        await flow.async_step_lighting()
        result = await flow.async_step_select_zones({"selection": "0"})
        self.assertEqual(result["reason"], "incomplete_light_inventory")
        self.assertIsNone(self.controller.commands[self.a.id].commissioning)
        self.a.request.assert_not_awaited()

    async def test_repair_one_light_preserves_restrictions_on_missing_zones_and_other_spas(self):
        from custom_components.smarttub_enhanced.light_profiles import profile_for

        self.hass.config_entries = Mock()
        self.hass.config_entries.async_get_known_entry.return_value = self.entry
        self.profiles.update({self.a.id: None, self.b.id: []})
        self.b.get_status_full.return_value = SpaStateFull(self.b, {})
        await self.setup_spas()
        flow = SmartTubLightOptionsFlow()
        flow.hass = self.hass
        flow.handler = self.entry.entry_id
        await flow.async_step_lighting()
        await flow.async_step_select_zones({"selection": "1"})
        self.addAsyncCleanup(flow._session.close, cleanup=False)
        flow._zone = flow._selected[0]
        flow._outcomes = {"RED": "verified"}
        flow._colour_changing = True
        flow._assessments = {}
        flow._physical_review = True
        flow._session.reset_all = AsyncMock(return_value=True)
        flow._session.verify_off = AsyncMock(return_value=True)
        await flow._finish_zone()
        result = await flow.async_step_boundary({"answer": "yes"})
        self.assertEqual(result["type"], "create_entry")
        saved = json.loads(json.dumps(result["data"]))
        self.assertEqual(profile_for(saved, self.a.id, 1).modes, ("RED",))
        self.assertFalse(profile_for(saved, self.a.id, 2).modes)
        self.assertFalse(profile_for(saved, self.b.id, 1).modes)
        self.assertEqual(saved["light_profiles"][self.b.id], [])
        self.assertEqual(self.profiles, {self.a.id: None, self.b.id: []})
        self.assertTrue(profile_for(saved, "new-spa", 1).modes)

    async def test_inventory_arrival_disappearance_and_recovery(self):
        status = self.a.get_status_full.return_value
        reminders = self.a.get_reminders.return_value
        self.a.get_status_full.return_value = SpaStateFull(self.a, {})
        self.a.get_reminders.return_value = []
        await self.setup_spas()
        for key in ("pump-1", "pump-2", "light-1", "externalsensor-cover", "reminder-filter"):
            self.assertNotIn(f"{self.a.id}-{key}", self.entities)
        populated = SpaStateFull(self.a, {
            **status.properties,
            "sensors": [{"address": "cover", "name": "{cover-left}", "magnet": True}],
        })
        self.a.get_status_full.return_value = populated
        self.a.get_reminders.return_value = reminders
        await self.op.async_refresh()
        await self.reminders.async_refresh()
        devices = [self.entity(key) for key in (
            "pump-1", "pump-2", "light-1", "externalsensor-cover", "reminder-filter"
        )]
        self.assertTrue(all(device.available for device in devices))
        self.a.get_status_full.return_value = SpaStateFull(self.a, {
            **status.properties, "pumps": [], "lights": [], "sensors": [],
        })
        self.a.get_reminders.return_value = []
        await self.op.async_refresh()
        await self.reminders.async_refresh()
        self.assertTrue(all(not device.available for device in devices))
        self.assertIsNone(devices[0].is_on)
        self.assertIsNone(devices[1].current_option)
        self.assertIsNone(devices[2].is_on)
        self.assertIsNone(devices[2].brightness)
        self.assertEqual(devices[2].extra_state_attributes, {})
        self.assertIsNone(devices[3].is_on)
        self.assertIsNone(devices[4].is_on)
        with self.assertRaises(ValueError):
            self.controller.commands[self.a.id].submit("pumps", 1, True)
        with self.assertRaises(HomeAssistantError):
            await devices[2].async_turn_on()
        self.a.request.assert_not_awaited()
        self.assertTrue(self.entities[f"{self.b.id}-pump-1"].available)
        self.a.get_status_full.return_value = populated
        self.a.get_reminders.return_value = reminders
        await self.op.async_refresh()
        await self.reminders.async_refresh()
        self.assertTrue(all(device.available for device in devices))
        self.a.get_pumps.assert_not_awaited()
        self.a.get_lights.assert_not_awaited()

    async def test_pump_capability_changes_reuse_platform_ids(self):
        await self.setup_spas()
        original = self.entity("pump-1")
        status = self.a.get_status_full.return_value

        async def refresh(kind, speed):
            self.a.get_status_full.return_value = SpaStateFull(self.a, {
                **status.properties,
                "pumps": [{"id": "1", "type": kind, "speed": speed, "state": "OFF"}],
            })
            await self.op.async_refresh()

        await refresh("JET", "TWO_SPEED")
        speed = self.entity("pump-1")
        self.assertIsInstance(speed, select.SmartTubPumpSpeed)
        self.assertEqual(speed.current_option, "Off")
        self.assertFalse(original.available)
        self.assertIsNone(original.is_on)
        for kind, capability in (("JET", "UNKNOWN"), ("CIRCULATION", "ONE_SPEED")):
            await refresh(kind, capability)
            monitor = self.entity("pump-1")
            self.assertIsInstance(monitor, binary_sensor.SmartTubPumpStatus)
            self.assertTrue(monitor.available)
            self.assertFalse(speed.available)
            self.assertIsNone(speed.current_option)
            self.assertFalse(original.available)
            with self.assertRaises(ValueError):
                await original.async_turn_on()
            with self.assertRaises(ValueError):
                await speed.async_select_option("High")
        await refresh("JET", "ONE_SPEED")
        self.assertTrue(original.available)
        self.assertFalse(original.is_on)
        self.assertFalse(monitor.available)
        self.assertIsNone(monitor.is_on)
        self.assertFalse(speed.available)
        self.a.request.assert_not_awaited()

    async def test_bad_fault_metadata_does_not_discard_operational_data(self):
        await self.setup_spas()
        status = self.a.get_status_full.return_value
        status.error_code = 19
        self.a.get_errors = self.a.__class__.get_errors.__get__(self.a)
        self.a.request.return_value = {"content": [{"code": 19}]}
        await self.op.async_refresh()
        self.assertTrue(self.op.last_update_success)
        self.assertTrue(self.entity("Error").is_on)
        self.assertEqual(self.entity("Error").extra_state_attributes, {"error_code": 19})
        self.assertTrue(self.entity("pump-1").available)
        status.error_code = None
        await self.op.async_refresh()
        self.assertIsNone(self.entity("Error").is_on)
        self.assertIn(self.a.id, self.controller._error_details)
        status.error_code = 0
        await self.op.async_refresh()
        self.assertFalse(self.entity("Error").is_on)
        self.assertNotIn(self.a.id, self.controller._error_details)

    async def test_date_based_reminder_countdown_and_reset(self):
        start = datetime.now(UTC) - timedelta(days=31)
        def rinse(date):
            return SpaReminder(self.a, id="rinse", name="Filter Clean", state="INACTIVE",
                               startDate=date.isoformat(), durationDays=30,
                               snoozed=False, remainingDuration=0)

        old = rinse(start)
        self.a.get_reminders.return_value = [old]
        await self.setup_spas()
        sensor = self.entity("reminder-rinse")
        self.assertTrue(sensor.is_on)
        self.assertEqual(old.days_at(start + timedelta(days=29, hours=23)), 1)
        self.assertEqual(old.days_at(start + timedelta(days=30)), 0)
        new = rinse(datetime.now(UTC))
        self.a.request = AsyncMock()
        self.a.get_reminders.return_value = [new]
        await self.entity("reset-reminder-rinse").async_press()
        self.a.request.assert_awaited_once_with("PATCH", "reminders/rinse", {"remainingDuration": 30, "reset": True})
        self.assertEqual(sensor.extra_state_attributes, {"days": 30, "snoozed": False})
        self.assertFalse(sensor.is_on)
        sensor.hass = self.hass
        with patch.object(binary_sensor, "async_track_point_in_utc_time") as timer:
            sensor._schedule_countdown()
            tick = timer.call_args.args[2]
            self.assertEqual(tick, new.start_date + timedelta(days=1))
            with patch.object(binary_sensor.dt_util, "utcnow", return_value=tick), patch.object(
                sensor, "async_write_ha_state"
            ) as write:
                await sensor._tick(tick)
                write.assert_called_once()
                self.assertEqual(sensor.extra_state_attributes["days"], 29)
                self.assertEqual(timer.call_args.args[2], tick + timedelta(days=1))
                self.assertEqual(self.a.get_reminders.await_count, 2)
            sensor._cancel_countdown()
        new.state = "ACTIVE"
        self.assertTrue(sensor.is_on)
        new.state = "INACTIVE"
        new.duration_days = True
        self.assertTrue(sensor.is_on)
        self.assertFalse(self.entity("reset-reminder-rinse").available)

    async def test_reset_buttons_and_unconfirmed_guard(self):
        def reminder(name, days):
            return SpaReminder(self.a, id=name.lower().replace(" ", ""), name=name,
                               state="INACTIVE", remainingDuration=days, snoozed=False)
        items = [reminder("ProClear", 174), reminder("Refresh Water", 179),
                 reminder("ClearRay", 165), reminder("Other", 0)]
        self.a.get_reminders.return_value = items
        self.a.request = AsyncMock()
        await self.setup_spas()
        self.assertEqual(len([k for k in self.entities if "-reset-reminder-" in k]), 3)
        pro = self.entity("reset-reminder-proclear")
        self.a.get_reminders.return_value = [reminder("ProClear", 180), *items[1:]]
        await pro.async_press()
        self.assertEqual(self.entity("reminder-proclear").extra_state_attributes["days"], 180)
        with self.assertRaises(HomeAssistantError):
            await pro.async_press()
        water = self.entity("reset-reminder-refreshwater")
        with self.assertRaises(HomeAssistantError):
            await water.async_press()
        self.assertEqual(self.a.request.await_count, 2)
        self.a.request.assert_awaited_with("PATCH", "reminders/refreshwater", {"remainingDuration": 180, "reset": True})
        self.a.get_reminders.return_value = []
        await self.reminders.async_refresh()
        self.assertFalse(water.available)
        with self.assertRaises(HomeAssistantError):
            await water.async_press()
        self.assertEqual(self.a.request.await_count, 2)

    async def test_clearray_reset_confirms_days_with_unchanged_active_timestamp(self):
        def bulb(days):
            return SpaReminder(self.a, id="uv", name="ClearRay", state="INACTIVE",
                               remainingDuration=days, snoozed=False,
                               activeTimestamp="2026-06-06T14:00:58Z")

        self.a.get_reminders.return_value = [bulb(165)]
        self.a.request = AsyncMock()
        await self.setup_spas()
        self.a.get_reminders.return_value = [bulb(365)]
        await self.entity("reset-reminder-uv").async_press()
        self.a.request.assert_awaited_once_with(
            "PATCH", "reminders/uv", {"remainingDuration": 365, "reset": True}
        )
        self.assertEqual(self.entity("reminder-uv").extra_state_attributes["days"], 365)

    async def test_concurrent_reset_button_only_writes_once(self):
        item = SpaReminder(self.a, id="pro", name="ProClear", remainingDuration=174,
                           state="INACTIVE", snoozed=False)
        self.a.get_reminders.return_value = [item]
        await self.setup_spas()
        reset = self.entity("reset-reminder-pro")
        started, release = asyncio.Event(), asyncio.Event()

        async def hold(*args):
            started.set()
            await release.wait()
            raise TimeoutError

        self.a.request = AsyncMock(side_effect=hold)
        first = asyncio.create_task(reset.async_press())
        await asyncio.wait_for(started.wait(), 2)
        try:
            with self.assertRaises(HomeAssistantError):
                await reset.async_press()
        finally:
            release.set()
        with self.assertRaises(HomeAssistantError):
            await first
        self.a.request.assert_awaited_once()

    async def test_reminder_actions(self):
        await self.setup_spas()
        reminder = self.entity("reminder-filter")
        await reminder.async_reset(7)
        reminder.reminder.reset.assert_awaited_once_with(7)
        self.assertEqual(self.a.get_reminders.await_count, 2)
        # HA's request debouncer batches follow-up actions.
        self.reminders._debounced_refresh.async_cancel()
        await reminder.async_snooze(2)
        reminder.reminder.snooze.assert_awaited_once_with(2)
        self.assertEqual(self.a.get_reminders.await_count, 3)
        self.a.get_status_full.assert_awaited_once()
        self.b.get_reminders.assert_awaited_once()

    async def test_overlap_joins_existing_read(self):
        await self.setup_spas()
        release = asyncio.Event()
        started = asyncio.Event()

        async def wait_for_reply():
            started.set()
            await release.wait()
            return self.a.get_status_full.return_value

        self.a.get_status_full.side_effect = wait_for_reply
        press = self.entity("refresh_spa_status").async_press
        scheduled = asyncio.create_task(self.op.async_refresh())
        await asyncio.wait_for(started.wait(), 1)
        first, second = asyncio.create_task(press()), asyncio.create_task(press())
        await asyncio.sleep(0)
        self.assertFalse(first.done())
        release.set()
        await asyncio.gather(first, second, scheduled)
        await press()
        self.assertEqual(self.a.get_status_full.await_count, 2)

    async def test_backoff_native_schedule_and_recovery(self):
        await self.setup_spas()
        updates = Mock()
        self.entry.async_on_unload(self.op.async_add_listener(updates))
        self.a.get_status_full.side_effect = APIError("gateway", status=504)
        self.op._success_at -= 60
        for i, interval in enumerate((60, 120, 240, 300, 300), 1):
            await self.op.async_refresh()
            self.assertEqual(self.op.update_interval.total_seconds(), interval)
            self.assertEqual(self.op.failures, i)
            self.assertEqual(updates.call_count, i)
            self.assertEqual(self.entity("pump-1").available, i == 1)
            self.assertFalse(self.entity("api_connected").is_on)
            self.assertIsNone(self.entity("stale_response").is_on)
            self.assertEqual(
                self.controller.coordinators[self.b.id].update_interval.total_seconds(), 60
            )
            self.assertTrue(self.entities[f"{self.b.id}-pump-1"].available)
            self.assertIn("504", self.controller.communication[self.a.id].last_error)
        self.a.get_status_full.side_effect = None
        await self.entity("refresh_spa_status").async_press()
        self.assertEqual(self.op.failures, 0)
        self.assertTrue(self.entity("pump-1").available)
        self.assertEqual(self.op.update_interval.total_seconds(), 60)
        self.assertTrue(self.entity("api_connected").is_on)

    async def test_cached_success_preserves_targeted_state_and_pauses_learning(self):
        await self.setup_spas()
        monitor = self.controller.thermal_monitors[self.a.id] = Mock()
        manager = self.controller.commands[self.a.id]
        manager.confirmed["pumps"][1] = SimpleNamespace(
            speed="ONE_SPEED", type=SimpleNamespace(name="JET"), state=SimpleNamespace(name="HIGH")
        )
        manager.confirmed["config"]["setTemperature"] = 39
        status = self.a.get_status_full.return_value
        recent = status.properties["lastUpdated"]
        status.properties["lastUpdated"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        await self.op.async_refresh()
        await self.op.async_refresh()
        self.assertTrue(self.entity("api_connected").is_on)
        self.assertTrue(self.entity("stale_response").is_on)
        self.assertTrue(self.entity("pump-1").is_on)
        self.assertTrue(self.entity("pump-1").available)
        self.assertEqual(self.entity("Thermostat").native_target_temperature, 39)
        monitor.observe.assert_not_called()
        self.assertEqual(monitor.disconnect.call_count, 2)
        monitor.disconnect.assert_called_with("repeated_older_snapshot")
        status.properties["lastUpdated"] = recent
        await self.op.async_refresh()
        self.assertFalse(self.entity("stale_response").is_on)
        self.assertFalse(self.entity("pump-1").is_on)
        monitor.observe.assert_called_once_with(status)
        self.a.get_pumps.assert_not_awaited()
        self.a.get_lights.assert_not_awaited()

    async def test_elapsed_age_expires_cache_on_first_failure(self):
        await self.setup_spas()
        self.op._success_at -= 181
        self.a.get_status_full.side_effect = TimeoutError
        await self.op.async_refresh()
        self.assertFalse(self.entity("pump-1").available)
        self.assertTrue(self.entity("last_communication").available)

    async def test_retry_after_and_auth(self):
        await self.setup_spas()
        self.a.get_status_full.side_effect = APIError("rate", status=429, retry_after=600)
        await self.op.async_refresh()
        self.assertGreaterEqual(self.op.update_interval.total_seconds(), 600)
        with self.assertRaises(HomeAssistantError):
            await self.entity("refresh_spa_status").async_press()
        await self.op.async_request_refresh()
        self.assertEqual(self.a.get_status_full.await_count, 2)
        self.a.get_status_full.side_effect = LoginFailed("auth")
        with patch.object(ConfigEntry, "async_start_reauth_if_available") as reauth:
            await self.op.async_refresh()
            reauth.assert_called_once_with(self.hass)
        self.assertIsInstance(self.op.last_exception, ConfigEntryAuthFailed)
        self.assertFalse(self.entity("pump-1").available)
        self.assertEqual(self.op.failures, 1)

    async def test_redacted_diagnostics(self):
        await self.setup_spas()
        await self.entity("refresh_advanced_diagnostics").async_press()
        report = await diagnostics.async_get_config_entry_diagnostics(self.hass, self.entry)
        self.assertNotIn("private", json.dumps(report, default=str))
        spa = report["spas"][0]
        self.assertEqual(spa["freshness"]["freshness"], "fresh")
        self.assertFalse(spa["automatic_hardware_monitoring"])
        self.assertIsNotNone(spa["last_successful_maintenance_refresh"])
        self.assertIsNotNone(spa["last_successful_hardware_refresh"])
        self.a.get_status_full.assert_awaited_once()

    async def test_entry_unload_cancels_confirmation(self):
        await self.setup_spas()
        manager = self.controller.commands[self.a.id]
        manager.submit("pumps", 1, True)
        await asyncio.sleep(0)
        self.assertIn("pumps", manager.confirmation_delays)
        await self.entry._async_process_on_unload(self.hass)
        self.assertEqual(manager.confirmation_delays, {})
        self.assertTrue(manager._tasks["pumps"].cancelled())
        self.assertEqual(manager.pending_count, 0)
        self.a.request.assert_awaited_once()
        self.assertIsNone(self.op._unsub_refresh)

    async def test_option_migration_preserves_other_settings(self):
        entry = SimpleNamespace(
            options={OPTION_HARDWARE: True, OPTION_HARDWARE_INTERVAL: 5, "light_profiles": {"v": 1}}
        )
        config = Mock(async_forward_entry_setups=AsyncMock())
        hass = SimpleNamespace(config_entries=config)
        with patch.object(controller.SmartTubController, "async_setup_entry", AsyncMock()):
            await integration.async_setup_entry(hass, entry)
        config.async_update_entry.assert_called_once_with(
            entry, options={OPTION_HARDWARE: True, "light_profiles": {"v": 1}}
        )
