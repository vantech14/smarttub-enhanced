"""Platform for sensor integration."""

from datetime import UTC, datetime
from enum import Enum
from typing import Any, override

from . import api as smarttub

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import ATTR_MODE, EntityCategory, UnitOfTime, UnitOfEnergy, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import ATTR_DURATION, ATTR_START_HOUR, SmartTubService, SmartTubServiceArgument, DOMAIN
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity, SmartTubOnboardSensorBase
from .filtration import PRIMARY, SECONDARY
from .network_diagnostics import network_values
from .thermal_tracking import valid_temperature, stamp

ATTR_CYCLE_LAST_UPDATED = "cycle_last_updated"

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensor entities for the sensors in the tub."""

    controller = entry.runtime_data

    entities = []
    registry = er.async_get(hass)
    for spa in controller.spas:
        # Remove only obsolete entries belonging to this config entry.
        for key in ("network_connection_type", "network_technology", "energy_today"):
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{spa.id}-{key}")
            if entity_id is not None:
                old = registry.async_get(entity_id)
                if old is not None and old.config_entry_id == entry.entry_id:
                    registry.async_remove(entity_id)
        # HA retains the originally suggested unit for registered sensors.
        # Migrate that default from seconds to hours, preserving user overrides.
        for key in ("module_uptime", "network_uptime", "controller_uptime"):
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{spa.id}-{key}")
            old = registry.async_get(entity_id) if entity_id else None
            if old is not None and old.config_entry_id == entry.entry_id:
                private = dict(old.options.get("sensor.private", {}))
                if private.get("suggested_unit_of_measurement") in (None, "s"):
                    private["suggested_unit_of_measurement"] = "h"
                    registry.async_update_entity_options(entity_id, "sensor.private", private)
        coordinator = controller.coordinators[spa.id]
        entities.extend([
            SmartTubLastCommunication(coordinator, spa, controller.communication[spa.id]),
            SmartTubApiLatency(coordinator, spa, controller.communication[spa.id]),
            SmartTubStatusTime(coordinator, spa, controller.freshness[spa.id], "last_spa_status_update"),
            SmartTubStatusTime(coordinator, spa, controller.freshness[spa.id], "spa_status_age"),
        ])
        entities.extend(SmartTubUptimeSensor(controller.hardware_coordinators[spa.id], spa, key)
                        for key in ("module_uptime", "network_uptime", "controller_uptime"))

        if monitor := controller.energy_monitors.get(spa.id):
            entities.extend(SmartTubEnergySensor(monitor, spa, key) for key in ENERGY_SENSORS)
    async_add_entities(entities)

    def discover(spa, coordinator):
        entities = [
            SmartTubBuiltinSensor(coordinator, spa, "State", "state"),
            SmartTubBuiltinSensor(
                coordinator, spa, "Flow Switch", "flow_switch"
            ),
            SmartTubBuiltinSensor(coordinator, spa, "Ozone", "ozone"),
            SmartTubBuiltinSensor(coordinator, spa, "UV", "uv"),
            SmartTubBuiltinSensor(
                coordinator, spa, "Blowout Cycle", "blowout_cycle"
            ),
            SmartTubBuiltinSensor(
                coordinator, spa, "Cleanup Cycle", "cleanup_cycle"
            ),
            SmartTubPrimaryFiltrationCycle(coordinator, spa),
            SmartTubSecondaryFiltrationCycle(coordinator, spa),
        ]

        entities.extend(SmartTubNetworkSensor(coordinator, spa, key)
                        for key in NETWORK_SENSORS)
        entities.extend(SmartTubTemperatureSensor(coordinator, spa, key)
                        for key in ("water_temperature", "water_setpoint", "water_temperature_updated"))
        if monitor := controller.thermal_monitors.get(spa.id):
            entities.extend(SmartTubThermalSensor(coordinator, spa, monitor, key)
                            for key in THERMAL_SENSORS)

        return entities

    controller.async_discover(async_add_entities, discover)


class SmartTubStatusTime(SmartTubEntity, SensorEntity):
    """Report the timestamp and locally calculated age of the last snapshot."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, spa, freshness, key):
        super().__init__(coordinator, spa, key)
        self.freshness = freshness
        self._attr_translation_key = key
        if key == "spa_status_age":
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
        else:
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def available(self):
        return True

    @property
    def native_value(self):
        if self.translation_key == "spa_status_age":
            return self.freshness.age(datetime.now(UTC))
        return self.freshness.status_at


NETWORK_SENSORS = (
    "cellular_signal_strength", "cellular_signal_quality", "network_operator",
    "network_country", "signal_last_updated", "wifi_network_name",
    "wifi_signal_strength",
)


