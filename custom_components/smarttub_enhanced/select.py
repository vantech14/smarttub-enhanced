"""Speed selection for reported two-speed pump hardware."""
from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import SpaPump
from .command_manager import CommandManager
from .const import ATTR_PUMPS
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity
from .pump_model import SPEEDS, pump_kind

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one selector for each reported two-speed pump."""
    controller = entry.runtime_data

    def discover(spa, coordinator):
        return [
            SmartTubPumpSpeed(coordinator, pump, controller.commands[spa.id])
            for pump in coordinator.data[ATTR_PUMPS].values()
            if pump_kind(pump) == "select"
        ]

    controller.async_discover(async_add_entities, discover)


class SmartTubPumpSpeed(SmartTubEntity, SelectEntity):
    """A two-speed pump with an individually confirmed speed cycle."""

    _attr_options = [speed.title() for speed in SPEEDS]
    _attr_translation_key = "pump_speed"

    def __init__(self, coordinator, pump: SpaPump, commands: CommandManager) -> None:
        super().__init__(coordinator, pump.spa, "pump")
        self.commands = commands
        self.pump_id = pump.id
        self._attr_unique_id = f"{super().unique_id}-{pump.id}"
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
    @override
    def current_option(self) -> str:
        return self.commands.displayed(ATTR_PUMPS, self.pump_id).title()

    @override
    async def async_select_option(self, option: str) -> None:
        self.commands.submit(ATTR_PUMPS, self.pump_id, option.upper())
