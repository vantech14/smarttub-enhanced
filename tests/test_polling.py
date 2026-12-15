"""Mocked polling checks for the development coordinator."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.exceptions import ServiceValidationError

from custom_components.smarttub_enhanced import binary_sensor, climate, sensor
from custom_components.smarttub_enhanced.api import APIError, Spa, SpaReminder, SpaStateFull
from custom_components.smarttub_enhanced.const import (
    ATTR_ERRORS, ATTR_REMINDERS, ATTR_SENSORS, ATTR_STATUS,
)
from custom_components.smarttub_enhanced.controller import SmartTubController
from custom_components.smarttub_enhanced.freshness import Freshness
from custom_components.smarttub_enhanced.telemetry import SpaCommunication


class PollingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.controller = SmartTubController(None)
        self.status = SimpleNamespace(error_code=0, properties={}, pumps=[], lights=[], sensors=[])
        self.spa = SimpleNamespace(
            id="test-spa",
            get_status_full=AsyncMock(return_value=self.status),
            get_reminders=AsyncMock(return_value=[SimpleNamespace(id="test-reminder")]),
            get_errors=AsyncMock(return_value=[]),
        )
        self.controller.spas = [self.spa]
        self.controller.freshness[self.spa.id] = Freshness()
        self.controller.communication[self.spa.id] = SpaCommunication()

    async def test_operational_poll_skips_reminders(self):
        data = await self.controller._get_spa_data(self.spa)
        self.assertIs(data[ATTR_STATUS], self.status)
        self.spa.get_reminders.assert_not_awaited()
        self.spa.get_errors.assert_not_awaited()

    async def test_reminder_poll_skips_operational_status(self):
        data = await self.controller.async_update_reminders(self.spa)
        self.assertIn("test-reminder", data[ATTR_REMINDERS])
        self.spa.get_status_full.assert_not_awaited()

    async def test_fault_cache_change_and_clear(self):
        self.status.error_code = 1
        await self.controller._get_spa_data(self.spa)
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 1)
        self.status.error_code = 2
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 2)
        self.status.error_code = 0
        self.assertEqual((await self.controller._get_spa_data(self.spa))[ATTR_ERRORS], [])
        self.status.error_code = 2
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 3)

    async def test_fault_detail_failure_keeps_current_status(self):
        self.status.error_code = 3
        self.spa.get_errors.side_effect = APIError("test error")
        data = await self.controller._get_spa_data(self.spa)
        self.assertEqual(data[ATTR_STATUS].error_code, 3)
        self.assertEqual(data[ATTR_ERRORS], [])
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 1)


class PartialStatusTests(unittest.IsolatedAsyncioTestCase):
    """Render entities using the same parsed responses as operational polling."""

    def setUp(self):
        self.spa = Spa(None, None, id="test", brand="Test", model="Spa")
        self.spa.request = AsyncMock()
        self.coordinator = SimpleNamespace(
            data={}, last_update_success=True, async_request_refresh=AsyncMock()
        )

    def report(self, **properties):
        status = SpaStateFull(self.spa, properties)
        self.coordinator.data = {
            ATTR_STATUS: status,
            ATTR_SENSORS: {item.address: item for item in status.sensors},
        }

    def test_unknown_fault_code_never_means_clear(self):
        fault = binary_sensor.SmartTubError(self.coordinator, self.spa)
        self.report(errorCode=17)
        self.assertTrue(fault.is_on)
        self.assertEqual(fault.extra_state_attributes, {"error_code": 17})
        for payload in ({"error": True}, {"errorCode": None}, {"errorCode": "0"},
                        {"errorCode": False}, {"errorCode": -1}):
            with self.subTest(payload=payload):
                self.report(**payload)
                self.assertIsNone(fault.is_on)
                self.assertEqual(fault.extra_state_attributes, {})
        self.report(errorCode=0)
        self.assertIs(fault.is_on, False)

    def test_missing_or_malformed_readings_are_unknown(self):
        thermostat = climate.SmartTubThermostat(self.coordinator, self.spa, None)
        online = binary_sensor.SmartTubOnline(self.coordinator, self.spa)
        state = sensor.SmartTubBuiltinSensor(self.coordinator, self.spa, "State", "state")
        for payload in ({}, {"online": 0, "water": None},
                        {"water": {"temperature": "bad"}, "state": [], "heater": {}}):
            with self.subTest(payload=payload):
                self.report(**payload)
                self.assertIsNone(thermostat.native_current_temperature)
                self.assertIsNone(thermostat.hvac_action)
                self.assertIsNone(online.is_on)
                self.assertIsNone(state.native_value)
        self.report(water={"temperature": 37}, online=False, state="READY")
        self.assertEqual(thermostat.native_current_temperature, 37)
        self.assertIs(online.is_on, False)
        self.assertEqual(state.native_value, "ready")

    async def test_incomplete_filtration_renders_and_refuses_writes(self):
        primary = sensor.SmartTubPrimaryFiltrationCycle(self.coordinator, self.spa)
        secondary = sensor.SmartTubSecondaryFiltrationCycle(self.coordinator, self.spa)
        self.report()
        for entity in primary, secondary:
            self.assertIsNone(entity.native_value)
            self.assertEqual(entity.extra_state_attributes, {})
        with self.assertRaises(ServiceValidationError):
            await primary.async_set_primary_filtration(duration=5)
        with self.assertRaises(ServiceValidationError):
            await secondary.async_set_secondary_filtration(mode="frequent")

        settings = {"cycle": 1, "duration": 6, "mode": "NORMAL", "startHour": 0}
        for key in settings:
            with self.subTest(missing=key):
                self.report(primaryFiltration={**settings, key: None})
                self.assertIsNone(primary.native_value)
                with self.assertRaises(ServiceValidationError):
                    await primary.async_set_primary_filtration(start_hour=2)
        self.report(primaryFiltration={**settings, "status": "ACTIVE"},
                    secondaryFiltration={"status": "INACTIVE", "lastUpdated": "bad"})
        self.assertEqual(primary.native_value, "active")
        self.assertEqual(primary.extra_state_attributes,
                         {"mode": "normal", "duration": 6, "start_hour": 0})
        self.assertEqual(secondary.native_value, "inactive")
        self.assertEqual(secondary.extra_state_attributes, {})
        with self.assertRaises(ServiceValidationError):
            await secondary.async_set_secondary_filtration(mode="away")
        self.spa.request.assert_not_awaited()
        self.coordinator.async_request_refresh.assert_not_awaited()

    def test_cover_missing_magnet_disappearance_and_recovery(self):
        cover = {"name": "{cover-front}", "address": "cover-1"}
        self.report(sensors=[cover])
        entity = binary_sensor.SmartTubCoverSensor(
            self.coordinator, self.spa, self.coordinator.data[ATTR_SENSORS]["cover-1"]
        )
        self.assertIsNone(entity.is_on)
        self.report(sensors=[])
        self.assertFalse(entity.available)
        self.assertIsNone(entity.is_on)
        for magnet in True, False:
            self.report(sensors=[{**cover, "magnet": magnet}])
            self.assertTrue(entity.available)
            self.assertIs(entity.is_on, not magnet)

    async def test_removed_reminder_is_unavailable_and_unwritable(self):
        reminder = SpaReminder(self.spa, id="filter", name="Filter", remainingDuration=0)
        self.coordinator.data = {ATTR_REMINDERS: {"filter": reminder}}
        entity = binary_sensor.SmartTubReminder(self.coordinator, self.spa, reminder)
        self.assertTrue(entity.is_on)
        self.coordinator.data = {ATTR_REMINDERS: {}}
        self.assertFalse(entity.available)
        self.assertIsNone(entity.is_on)
        self.assertEqual(entity.extra_state_attributes, {})
        with self.assertRaises(ServiceValidationError):
            await entity.async_snooze(10)
        with self.assertRaises(ServiceValidationError):
            await entity.async_reset(30)
        self.spa.request.assert_not_awaited()
