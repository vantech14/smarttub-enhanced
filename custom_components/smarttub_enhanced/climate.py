"""Platform for climate integration."""

from typing import Any, override

from .api import Spa

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .command_manager import CONFIG_HEAT_MODE, CONFIG_HEAT_MODES, CONFIG_TEMPERATURE, CommandManager
from .const import DEFAULT_MAX_TEMP, DEFAULT_MIN_TEMP, DOMAIN
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity

HEAT_MODES = {preset: mode for mode, preset in CONFIG_HEAT_MODES.items()}

HVAC_ACTIONS = {
    "OFF": HVACAction.IDLE,
    "ON": HVACAction.HEATING,
}

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up climate entity for the thermostat in the tub."""

    controller = entry.runtime_data

    def discover(spa, coordinator):
        return [
            SmartTubThermostat(coordinator, spa, controller.commands[spa.id])
        ]

    controller.async_discover(async_add_entities, discover)


class SmartTubThermostat(SmartTubEntity, ClimateEntity):
    """The target water temperature for the spa."""

    # SmartTub devices don't seem to have the option of disabling the heater,
    # so this is always HVACMode.HEAT.
    _attr_hvac_mode = HVACMode.HEAT
    _attr_hvac_modes = [HVACMode.HEAT]
    # Only target temperature is supported.
    _attr_supported_features = (
        ClimateEntityFeature.PRESET_MODE | ClimateEntityFeature.TARGET_TEMPERATURE
    )
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = DEFAULT_MIN_TEMP
    _attr_max_temp = DEFAULT_MAX_TEMP
    _attr_preset_modes = list(HEAT_MODES)
    _attr_translation_key = "thermostat"

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], spa: Spa,
        commands: CommandManager,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, spa, "Thermostat")
        self.commands = commands

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        temperature = self.commands.entity_attributes("config", CONFIG_TEMPERATURE)
        mode = self.commands.entity_attributes("config", CONFIG_HEAT_MODE)
        return {
            "command_pending": temperature["command_pending"] or mode["command_pending"],
            "temperature_command_status": temperature["command_status"],
            "heat_mode_command_status": mode["command_status"],
            "requested_temperature": temperature["requested_state"],
            "confirmed_temperature": temperature["confirmed_state"],
            "confirmed_heat_mode": mode["confirmed_state"],
            "temperature_command": temperature,
            "heat_mode_command": mode,
        }

    @property
    def icon(self) -> str:
        keys = (CONFIG_TEMPERATURE, CONFIG_HEAT_MODE)
        for status in ("awaiting_confirmation", "queued", "debouncing", "failed"):
            for key in keys:
                if self.commands.status("config", key) == status:
                    return self.commands.icon("config", key, "mdi:thermostat")
        return "mdi:thermostat"

    @property
    @override
    def hvac_action(self) -> HVACAction | None:
        """Return the current running hvac operation."""
        return HVAC_ACTIONS.get(getattr(self.spa_status, "heater", None))

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode.

        As with hvac_mode, we don't really have an option here.
        """
        if hvac_mode == HVACMode.HEAT:
            return
        raise NotImplementedError(hvac_mode)

    @property
    @override
    def preset_mode(self) -> str | None:
        """Return the requested or confirmed preset mode."""
        mode = self.commands.displayed("config", CONFIG_HEAT_MODE)
        return CONFIG_HEAT_MODES.get(mode)

    @property
    @override
    def native_current_temperature(self) -> float | None:
        """Return the current water temperature."""
        water = getattr(self.spa_status, "water", None)
        return water.temperature if water is not None else None

    @property
    @override
    def native_target_temperature(self) -> float | None:
        """Return the target water temperature."""
        return self.commands.displayed("config", CONFIG_TEMPERATURE)

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        temperature = kwargs[ATTR_TEMPERATURE]
        self.commands.submit("config", CONFIG_TEMPERATURE, temperature)

    @override
    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Activate the specified preset mode."""
        heat_mode = HEAT_MODES.get(preset_mode)
        if heat_mode is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unsupported_heating_preset"
            )
        self.commands.submit("config", CONFIG_HEAT_MODE, heat_mode)
