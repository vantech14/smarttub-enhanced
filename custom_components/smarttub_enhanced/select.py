"""Two-speed pump and filtration controls."""
from typing import override

from aiohttp import ClientError
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import APIError, SpaPump, SpaSecondaryFiltrationCycle
from .command_manager import CommandManager
from .const import ATTR_PUMPS, ATTR_STATUS, DOMAIN
from .filtration import PRIMARY, SECONDARY, settings
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity
from .pump_model import SPEEDS, pump_kind

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Discover supported controls as status arrives."""
    controller = entry.runtime_data

    for spa in controller.spas:
        coordinator = controller.coordinators[spa.id]
        discover_filtration(coordinator, spa, async_add_entities)
        coordinator.async_discover_items(
            ATTR_PUMPS, async_add_entities,
            lambda pump, coordinator=coordinator, manager=controller.commands[spa.id]:
                SmartTubPumpSpeed(coordinator, pump, manager) if pump_kind(pump) == "select" else None,
        )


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
    def available(self) -> bool:
        pump = self.commands.confirmed[ATTR_PUMPS].get(self.pump_id)
        return super().available and pump_kind(pump) == "select"

    @property
    @override
    def current_option(self) -> str | None:
        if not self.available:
            return None
        state = self.commands.displayed(ATTR_PUMPS, self.pump_id)
        return state.title() if state in SPEEDS else None

    @override
    async def async_select_option(self, option: str) -> None:
        self.commands.submit(ATTR_PUMPS, self.pump_id, option.upper())


def discover_filtration(coordinator, spa, add):
    """Handle partial first reports and temporarily missing settings."""
    known = set()

    def discover():
        if not coordinator.last_update_success or not coordinator.data_or_none:
            return
        additions = []
        for field, group in (("start_hour", PRIMARY), ("duration", PRIMARY), ("mode", SECONDARY)):
            if field not in known and settings(coordinator.data[ATTR_STATUS], group):
                additions.append(FiltrationSelect(coordinator, spa, group, field))
                known.add(field)
        if additions:
            add(additions)

    coordinator.config_entry.async_on_unload(coordinator.async_add_listener(discover))
    discover()


class FiltrationSelect(SmartTubEntity, SelectEntity):
    """Display confirmed configuration, independently of cycle activity."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, spa, group, field):
        self.group = group
        self.field = field
        self._attr_translation_key = f"{group}_{field}"
        super().__init__(coordinator, spa, self._attr_translation_key)
        if field == "start_hour":
            self.values = {f"{hour:02}:00": hour for hour in range(24)}
        elif field == "duration":
            self.values = {f"{hours} h": hours for hours in range(2, 25)}
        else:
            self.values = {
                mode.name.lower(): mode for mode in SpaSecondaryFiltrationCycle.SecondaryFiltrationMode
            }
        self._attr_options = list(self.values)

    @property
    def current_option(self):
        config = settings(self.spa_status, self.group)
        if not config:
            return None
        return next((k for k, v in self.values.items() if v == config[self.field]), None)

    @property
    def available(self):
        return self.coordinator.last_update_success and self.current_option is not None

    async def async_select_option(self, option):
        if option not in self.values or not self.available:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="incomplete_filtration"
            )
        try:
            await self.coordinator.filtration_writer.apply(
                self.coordinator, self.group, interactive=True, **{self.field: self.values[option]}
            )
        except (APIError, ClientError, TimeoutError):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="action_failed") from None
