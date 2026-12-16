"""Independent optional energy coordinator; errors never affect normal controls."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging
from time import monotonic

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .energy import (
    DAY, ENERGY_CONVERSION_FACTOR, ENERGY_POLL_INTERVAL_MINUTES,
    EnergyLedger, energy_periods, parse_buckets, previous_month,
)
from .history_storage import async_save_history, history_key, read_history
from .telemetry import error_label

_LOGGER = logging.getLogger(__name__)
TIMEOUT = 15
MONTHLY_SECONDS = 6 * 3600


def storage_key(entry, spa, kind):
    return history_key(DOMAIN, entry.entry_id, spa.id, kind)


class EnergyMonitor:
    def __init__(self, hass, entry, spa):
        self.spa = spa
        self.factor = ENERGY_CONVERSION_FACTOR
        self.store = Store(hass, 1, storage_key(entry, spa, "energy"), atomic_writes=True)
        self.ledger = None
        self._pending_ledger: EnergyLedger | None = None
        self.monthly = {}
        self.monthly_key = None
        self.monthly_at = None
        self.daily_at = None
        self.daily = {}
        self.coordinator = DataUpdateCoordinator(
            hass, _LOGGER, config_entry=entry, name=f"smarttub energy {spa.name}",
            update_method=self.update, update_interval=timedelta(minutes=ENERGY_POLL_INTERVAL_MINUTES),
        )

    async def query(self, start, end, monthly=False):
        interval = self.spa.EnergyUsageInterval.MONTH if monthly else self.spa.EnergyUsageInterval.DAY
        async with asyncio.timeout(TIMEOUT):
            buckets = await self.spa.get_energy_usage(interval, start, end)
        return parse_buckets(buckets, start, end, self.factor, monthly)

    async def _save_ledger(self, ledger: EnergyLedger) -> None:
        """Keep the proposed records and search position until both are on disk."""
        self._pending_ledger = ledger
        await async_save_history(self.store, ledger.export())
        self.ledger = ledger
        self._pending_ledger = None

    async def update(self):
        now = datetime.now(timezone.utc)
        today = now.date()
        try:
            if self._pending_ledger is not None:
                # Retry even if the cloud no longer returns the missing records.
                await self._save_ledger(self._pending_ledger)
            elif self.ledger is None:
                # Store.async_load can rename damaged history and report it as absent.
                raw = await self.store.hass.async_add_executor_job(read_history, self.store)
                ledger = EnergyLedger.restore(raw, today, self.factor)
                if raw is None:
                    await self._save_ledger(ledger)
                else:
                    self.ledger = ledger
            # Make a copy until the persistent save has completed. A cancelled
            # refresh cannot publish an uncommitted cumulative total.
            ledger = EnergyLedger(
                self.ledger.start, self.factor, self.ledger.daily, next_gap=self.ledger.next_gap
            )
            daily = await self.query(today - 14 * DAY, today + DAY)
            ledger.merge(daily, today)
            older = ledger.catchup(today)
            if older is not None:
                # A failed older-gap fetch must not stop the regular history.
                try:
                    ledger.merge(await self.query(*older), today)
                except Exception as err:
                    _LOGGER.debug("Older SmartTub energy gap unavailable: %s", error_label(err))
            if ledger.daily != self.ledger.daily or ledger.next_gap != self.ledger.next_gap:
                await self._save_ledger(ledger)
            self.daily, self.daily_at = daily, datetime.now(timezone.utc)
        except Exception as err:
            raise UpdateFailed(f"SmartTub energy unavailable: {error_label(err)}") from err

        key = (today.year, today.month)
        if self.monthly_key != key or self.monthly_at is None or monotonic() - self.monthly_at >= MONTHLY_SECONDS:
            try:
                start = min(today.replace(month=1, day=1), previous_month(today))
                self.monthly = await self.query(start, today + DAY, monthly=True)
                self.monthly_key, self.monthly_at = key, monotonic()
            except Exception as err:
                # Monthly failures don't make the daily or cumulative values
                # unavailable. Suppress stale monthly values until refreshed.
                self.monthly = {}
                self.monthly_key, self.monthly_at = key, None
                _LOGGER.debug("SmartTub monthly energy unavailable: %s", error_label(err))
        return self.values(today)

    def values(self, today):
        values = energy_periods(self.daily, self.monthly if self.monthly_key == (today.year, today.month) else {}, today)
        values["energy_cumulative"] = self.ledger.total if self.ledger is not None else None
        values["energy_last_updated"] = self.daily_at
        return values

    def attributes(self, key):
        result = {"estimated": True, "conversion_factor": self.factor, "reporting_timezone": "UTC",
                  "voltage_basis": 240, "source": "SmartTub energyUsage"}
        if key == "energy_cumulative" and self.ledger is not None:
            result.update(monitoring_start=self.ledger.start.isoformat(),
                          completed_days_recorded=len(self.ledger.daily),
                          missing_completed_days=self.ledger.missing(datetime.now(timezone.utc).date()),
                          delayed_daily_updates=True)
        return result
