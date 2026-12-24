"""Platform for binary sensor integration."""

from datetime import timedelta
import logging
from typing import Any, override

from .api import Spa, SpaError, SpaPump, SpaReminder

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.const import EntityCategory
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .command_manager import CommandManager
from .const import (
    ATTR_ERRORS,
    ATTR_PUMPS,
    ATTR_REMINDER_DAYS,
    ATTR_REMINDERS,
    ATTR_SENSORS,
    DOMAIN,
    SmartTubService,
)
from .controller import SmartTubConfigEntry
from .pump_model import pump_kind
from .entity import (
    SmartTubEntity,
    SmartTubExternalSensorBase,
    SmartTubOnboardSensorBase,
)

# whether the reminder has been snoozed (bool)
ATTR_REMINDER_SNOOZED = "snoozed"

ATTR_ERROR_CODE = "error_code"
ATTR_ERROR_TITLE = "error_title"
ATTR_ERROR_DESCRIPTION = "error_description"
ATTR_ERROR_TYPE = "error_type"
ATTR_CREATED_AT = "created_at"
ATTR_UPDATED_AT = "updated_at"

PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensor entities for the binary sensors in the tub."""

    controller = entry.runtime_data

    entities: list[BinarySensorEntity] = []
    registry = er.async_get(hass)
    for spa in controller.spas:
        # Remove only this entry's obsolete command-pending diagnostic.
        legacy_id = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{spa.id}-command_pending"
        )
        if legacy_id is not None:
            legacy = registry.async_get(legacy_id)
            if legacy is not None and legacy.config_entry_id == entry.entry_id:
                registry.async_remove(legacy_id)
        coordinator = controller.coordinators[spa.id]
        entities.append(SmartTubApiConnected(coordinator, spa, controller.communication[spa.id]))
        entities.append(SmartTubStaleResponse(coordinator, spa, controller.freshness[spa.id]))
        reminders = controller.reminder_coordinators[spa.id]
        reminders.async_discover_items(
            ATTR_REMINDERS, async_add_entities,
            lambda reminder, spa=spa, reminders=reminders: SmartTubReminder(reminders, spa, reminder),
        )
        coordinator.async_discover_items(
            ATTR_PUMPS, async_add_entities,
            lambda pump, coordinator=coordinator, manager=controller.commands[spa.id]:
                SmartTubPumpStatus(coordinator, pump, manager)
                if pump_kind(pump) == "binary_sensor" else None,
        )
        coordinator.async_discover_items(
            ATTR_SENSORS, async_add_entities,
            lambda sensor, spa=spa, coordinator=coordinator:
                SmartTubCoverSensor(coordinator, spa, sensor)
                if sensor.name.strip("{}").startswith("cover-") else None,
        )
    async_add_entities(entities)

    def discover(spa, coordinator):
        entities = []
        entities.append(SmartTubOnline(coordinator, spa))
        entities.append(SmartTubError(coordinator, spa))

        return entities

    controller.async_discover(async_add_entities, discover)


class SmartTubStaleResponse(SmartTubEntity, BinarySensorEntity):
    """Suspicion of outdated cloud data, independent of device availability."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "stale_response"
    _unrecorded_attributes = frozenset({
        "last_successful_cloud_response", "spa_status_age_seconds", "unchanged_status_responses",
        "last_spa_status_update", "water_temperature_updated",
    })

    def __init__(self, coordinator, spa, freshness):
        super().__init__(coordinator, spa, "stale_response")
        self.freshness = freshness

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.freshness.stale

    @property
    def extra_state_attributes(self):
        return self.freshness.attributes()