class SmartTubNetworkSensor(SmartTubEntity, SensorEntity):
    """Read only the network metadata already returned by fullStatus."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator, spa, key):
        super().__init__(coordinator, spa, key)
        self._key = key
        self._attr_translation_key = key
        if key in ("cellular_signal_strength", "cellular_signal_quality", "wifi_signal_strength"):
            self._attr_native_unit_of_measurement = "%"
        elif key == "signal_last_updated":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        status = self.spa_status
        return network_values(status.properties).get(self._key) if status else None

    @property
    def extra_state_attributes(self):
        if self._key != "wifi_network_name" or (status := self.spa_status) is None:
            return {}
        connected_at = network_values(status.properties)["wifi_last_connection"]
        return {"last_connection_timestamp": connected_at.isoformat()} if connected_at else {}


class SmartTubUptimeSensor(SmartTubEntity, SensorEntity):
    """Reported uptime in hours, with human-readable days/hours/minutes."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, spa, key):
        super().__init__(coordinator, spa, key)
        self._key = key
        self._attr_translation_key = key

    @property
    def native_value(self):
        seconds = (self.coordinator.data_or_none or {}).get(self._key)
        return seconds / 3600 if seconds is not None else None

    @property
    def extra_state_attributes(self):
        seconds = (self.coordinator.data_or_none or {}).get(self._key)
        if seconds is None:
            return {}
        minutes = int(seconds // 60)
        days, rem = divmod(minutes, 1440)
        hours, mins = divmod(rem, 60)
        return {"uptime_formatted": f"{days}d {hours}h {mins}m",
                "uptime_minutes": seconds / 60, "uptime_seconds": seconds}


ENERGY_SENSORS = (
    "energy_yesterday", "energy_last_7_days", "energy_last_14_days",
    "energy_this_month", "energy_last_month", "energy_this_year",
    "energy_cumulative", "energy_last_updated",
)
THERMAL_SENSORS = ("water_heating_rate", "water_cooling_rate", "time_to_setpoint", "estimated_ready_time")


class SmartTubEnergySensor(SmartTubEntity, SensorEntity):
    _attr_suggested_display_precision = 2

    def __init__(self, monitor, spa, key):
        super().__init__(monitor.coordinator, spa, key)
        self.monitor = monitor
        self._key = key
        self._attr_translation_key = key
        if key == "energy_last_updated":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        else:
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_suggested_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        if key == "energy_cumulative":
            # TOTAL handles downward corrections without a false meter reset.
            self._attr_state_class = SensorStateClass.TOTAL

    @property
    def native_value(self):
        if self.coordinator.data_or_none is None:
            return None
        return self.monitor.values(datetime.now(UTC).date()).get(self._key)

    @property
    def extra_state_attributes(self):
        return self.monitor.attributes(self._key)


class SmartTubTemperatureSensor(SmartTubEntity, SensorEntity):
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator, spa, key):
        super().__init__(coordinator, spa, key)
        self._key = key
        self._attr_translation_key = key
        if key == "water_temperature_updated":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_entity_registry_enabled_default = False
        else:
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        status = self.spa_status
        if status is None:
            return None
        if self._key == "water_setpoint":
            return valid_temperature(status.properties.get("setTemperature"))
        water = status.properties.get("water")
        if not isinstance(water, dict):
            return None
        if self._key == "water_temperature_updated":
            return stamp(water.get("temperatureLastUpdated"))
        return valid_temperature(water.get("temperature"))


class SmartTubThermalSensor(SmartTubEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, spa, monitor, key):
        super().__init__(coordinator, spa, key)
        self.monitor = monitor
        self._key = key
        self._attr_translation_key = key
        if key == "estimated_ready_time":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key == "time_to_setpoint":
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
            self._attr_suggested_unit_of_measurement = UnitOfTime.MINUTES
            self._attr_suggested_display_precision = 0
        else:
            self._attr_native_unit_of_measurement = "°C/h"
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return self.monitor.history.values(datetime.now(UTC)).get(self._key)

    @property
    def extra_state_attributes(self):
        return {"estimated": True, "history_days": 14,
                "heating_intervals": sum(x["mode"] == "ON" for x in self.monitor.history.rates),
                "cooling_intervals": sum(x["mode"] == "OFF" for x in self.monitor.history.rates),
                "persistent_history": self.monitor.storage_ok,
                **self.monitor.history.diagnostics()}


class SmartTubLastCommunication(SmartTubEntity, SensorEntity):
    """Timestamp of the last successful operational status response."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_communication"

    def __init__(self, coordinator, spa, communication):
        super().__init__(coordinator, spa, "last_communication")
        self.communication = communication

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self):
        return self.communication.last_success


class SmartTubApiLatency(SmartTubEntity, SensorEntity):
    """Duration of the most recent successful operational status request."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MILLISECONDS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "api_latency"

    def __init__(self, coordinator, spa, communication):
        super().__init__(coordinator, spa, "api_latency")
        self.communication = communication

    @property
    def available(self) -> bool:
        return self.communication.connected is True

    @property
    def native_value(self):
        return self.communication.last_duration_ms


