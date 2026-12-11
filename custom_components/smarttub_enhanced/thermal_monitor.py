"""Connect thermal learning to successful operational snapshots and local storage."""
from datetime import datetime, timezone
import logging

from homeassistant.helpers.storage import Store

from .energy_coordinator import storage_key
from .thermal_tracking import ThermalHistory

_LOGGER = logging.getLogger(__name__)


class ThermalMonitor:
    def __init__(self, hass, entry, spa):
        self.store = Store(hass, 1, storage_key(entry, spa, "thermal"), atomic_writes=True)
        self.history = ThermalHistory()
        self.dirty = False
        self.storage_ok = True

    async def load(self):
        try:
            self.history = ThermalHistory(await self.store.async_load())
        except Exception:
            self.storage_ok = False
            _LOGGER.warning("SmartTub thermal history could not be loaded; using session-only history")

    def observe(self, status):
        if self.history.observe(status.properties, datetime.now(timezone.utc)):
            self.dirty = True
            if self.storage_ok:
                self.store.async_delay_save(self.history.export, 5)

    def disconnect(self, reason="operational_poll_failed"):
        self.history.disconnect(reason)

    async def flush(self):
        if self.dirty and self.storage_ok:
            await self.store.async_save(self.history.export())
            self.dirty = False
