"""Manual, read-only hardware diagnostics refresh."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .entity import SmartTubEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data
    async_add_entities([
        SmartTubRefreshDiagnostics(controller.hardware_coordinators[spa.id], spa)
        for spa in controller.spas
    ])


class SmartTubRefreshDiagnostics(SmartTubEntity, ButtonEntity):
    _attr_translation_key = "refresh_advanced_diagnostics"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator, spa):
        super().__init__(coordinator, spa, "refresh_advanced_diagnostics")

    @property
    def available(self):
        # Permit retry after an optional endpoint failure.
        return True

    async def async_press(self):
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("SmartTub hardware diagnostics refresh failed")
