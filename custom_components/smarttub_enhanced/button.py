"""Manual refresh and maintenance buttons scoped to one spa."""

import asyncio
from time import monotonic

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import APIError, SpaReminder
from .const import ATTR_REMINDERS, DOMAIN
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

    for spa in controller.spas:
        coordinator = controller.reminder_coordinators[spa.id]
        coordinator.async_discover_items(
            ATTR_REMINDERS, async_add_entities,
            lambda item, c=coordinator, s=spa: (
                SmartTubReset(c, s, item) if reset_days(item) else None
            ),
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


def reset_days(item):
    """Offer one-touch resets only for known reminder types."""
    if not isinstance(item, SpaReminder):
        return None
    if not item.has_schedule:
        return {"ProClear": 180, "Refresh Water": 180, "ClearRay": 365}.get(item.name)
    if (
        item.name == "Filter Clean" and item.start_date is not None
        and item.start_date <= dt_util.utcnow() and type(item.duration_days) is int
        and 30 <= item.duration_days <= 365
    ):
        return item.duration_days
    return None


class SmartTubReset(SmartTubEntity, ButtonEntity):
    """Reset one reminder, then confirm it from the cloud without retrying the write."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "reset_maintenance"
    _last_press = None
    _pending = False

    def __init__(self, coordinator, spa, item):
        super().__init__(coordinator, spa, f"reset-reminder-{item.id}")
        self._item_id = item.id
        self._name = item.name
        self._days = reset_days(item)
        self._attr_translation_placeholders = {
            "reminder_name": item.name, "days": str(self._days),
        }

    def _current(self):
        item = (self.coordinator.data.get(ATTR_REMINDERS) or {}).get(self._item_id)
        if item and item.name == self._name and reset_days(item) == self._days:
            return item
        return None

    @property
    def available(self):
        return super().available and self._current() is not None

    async def async_press(self):
        if not self.available or (item := self._current()) is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="reminder_unavailable")
        if self._pending or (
            self._last_press is not None and monotonic() - self._last_press < 60
        ):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="reset_recent")
        if item.days_at(dt_util.utcnow()) == self._days and item.state == "INACTIVE" and item.snoozed is False:
            return
        self._pending = True
        self._last_press = monotonic()
        try:
            await item.reset(self._days)
            # Give the cloud time to apply the write. Never repeat the PATCH.
            await asyncio.sleep(3)
            await self.coordinator.async_refresh()
            if self.available and (new := self._current()) is not None:
                if new.state == "INACTIVE" and new.snoozed is False:
                    if item.start_date is not None:
                        if new.start_date > item.start_date:
                            return
                    elif new.remaining_days == self._days:
                        return
        except (APIError, TimeoutError):
            pass
        finally:
            self._pending = False
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="reset_unconfirmed")
