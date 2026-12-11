"""Platform for binary sensor integration."""

import logging
from typing import Any, override

from .api import Spa, SpaError, SpaPump, SpaReminder

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.const import EntityCategory
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .command_manager import CommandManager
from .const import (
    ATTR_ERRORS,
    ATTR_PUMPS,
    ATTR_REMINDER_DAYS,
    ATTR_REMINDERS,
    ATTR_SENSORS,
    ATTR_STATUS,
    DOMAIN,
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
        reminders.async_when_ready(
            lambda spa=spa, reminders=reminders: async_add_entities([
                SmartTubReminder(reminders, spa, reminder)
                for reminder in reminders.data[ATTR_REMINDERS].values()
            ])
        )
    async_add_entities(entities)

    def discover(spa, coordinator):
        entities = []
        entities.append(SmartTubOnline(coordinator, spa))
        entities.append(SmartTubError(coordinator, spa))
        entities.extend(
            SmartTubPumpStatus(coordinator, pump, controller.commands[spa.id])
            for pump in coordinator.data[ATTR_PUMPS].values()
            if pump_kind(pump) == "binary_sensor"
        )
        for sensor in coordinator.data[ATTR_SENSORS].values():
            name = sensor.name.strip("{}")
            if name.startswith("cover-"):
                entities.append(
                    SmartTubCoverSensor(coordinator, spa, sensor)
                )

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
    def is_on(self) -> bool:
        """Return true if the binary sensor is on."""
        return self._state is True


class SmartTubReminder(SmartTubEntity, BinarySensorEntity):
    """Reminders for maintenance actions."""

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
        return super().available and self.reminder_id in self.coordinator.data[ATTR_REMINDERS]

    @property
    def reminder(self) -> SpaReminder:
        """Return the underlying SpaReminder object for this entity."""
        return self.coordinator.data[ATTR_REMINDERS][self.reminder_id]

    @property
    @override
    def is_on(self) -> bool:
        """Return whether the specified maintenance action needs to be taken."""
        return self.reminder.remaining_days == 0

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes."""
        return {
            ATTR_REMINDER_SNOOZED: self.reminder.snoozed,
            ATTR_REMINDER_DAYS: self.reminder.remaining_days,
        }

    async def async_snooze(self, days):
        """Snooze this reminder for the specified number of days."""
        await self.reminder.snooze(days)
        await self.coordinator.async_request_refresh()

    async def async_reset(self, days):
        """Dismiss this reminder, and reset it to the specified number of days."""
        await self.reminder.reset(days)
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
    def error_code(self) -> int:
        """Return the error code currently reported by the spa (0 if none)."""
        status = self.coordinator.data[ATTR_STATUS]
        return getattr(status, "error_code", None) or 0

    @property
    def error(self) -> SpaError | None:
        """Return the SpaError for the current error code, if known."""
        if not (code := self.error_code):
            return None
        errors: list[SpaError] = self.coordinator.data[ATTR_ERRORS]
        matches = [error for error in errors if error.code == code]
        return next((error for error in matches if error.active), None) or next(
            iter(matches), None
        )

    @property
    @override
    def is_on(self) -> bool:
        """Return true if an error is signaled."""
        return self.error_code != 0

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
    def is_on(self) -> bool:
        """Return False if the cover is closed, True if open."""
        # magnet is True when the cover is closed, False when open
        # device class OPENING wants True to mean open, False to mean closed
        return not self.sensor.magnet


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
    def is_on(self) -> bool:
        return self.commands.actual(ATTR_PUMPS, self.pump_id).state != SpaPump.PumpState.OFF
