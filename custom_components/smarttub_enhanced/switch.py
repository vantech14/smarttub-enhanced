"""Platform for switch integration."""

from typing import Any, override

from .api import SpaPump

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .command_manager import CommandManager
from .const import ATTR_PUMPS
from .pump_model import pump_kind
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up switch entities for the pumps on the tub."""

    controller = entry.runtime_data

    def discover(spa, coordinator):
        return [
            SmartTubPump(coordinator, pump, controller.commands[spa.id])
            for pump in coordinator.data[ATTR_PUMPS].values()
            if pump_kind(pump) == "switch"
        ]

    controller.async_discover(async_add_entities, discover)


class SmartTubPump(SmartTubEntity, SwitchEntity):
    """A pump on a spa."""

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], pump: SpaPump,
        commands: CommandManager
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, pump.spa, "pump")
        self.commands = commands
        self.pump_id = pump.id
        self.pump_type = pump.type
        self._attr_unique_id = f"{super().unique_id}-{pump.id}"
        if pump.type == SpaPump.PumpType.CIRCULATION:
            self._attr_translation_key = "circulation_pump"
        elif pump.type == SpaPump.PumpType.JET:
            self._attr_translation_key = "jet"
            self._attr_translation_placeholders = {"pump_id": str(pump.id)}
        else:
            self._attr_translation_key = "pump"
            self._attr_translation_placeholders = {"pump_id": str(pump.id)}

    @property
    @override
    def icon(self) -> str:
        return self.commands.icon(ATTR_PUMPS, self.pump_id, "mdi:pump")

    @property
    @override
    def extra_state_attributes(self) -> dict:
        return self.commands.entity_attributes(ATTR_PUMPS, self.pump_id)

    @property
    def pump(self) -> SpaPump:
        """Return the underlying SpaPump object for this entity."""
        return self.commands.actual(ATTR_PUMPS, self.pump_id)

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the pump is on."""
        return self.commands.displayed(ATTR_PUMPS, self.pump_id)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the pump on."""

        self.commands.submit(ATTR_PUMPS, self.pump_id, True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the pump off."""
        self.commands.submit(ATTR_PUMPS, self.pump_id, False)

    @override
    async def async_toggle(self, **kwargs: Any) -> None:
        """Toggle the pump using the current displayed target."""
        self.commands.submit(ATTR_PUMPS, self.pump_id, not self.is_on)