class SmartTubApiConnected(SmartTubEntity, BinarySensorEntity):
    """Latest operational API result; not the spa's own cloud-online flag."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "api_connected"

    def __init__(self, coordinator, spa, communication):
        super().__init__(coordinator, spa, "api_connected")
        self.communication = communication

    @property
    def available(self) -> bool:
        # The diagnostic must still be readable when the coordinator fails.
        return True

    @property
    def is_on(self) -> bool | None:
        return self.communication.connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.communication.snapshot()


class SmartTubOnline(SmartTubOnboardSensorBase, BinarySensorEntity):
    """A binary sensor indicating whether the spa is online.

    Indicates if it is connected to the cloud.
    """

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    # This seems to be very noisy and not generally useful, so disable by default.
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "online"

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], spa: Spa
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, spa, "Online", "online")

    @property
    @override
    def is_on(self) -> bool | None:
        """Only report offline when the spa explicitly says so."""
        value = self._state
        return value if isinstance(value, bool) else None


class SmartTubReminder(SmartTubEntity, BinarySensorEntity):
    """Reminders for maintenance actions."""

    _attr_capability_attributes = {
        "smarttub_enhanced_actions": [
            SmartTubService.SNOOZE_REMINDER, SmartTubService.RESET_REMINDER
        ]
    }
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "reminder"

    def __init__(
        self,
        coordinator: DataUpdateCoordinator[dict[str, Any]],
        spa: Spa,
        reminder: SpaReminder,
    ) -> None:
        """Initialize the entity."""
        super().__init__(
            coordinator,
            spa,
            f"{reminder.name.title()} Reminder",
        )
        self.reminder_id = reminder.id
        self._attr_unique_id = f"{spa.id}-reminder-{reminder.id}"
        self._attr_translation_placeholders = {
            "reminder_name": reminder.name.title(),
        }

    @property
    def available(self) -> bool:
        return super().available and self.reminder is not None

    @property
    def reminder(self) -> SpaReminder | None:
        """Return the underlying SpaReminder object for this entity."""
        return (self.coordinator.data.get(ATTR_REMINDERS) or {}).get(self.reminder_id)

    _cancel_tick = None

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_countdown)
        self._schedule_countdown()

    def _cancel_countdown(self):
        if self._cancel_tick:
            self._cancel_tick()
            self._cancel_tick = None

    def _schedule_countdown(self):
        self._cancel_countdown()
        now = dt_util.utcnow()
        if not isinstance(item := self.reminder, SpaReminder):
            return
        deadline = item.deadline(now)
        if deadline and deadline > now:
            tick = deadline - timedelta(days=item.days_at(now) - 1)
            self._cancel_tick = async_track_point_in_utc_time(self.hass, self._tick, tick)

    async def _tick(self, now):
        self._cancel_tick = None
        self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self):
        self._schedule_countdown()
        super()._handle_coordinator_update()

    def _require_reminder(self) -> SpaReminder:
        if (reminder := self.reminder) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="reminder_unavailable"
            )
        return reminder

    @property
    @override
    def is_on(self) -> bool | None:
        """Return whether the specified maintenance action needs to be taken."""
        item = self.reminder
        if isinstance(item, SpaReminder):
            return item.state == "ACTIVE" or item.days_at(dt_util.utcnow()) == 0
        days = getattr(item, "remaining_days", None)
        return days == 0 if type(days) is int else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes."""
        if (reminder := self.reminder) is None:
            return {}
        return {
            ATTR_REMINDER_SNOOZED: reminder.snoozed,
            ATTR_REMINDER_DAYS: (
                reminder.days_at(dt_util.utcnow())
                if isinstance(reminder, SpaReminder) else reminder.remaining_days
            ),
        }

    async def async_snooze(self, days):
        """Snooze this reminder for the specified number of days."""
        await self._require_reminder().snooze(days)
        await self.coordinator.async_request_refresh()

    async def async_reset(self, days):
        """Dismiss this reminder, and reset it to the specified number of days."""
        await self._require_reminder().reset(days)
        await self.coordinator.async_request_refresh()


class SmartTubError(SmartTubEntity, BinarySensorEntity):
    """Indicates whether the spa is currently reporting an error.

    The spa's status reports the current error code (0 means "All Clear"). The
    errors endpoint also returns past errors, whose `active` flag can remain set
    after the condition has cleared, so it is only used to look up details for
    the error the status currently reports.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "error"

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], spa: Spa
    ) -> None:
        """Initialize the entity."""
        super().__init__(
            coordinator,
            spa,
            "Error",
        )

    @property
    def error_code(self) -> int | None:
        """Only an explicit zero means all clear."""
        code = getattr(self.spa_status, "error_code", None)
        return code if type(code) is int and code >= 0 else None

    @property
    def error(self) -> SpaError | None:
        """Return the SpaError for the current error code, if known."""
        if not (code := self.error_code):
            return None
        errors: list[SpaError] = self.coordinator.data.get(ATTR_ERRORS) or []
        matches = [error for error in errors if error.code == code]
        return next((error for error in matches if error.active), None) or next(
            iter(matches), None
        )

    @property
    @override
    def is_on(self) -> bool | None:
        """Return true if an error is signaled."""
        code = self.error_code
        return code != 0 if code is not None else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes."""
        if (error := self.error) is None:
            if not self.error_code:
                return {}
            return {ATTR_ERROR_CODE: self.error_code}

        return {
            ATTR_ERROR_CODE: error.code,
            ATTR_ERROR_TITLE: error.title,
            ATTR_ERROR_DESCRIPTION: error.description,
            ATTR_ERROR_TYPE: error.error_type,
            ATTR_CREATED_AT: error.created_at.isoformat(),
            ATTR_UPDATED_AT: error.updated_at.isoformat(),
        }


class SmartTubCoverSensor(SmartTubExternalSensorBase, BinarySensorEntity):
    """Wireless magnetic cover sensor."""

    _attr_device_class = BinarySensorDeviceClass.OPENING
    _attr_translation_key = "cover_sensor"

    @property
    @override
    def is_on(self) -> bool | None:
        """A detected magnet means closed. Missing telemetry means unknown."""
        magnet = getattr(self.sensor, "magnet", None)
        return not magnet if isinstance(magnet, bool) else None


class SmartTubPumpStatus(SmartTubEntity, BinarySensorEntity):
    """Read-only actual running state for circulation or unverified hardware."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, pump: SpaPump, commands: CommandManager) -> None:
        super().__init__(coordinator, pump.spa, "pump")
        self.commands = commands
        self.pump_id = pump.id
        self._attr_unique_id = f"{super().unique_id}-{pump.id}"
        if pump.type == SpaPump.PumpType.CIRCULATION:
            self._attr_translation_key = "circulation_pump"
        else:
            self._attr_translation_key = "pump_running"
            self._attr_translation_placeholders = {"pump_id": str(pump.id)}

    @property
    @override
    def available(self) -> bool:
        pump = self.commands.confirmed[ATTR_PUMPS].get(self.pump_id)
        return super().available and pump_kind(pump) == "binary_sensor"

    @property
    @override
    def is_on(self) -> bool | None:
        if not self.available:
            return None
        return self.commands.actual(ATTR_PUMPS, self.pump_id).state != SpaPump.PumpState.OFF
