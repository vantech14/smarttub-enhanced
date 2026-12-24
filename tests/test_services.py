"""Exercise real Home Assistant action registration, targeting and dispatch."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import ClientConnectionError
import probatio
import yaml

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceNotSupported, ServiceValidationError
from homeassistant.helpers import target
from homeassistant.helpers.entity_platform import DATA_DOMAIN_PLATFORM_ENTITIES
from homeassistant.helpers.selector import TargetSelector

from custom_components import smarttub_enhanced as integration
from custom_components.smarttub_enhanced.api import APIError, LoginFailed, Spa, SpaReminder, SpaStateFull
from custom_components.smarttub_enhanced.binary_sensor import SmartTubError, SmartTubReminder
from custom_components.smarttub_enhanced.const import DOMAIN, SmartTubService
from custom_components.smarttub_enhanced.filtration import FiltrationWriter
from custom_components.smarttub_enhanced.sensor import (
    SmartTubBuiltinSensor,
    SmartTubPrimaryFiltrationCycle,
    SmartTubSecondaryFiltrationCycle,
)


class ServiceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HomeAssistant(self.enterContext(TemporaryDirectory()))
        await integration.async_setup(self.hass, {})
        self.platforms = self.hass.data[DATA_DOMAIN_PLATFORM_ENTITIES] = {}
        self.spa = Spa(None, None, id="test", brand="Test", model="Spa")
        self.spa.request = AsyncMock()
        reminder = SpaReminder(
            self.spa, id="filter", name="Filter", remainingDuration=3,
            snoozed=False, state="OK",
        )
        status = SpaStateFull(self.spa, {
            "primaryFiltration": {"cycle": 1, "duration": 5, "mode": "NORMAL", "startHour": 3},
            "secondaryFiltration": {"mode": "AWAY"},
        })
        self.coordinator = Mock(
            filtration_writer=FiltrationWriter(),
            last_update_success=True,
            data={"status": status, "reminders": {"filter": reminder}},
            async_request_refresh=AsyncMock(),
        )
        self.add("sensor.primary", SmartTubPrimaryFiltrationCycle(self.coordinator, self.spa))
        self.add("sensor.secondary", SmartTubSecondaryFiltrationCycle(self.coordinator, self.spa))
        self.add("sensor.state", SmartTubBuiltinSensor(self.coordinator, self.spa, "State", "state"))
        self.add("binary_sensor.reminder", SmartTubReminder(self.coordinator, self.spa, reminder))
        self.add("binary_sensor.error", SmartTubError(self.coordinator, self.spa))

    def add(self, entity_id, entity):
        entity.entity_id = entity_id
        entity.hass = self.hass
        self.platforms.setdefault((entity_id.partition(".")[0], DOMAIN), {})[entity_id] = entity

    async def call(self, action, entity_id, **fields):
        await self.hass.services.async_call(
            DOMAIN, action, {"entity_id": entity_id, **fields}, blocking=True
        )

    async def test_only_valid_entities_advertise_each_action(self):
        path = Path(integration.__file__).with_name("services.yaml")
        descriptions = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual(set(self.hass.services.async_services()[DOMAIN]), set(SmartTubService))
        self.assertEqual(set(descriptions), set(SmartTubService))
        for action, description in descriptions.items():
            selector, = TargetSelector.CONFIG_SCHEMA(description["target"])["entity"]
            self.assertEqual(selector["integration"], DOMAIN)
            platform, = selector["domain"]
            self.assertEqual(selector["capabilities"], {"smarttub_enhanced_actions": [[action]]})
            matches = {
                key for key, entity in self.platforms[platform, DOMAIN].items()
                if action in (entity.capability_attributes or {}).get("smarttub_enhanced_actions", [])
            }
            self.assertEqual(matches, {
                "set_primary_filtration": {"sensor.primary"},
                "set_secondary_filtration": {"sensor.secondary"},
                "snooze_reminder": {"binary_sensor.reminder"},
                "reset_reminder": {"binary_sensor.reminder"},
            }[action])

    async def test_valid_actions_send_expected_requests(self):
        for action, entity_id, fields, path, body in (
            ("set_primary_filtration", "sensor.primary", {"start_hour": 0}, "config",
             {"primaryFiltrationConfig": {"cycle": 1, "duration": 5, "mode": "NORMAL", "startHour": 0}}),
            ("set_secondary_filtration", "sensor.secondary", {"mode": "frequent"}, "config",
             {"secondaryFiltrationConfig": "FREQUENT"}),
            ("snooze_reminder", "binary_sensor.reminder", {"days": 10}, "reminders/filter",
             {"remainingDuration": 10}),
            ("reset_reminder", "binary_sensor.reminder", {"days": 30}, "reminders/filter",
             {"remainingDuration": 30, "reset": True}),
        ):
            with self.subTest(action=action):
                self.spa.request.reset_mock()
                await self.call(action, entity_id, **fields)
                self.spa.request.assert_awaited_once_with("PATCH", path, body)

    async def test_incompatible_or_mixed_explicit_targets_never_write(self):
        for action, valid, wrong, fields in (
            ("set_primary_filtration", "sensor.primary", "sensor.secondary", {"duration": 8}),
            ("set_secondary_filtration", "sensor.secondary", "sensor.state", {"mode": "away"}),
            ("snooze_reminder", "binary_sensor.reminder", "binary_sensor.error", {"days": 15}),
            ("reset_reminder", "binary_sensor.reminder", "sensor.primary", {"days": 45}),
            ("reset_reminder", "binary_sensor.reminder", "binary_sensor.missing", {"days": 45}),
        ):
            for selection in (wrong, [valid, wrong]):
                with self.subTest(action=action, selection=selection):
                    with self.assertRaises(ServiceNotSupported):
                        await self.call(action, selection, **fields)
                    self.spa.request.assert_not_awaited()

    async def test_unavailable_and_incomplete_second_spa_reject_entire_batch(self):
        other = Spa(None, None, id="other", brand="Test", model="Spa")
        other.request = AsyncMock()
        coordinator = Mock(data={"status": SpaStateFull(other, {})})
        self.add("sensor.other", SmartTubPrimaryFiltrationCycle(coordinator, other))
        for coordinator.last_update_success in (True, False):
            with self.assertRaises(ServiceValidationError):
                await self.call("set_primary_filtration", ["sensor.primary", "sensor.other"], duration=4)
            self.spa.request.assert_not_awaited()
            other.request.assert_not_awaited()

    async def test_implicit_targets_filter_other_entities(self):
        await self.call("reset_reminder", "all", days=30)
        self.spa.request.assert_awaited_once_with(
            "PATCH", "reminders/filter", {"remainingDuration": 30, "reset": True}
        )
        self.spa.request.reset_mock()
        selection = target.SelectedEntities(
            indirectly_referenced={"sensor.primary", "sensor.secondary", "sensor.state"}
        )
        with patch.object(target, "async_extract_referenced_entity_ids", return_value=selection):
            await self.hass.services.async_call(
                DOMAIN, "set_secondary_filtration", {"device_id": "device", "mode": "away"},
                blocking=True,
            )
        self.spa.request.assert_awaited_once_with(
            "PATCH", "config", {"secondaryFiltrationConfig": "AWAY"}
        )

    async def test_timed_out_action_is_not_repeated(self):
        self.spa.request.side_effect = TimeoutError
        for action, entity, fields in (
            ("reset_reminder", "binary_sensor.reminder", {"days": 30}),
            ("set_primary_filtration", "sensor.primary", {"duration": 5}),
        ):
            self.spa.request.reset_mock()
            with self.assertRaises(HomeAssistantError) as raised:
                await self.call(action, entity, **fields)
            self.assertEqual(raised.exception.translation_key, "action_timeout")
            self.spa.request.assert_awaited_once()

    async def test_cloud_errors_are_translated_without_request_details_or_retries(self):
        private = "https://example.invalid/spas/private-id?token=private-token"
        for action, entity, fields in (
            ("reset_reminder", "binary_sensor.reminder", {"days": 30}),
            ("snooze_reminder", "binary_sensor.reminder", {"days": 10}),
            ("set_primary_filtration", "sensor.primary", {"duration": 5}),
            ("set_secondary_filtration", "sensor.secondary", {"mode": "away"}),
        ):
            for error, key in (
                (LoginFailed(private, status=401), "action_auth_failed"),
                (APIError(private, status=429), "action_rate_limited"),
                (APIError(private, status=500), "action_failed"),
                (ClientConnectionError(private), "action_connection_error"),
                (TimeoutError(private), "action_timeout"),
            ):
                with self.subTest(action=action, key=key):
                    self.spa.request.reset_mock()
                    self.coordinator.filtration_writer = FiltrationWriter()
                    self.spa.request.side_effect = error
                    with self.assertRaises(HomeAssistantError) as raised:
                        await self.call(action, entity, **fields)
                    exc = raised.exception
                    self.assertEqual(exc.translation_domain, DOMAIN)
                    self.assertEqual(exc.translation_key, key)
                    self.assertTrue(exc.__suppress_context__)
                    self.assertNotIn("private", str(exc))
                    self.spa.request.assert_awaited_once()
        self.coordinator.async_request_refresh.assert_not_awaited()

    async def test_whole_reminder_templates_still_send_integers(self):
        for value in ("30", 30.0, 365):
            await self.call("reset_reminder", "binary_sensor.reminder", days=value)
            days = self.spa.request.await_args.args[2]["remainingDuration"]
            self.assertIs(type(days), int)
            self.assertEqual(days, int(value))

    async def test_invalid_fields_rejected_before_dispatch(self):
        for action, entity_id, fields in (
            ("set_primary_filtration", "sensor.primary", {}),
            ("set_primary_filtration", "sensor.primary", {"start_hour": 24}),
            ("set_primary_filtration", "sensor.primary", {"start_hour": False}),
            ("set_primary_filtration", "sensor.primary", {"duration": True}),
            ("set_primary_filtration", "sensor.primary", {"duration": 1.5}),
            ("set_secondary_filtration", "sensor.secondary", {"mode": "unsupported"}),
            ("snooze_reminder", "binary_sensor.reminder", {"days": 9}),
            ("snooze_reminder", "binary_sensor.reminder", {"days": 10.7}),
            ("reset_reminder", "binary_sensor.reminder", {"days": 30.9}),
            ("reset_reminder", "binary_sensor.reminder", {"days": "30.9"}),
            ("reset_reminder", "binary_sensor.reminder", {"days": float("inf")}),
            ("reset_reminder", "binary_sensor.reminder", {"days": True}),
            ("reset_reminder", "binary_sensor.reminder", {"days": 366}),
        ):
            with self.assertRaises(probatio.Invalid):
                await self.call(action, entity_id, **fields)
        self.spa.request.assert_not_awaited()
