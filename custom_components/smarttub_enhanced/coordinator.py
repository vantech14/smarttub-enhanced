"""One Home Assistant schedule and one in-flight read per spa and resource."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from functools import cached_property
from time import monotonic

from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import (
    TimestampDataUpdateCoordinator,
    UpdateFailed,
)

from .const import MAX_CACHED_SECONDS, SCAN_INTERVAL
from .filtration import FiltrationWriter


class SpaCoordinator(TimestampDataUpdateCoordinator):
    """Join concurrent button presses, including during an automatic refresh."""

    _reading: asyncio.Event | None = None
    _last_manual: float | None = None
    _manual_failures = 0
    _previous_success = True

    async def _async_update_data(self):
        self._previous_success = self.last_update_success
        self._reading = asyncio.Event()
        try:
            return await super()._async_update_data()
        finally:
            # HA commits the result synchronously before yielding to waiters.
            self._reading.set()
            self._reading = None

    @callback
    def _async_refresh_finished(self):
        super()._async_refresh_finished()
        # HA normally suppresses repeated failure notifications. Diagnostics
        # and the availability of cached controls can still change.
        if not self.last_update_success and not self._previous_success:
            self.async_update_listeners()

    async def async_manual_refresh(self):
        """Do not enqueue a trailing request via the normal HA debouncer."""
        if self._reading:
            await self._reading.wait()
            self._last_manual = monotonic()
            return
        # Permit an immediate retry on failure, then limit button bursts.
        if (
            self._last_manual is not None
            and monotonic() - self._last_manual < 2
            and (self.last_update_success or self._manual_failures >= 2)
        ):
            return
        await self.async_refresh()
        self._last_manual = monotonic()
        self._manual_failures = 0 if self.last_update_success else self._manual_failures + 1

    @callback
    def async_when_ready(self, discover: Callable[[], None]) -> None:
        """Defer discovery until the first snapshot if an endpoint starts down."""
        if self.data_or_none is not None:
            discover()
            return

        @callback
        def check():
            nonlocal unsubscribe
            if self.data_or_none is not None and unsubscribe:
                unsubscribe()
                unsubscribe = None
                discover()

        unsubscribe = self.async_add_listener(check)
        self.config_entry.async_on_unload(lambda: unsubscribe and unsubscribe())

    @callback
    def async_discover_items(self, group, add_entities, factory) -> None:
        """Add each supported device once, including devices reported after startup.

        Keep IDs through temporary absences. Existing entities read their own
        availability from the latest snapshot. Each platform has its own set so
        a pump changing capability can appear on a different platform.
        """
        known = set()

        @callback
        def discover():
            if not self.last_update_success or self.data_or_none is None:
                return
            additions = []
            for key, item in self.data[group].items():
                if key in known:
                    continue
                if (entity := factory(item)) is not None:
                    known.add(key)
                    additions.append(entity)
            if additions:
                add_entities(additions)

        self.config_entry.async_on_unload(self.async_add_listener(discover))
        discover()


class OperationalCoordinator(SpaCoordinator):
    """Change HA's next interval in place, without a second polling timer."""

    @cached_property
    def filtration_writer(self):
        return FiltrationWriter()

    failures = 0
    _success_at: float | None = None
    _retry_at = 0.0

    async def _async_update_data(self):
        try:
            data = await super()._async_update_data()
        except UpdateFailed as err:
            self.failures += 1
            seconds = (SCAN_INTERVAL, 120, 240, 300)[min(self.failures, 4) - 1]
            if err.retry_after is not None:
                self._retry_at = monotonic() + err.retry_after
                # HA staggers its scheduled calls and can fire slightly early.
                seconds = max(seconds, err.retry_after + 1)
                err.retry_after = seconds
            self.update_interval = timedelta(seconds=seconds)
            raise
        self.failures = 0
        self._success_at = monotonic()
        self._retry_at = 0.0
        self.update_interval = timedelta(seconds=SCAN_INTERVAL)
        return data

    async def async_manual_refresh(self):
        if monotonic() < self._retry_at:
            return
        await super().async_manual_refresh()

    async def async_confirm_filtration(self):
        """Read back each UI edit even during the service refresh cooldown."""
        if monotonic() >= self._retry_at:
            await self.async_refresh()

    async def async_request_refresh(self):
        """Service and post-command refreshes must also respect Retry-After."""
        if monotonic() >= self._retry_at:
            await super().async_request_refresh()

    @property
    def cache_usable(self) -> bool:
        """Retain brief outages only if the next poll fits the age budget."""
        return (
            isinstance(self.last_exception, UpdateFailed)
            and self._success_at is not None
            and monotonic() - self._success_at + self.update_interval.total_seconds()
            <= MAX_CACHED_SECONDS
        )
