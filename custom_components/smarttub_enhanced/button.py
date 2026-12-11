"""Manual, read-only refreshes scoped to one spa and endpoint."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import SmartTubEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data
    async_add_entities(
        [
            SmartTubRefresh(coordinators[spa.id], spa, key)
            for spa in controller.spas
            for key, coordinators in (
                ("refresh_spa_status", controller.coordinators),
                ("refresh_maintenance_reminders", controller.reminder_coordinators),
                ("refresh_advanced_diagnostics", controller.hardware_coordinators),
            )
        ]
    )


class SmartTubRefresh(SmartTubEntity, ButtonEntity):
    """Remain available even before discovery or after a failed update."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, spa, key):
        super().__init__(coordinator, spa, key)
        self._attr_translation_key = key

    @property
    def available(self):
        return True

    async def async_press(self):
        await self.coordinator.async_manual_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refresh_failed",
            )