class SmartTubBuiltinSensor(SmartTubOnboardSensorBase, SensorEntity):
    """Generic class for SmartTub status sensors."""

    def __init__(
        self,
        coordinator: DataUpdateCoordinator[dict[str, Any]],
        spa: smarttub.Spa,
        sensor_name: str,
        state_key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, spa, sensor_name, state_key)
        self._attr_translation_key = state_key

    @property
    @override
    def native_value(self) -> str | None:
        """Return the current state of the sensor."""
        state = self._state
        if isinstance(state, Enum):
            return state.name.lower()
        return state.lower() if isinstance(state, str) else None


def _cycle_attributes(
    cycle: smarttub.SpaPrimaryFiltrationCycle | smarttub.SpaSecondaryFiltrationCycle,
) -> dict[str, Any]:
    """Preserve any known settings even when status or timestamps are absent."""
    attributes = {}
    if cycle.last_updated is not None:
        attributes[ATTR_CYCLE_LAST_UPDATED] = cycle.last_updated.isoformat()
    if cycle.mode is not None:
        attributes[ATTR_MODE] = cycle.mode.name.lower()
    return attributes


class SmartTubPrimaryFiltrationCycle(SmartTubBuiltinSensor):
    """The primary filtration cycle."""

    @property
    @override
    def capability_attributes(self) -> dict[str, Any]:
        return {"smarttub_enhanced_actions": [SmartTubService.SET_PRIMARY_FILTRATION]}

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], spa: smarttub.Spa
    ) -> None:
        """Initialize the entity."""
        super().__init__(
            coordinator, spa, "Primary Filtration Cycle", "primary_filtration"
        )
        self._attr_translation_key = "primary_filtration_cycle"

    @property
    def cycle(self) -> smarttub.SpaPrimaryFiltrationCycle | None:
        """Return the underlying smarttub.SpaPrimaryFiltrationCycle object."""
        return self._state

    @property
    @override
    def native_value(self) -> str | None:
        """Return the current state of the sensor."""
        cycle = self.cycle
        return cycle.status.name.lower() if cycle and cycle.status else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes."""
        if (cycle := self.cycle) is None:
            return {}
        attributes = _cycle_attributes(cycle)
        if cycle.duration is not None:
            attributes[ATTR_DURATION] = cycle.duration
        if cycle.start_hour is not None:
            attributes[ATTR_START_HOUR] = cycle.start_hour
        return attributes

    def validate_filtration_config(self) -> smarttub.SpaPrimaryFiltrationCycle:
        """A partial edit still sends the entire primary configuration."""
        cycle = self.cycle
        if cycle is None or None in (
            cycle.cycle, cycle.duration, cycle.mode, cycle.start_hour
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="incomplete_filtration"
            )
        return cycle

    async def async_set_primary_filtration(self, **kwargs):
        """Update primary filtration settings."""
        self.validate_filtration_config()
        await self.coordinator.filtration_writer.apply(
            self.coordinator, PRIMARY,
            **{key: kwargs[key] for key in ("duration", "start_hour") if key in kwargs},
        )


class SmartTubSecondaryFiltrationCycle(SmartTubBuiltinSensor):
    """The secondary filtration cycle."""

    @property
    @override
    def capability_attributes(self) -> dict[str, Any]:
        return {"smarttub_enhanced_actions": [SmartTubService.SET_SECONDARY_FILTRATION]}

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], spa: smarttub.Spa
    ) -> None:
        """Initialize the entity."""
        super().__init__(
            coordinator, spa, "Secondary Filtration Cycle", "secondary_filtration"
        )
        self._attr_translation_key = "secondary_filtration_cycle"

    @property
    def cycle(self) -> smarttub.SpaSecondaryFiltrationCycle | None:
        """Return the underlying smarttub.SpaSecondaryFiltrationCycle object."""
        return self._state

    @property
    @override
    def native_value(self) -> str | None:
        """Return the current state of the sensor."""
        cycle = self.cycle
        return cycle.status.name.lower() if cycle and cycle.status else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes."""
        return _cycle_attributes(cycle) if (cycle := self.cycle) is not None else {}

    def validate_filtration_config(self) -> smarttub.SpaSecondaryFiltrationCycle:
        """Require a recognized secondary configuration before setting a mode."""
        cycle = self.cycle
        if cycle is None or cycle.mode is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="incomplete_filtration"
            )
        return cycle

    async def async_set_secondary_filtration(self, **kwargs):
        """Update secondary filtration settings."""
        mode = smarttub.SpaSecondaryFiltrationCycle.SecondaryFiltrationMode[
            kwargs[SmartTubServiceArgument.MODE].upper()
        ]
        self.validate_filtration_config()
        await self.coordinator.filtration_writer.apply(
            self.coordinator, SECONDARY, mode=mode
        )
