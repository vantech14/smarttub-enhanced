"""Interface to the SmartTub API."""

import asyncio
from datetime import timedelta
from functools import partial
import logging
from time import monotonic
from typing import Any

from aiohttp import client_exceptions
from .api import APIError, LoginFailed, SmartTub, Spa, SpaError
from .api.api import Account

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import UpdateFailed

from .command_manager import CommandManager, OPTION_DEBOUNCE, OPTION_CONFIRM, DEBOUNCE_SECONDS, CONFIRM_SECONDS
from .const import (
    ATTR_ERRORS,
    ATTR_LIGHTS,
    ATTR_PUMPS,
    ATTR_REMINDERS,
    ATTR_SENSORS,
    ATTR_STATUS,
    DOMAIN,
    ERROR_DETAILS_INTERVAL,
    ERROR_DETAILS_RETRY_INTERVAL,
    ERROR_DETAILS_TIMEOUT,
    POLLING_TIMEOUT,
    REMINDER_SCAN_INTERVAL,
    SCAN_INTERVAL,
)
from .coordinator import OperationalCoordinator, SpaCoordinator
from .freshness import Freshness
from .helpers import get_spa_name
from .hardware_diagnostics import make_hardware_coordinator
from .energy import OPTION_ENERGY
from .energy_coordinator import EnergyMonitor
from .thermal_tracking import OPTION_THERMAL
from .thermal_monitor import ThermalMonitor
from .migration import async_import_history, matching_legacy_entries
from .telemetry import ApiTelemetry, SpaCommunication, error_label
from .thermostat_notifications import temperature_failure_notification

_LOGGER = logging.getLogger(__name__)

type SmartTubConfigEntry = ConfigEntry[SmartTubController]


class SmartTubController:
    """Interface between Home Assistant and the SmartTub API."""

    spas: list[Spa]
    _account: Account

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize an interface to SmartTub."""
        self._hass = hass
        self.api_telemetry = ApiTelemetry()
        self.communication: dict[str, SpaCommunication] = {}
        self.coordinators: dict[str, OperationalCoordinator] = {}
        self.reminder_coordinators: dict[str, SpaCoordinator] = {}
        self.freshness: dict[str, Freshness] = {}
        self.commands: dict[str, CommandManager] = {}
        self._error_details: dict[str, tuple[int, list[SpaError], float]] = {}
        self.thermal_monitors = {}
        self.energy_monitors = {}

    async def async_setup_entry(self, entry: SmartTubConfigEntry) -> bool:
        """Perform initial setup.

        Authenticate, query static state, set up polling, and otherwise make
        ready for normal operations .
        """

        try:
            self._account = await self.login(
                entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
            )
            if any(old.disabled_by is None for old in matching_legacy_entries(self._hass, self._account.id)):
                raise ConfigEntryNotReady("Disable the previous SmartTub integration for this account")
            # Bound the whole inventory, including all pages and detail reads.
            async with asyncio.timeout(POLLING_TIMEOUT):
                self.spas = await self._account.get_spas()
        except LoginFailed as ex:
            raise ConfigEntryAuthFailed from ex
        except (APIError, TimeoutError, client_exceptions.ClientError) as err:
            raise ConfigEntryNotReady(
                "SmartTub is unavailable", retry_after=getattr(err, "retry_after", None)
            ) from err

        if not self.spas:
            # With no coordinators there would be no further discovery until reload.
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN, translation_key="no_spas", retry_after=SCAN_INTERVAL
            )
        await async_import_history(self._hass, entry, self.spas, self._account.id)
        self.communication = {spa.id: SpaCommunication() for spa in self.spas}

        self.freshness = {spa.id: Freshness() for spa in self.spas}
        for spa in self.spas:
            self.coordinators[spa.id] = OperationalCoordinator(
                self._hass, _LOGGER, name=DOMAIN, config_entry=entry,
                update_method=partial(self._async_update_spa, spa),
                update_interval=timedelta(seconds=SCAN_INTERVAL),
            )
            self.reminder_coordinators[spa.id] = SpaCoordinator(
                self._hass, _LOGGER, name=f"{DOMAIN}_reminders", config_entry=entry,
                update_method=partial(self.async_update_reminders, spa),
                update_interval=timedelta(seconds=REMINDER_SCAN_INTERVAL),
            )

        self.commands = {
            spa.id: CommandManager(
                spa,
                self.coordinators[spa.id].async_update_listeners,
                lambda coro, name: entry.async_create_background_task(
                    self._hass, coro, name, eager_start=False
                ),
                debounce=entry.options.get(OPTION_DEBOUNCE, DEBOUNCE_SECONDS),
                confirmation=entry.options.get(OPTION_CONFIRM, CONFIRM_SECONDS),
                refresh=self.coordinators[spa.id].async_request_refresh,
                temperature_failure=lambda record, spa=spa: self._notify_temperature_failure(
                    entry.entry_id, spa, record
                ),
            )
            for spa in self.spas
        }

        entry.async_on_unload(self.async_stop_commissioning)

        # An unavailable spa must not hold back discovery for healthy spas.
        results = await asyncio.gather(
            *(coordinator.async_config_entry_first_refresh()
              for coordinator in self.coordinators.values()),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, ConfigEntryNotReady):
                raise result

        for reminders in self.reminder_coordinators.values():
            entry.async_create_background_task(
                self._hass, reminders.async_refresh(), "smarttub_reminders_initial", eager_start=False
            )

        self.hardware_coordinators = {
            spa.id: make_hardware_coordinator(self._hass, entry, spa) for spa in self.spas
        }
        for hardware in self.hardware_coordinators.values():
            if hardware.update_interval is not None:
                # Opt-in polling continues even when all uptime entities are disabled.
                entry.async_on_unload(hardware.async_add_listener(lambda: None))
                entry.async_create_background_task(self._hass, hardware.async_refresh(),
                                                   "smarttub_hardware_initial", eager_start=False)

        if entry.options.get(OPTION_ENERGY) is True:
            self.energy_monitors = {spa.id: EnergyMonitor(self._hass, entry, spa) for spa in self.spas}
            for monitor in self.energy_monitors.values():
                energy = monitor.coordinator
                entry.async_on_unload(energy.async_add_listener(lambda: None))
                entry.async_create_background_task(self._hass, energy.async_refresh(),
                                                   "smarttub_energy_initial", eager_start=False)
        if entry.options.get(OPTION_THERMAL) is True:
            self.thermal_monitors = {spa.id: ThermalMonitor(self._hass, entry, spa) for spa in self.spas}
            for monitor in self.thermal_monitors.values():
                await monitor.load()
                entry.async_on_unload(monitor.flush)

        self.async_register_devices(entry)

        return True

    @callback
    def _notify_temperature_failure(self, entry_id: str, spa: Spa, record: dict[str, Any]) -> None:
        """Publish a persistent alert even when the command came from an automation."""
        persistent_notification.async_create(
            self._hass,
            **temperature_failure_notification(get_spa_name(spa), entry_id, spa.id, record),
        )

    async def async_stop_commissioning(self) -> None:
        for manager in self.commands.values():
            if manager.commissioning is not None:
                await manager.commissioning.close(cleanup=True)

    @callback
    def async_discover(self, add_entities, factory) -> None:
        """Add each spa's entities once its first status is available."""
        for spa in self.spas:
            coordinator = self.coordinators[spa.id]
            coordinator.async_when_ready(
                lambda spa=spa, coordinator=coordinator: add_entities(factory(spa, coordinator))
            )

    async def _async_update_spa(self, spa: Spa) -> dict[str, Any]:
        """Fetch one spa. HA retains the previous data on UpdateFailed."""
        monitor = self.thermal_monitors.get(spa.id)
        freshness = self.freshness[spa.id]
        try:
            data = await self._get_spa_data(spa)
        except (ConfigEntryAuthFailed, APIError, TimeoutError,
                client_exceptions.ClientError, ValueError, KeyError, TypeError) as err:
            if monitor:
                monitor.disconnect()
            freshness.unavailable()
            if manager := self.commands.get(spa.id):
                manager.reset_poll_recovery()
            if isinstance(err, (LoginFailed, ConfigEntryAuthFailed)):
                raise ConfigEntryAuthFailed from err
            raise UpdateFailed(
                f"SmartTub operational data unavailable: {error_label(err)}",
                retry_after=getattr(err, "retry_after", None),
            ) from err

        if monitor:
            try:
                if freshness.pause_learning:
                    monitor.disconnect(freshness.reason)
                else:
                    monitor.observe(data[ATTR_STATUS])
            except Exception:
                monitor.disconnect()
                _LOGGER.debug("SmartTub thermal observation skipped", exc_info=True)
        return data

    async def async_update_reminders(self, spa: Spa) -> dict[str, Any]:
        """A reminder outage must not prevent setup or change operational state."""
        try:
            async with asyncio.timeout(POLLING_TIMEOUT):
                reminders = await spa.get_reminders()
            return {ATTR_REMINDERS: {item.id: item for item in reminders}}
        except Exception as err:
            raise UpdateFailed(f"SmartTub reminders unavailable: {error_label(err)}") from err

    async def _get_error_details(self, spa: Spa, code: int | None) -> list[SpaError]:
        """Cache fault metadata; the current status code remains authoritative."""
        if type(code) is not int or code < 0:
            return []
        if code == 0:
            self._error_details.pop(spa.id, None)
            return []

        cached = self._error_details.get(spa.id)
        if cached is not None and cached[0] == code:
            if monotonic() < cached[2]:
                return cached[1]
            previous = cached[1]
        else:
            previous = []

        try:
            async with asyncio.timeout(ERROR_DETAILS_TIMEOUT):
                errors = await spa.get_errors()
        except LoginFailed as err:
            raise ConfigEntryAuthFailed from err
        except (APIError, TimeoutError, client_exceptions.ClientError,
                KeyError, TypeError, ValueError, OverflowError) as err:
            _LOGGER.debug("SmartTub fault details unavailable (%s)", type(err).__name__)
            errors = previous
            interval = ERROR_DETAILS_RETRY_INTERVAL
        else:
            interval = ERROR_DETAILS_INTERVAL

        self._error_details[spa.id] = (code, errors, monotonic() + interval)
        return errors

    async def _get_spa_data(self, spa: Spa) -> dict[str, Any]:
        manager = self.commands.get(spa.id)
        revision = manager.snapshot() if manager is not None else None
        began = monotonic()
        try:
            # Fault metadata and thermostat fallback have separate deadlines.
            async with asyncio.timeout(POLLING_TIMEOUT):
                full_status = await spa.get_status_full()
        except asyncio.CancelledError:
            self.communication[spa.id].record(began, "Interrupted or timed out")
            raise
        except Exception as err:
            self.communication[spa.id].record(began, error_label(err))
            raise
        else:
            self.communication[spa.id].record(began)
        freshness = self.freshness[spa.id]
        freshness.observe(
            full_status.properties, self.communication[spa.id].last_success,
            manager.last_unconfirmed_at if manager else None,
        )
        errors = await self._get_error_details(spa, full_status.error_code)
        pumps = {pump.id: pump for pump in full_status.pumps}
        lights = {light.zone: light for light in full_status.lights}
        if manager is not None and freshness.suspect_snapshot:
            # Do not resolve an ambiguous setting or replace newer targeted
            # evidence with a known older or suspected cached snapshot.
            manager.reset_poll_recovery()
            pumps = dict(manager.confirmed[ATTR_PUMPS])
            lights = dict(manager.confirmed[ATTR_LIGHTS])
        elif manager is not None:
            await manager.async_observe_config(full_status, revision)
            observed_at = (
                freshness.status_at
                if freshness.stale is False and freshness.online is not False else None
            )
            pumps = manager.observe_full(ATTR_PUMPS, pumps, revision, observed_at=observed_at)
            lights = manager.observe_full(ATTR_LIGHTS, lights, revision, observed_at=observed_at)
        return {
            ATTR_STATUS: full_status,
            ATTR_PUMPS: pumps,
            ATTR_LIGHTS: lights,
            ATTR_ERRORS: errors,
            ATTR_SENSORS: {sensor.address: sensor for sensor in full_status.sensors},
        }

    @callback
    def async_register_devices(self, entry: SmartTubConfigEntry) -> None:
        """Register devices with the device registry for all spas."""
        device_registry = dr.async_get(self._hass)
        for spa in self.spas:
            device_registry.async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={(DOMAIN, spa.id)},
                manufacturer=spa.brand,
                name=get_spa_name(spa),
                model=spa.model,
            )

    async def login(self, email: str, password: str) -> Account:
        """Retrieve the account corresponding to the specified email and password."""

        api = SmartTub(async_get_clientsession(self._hass), telemetry=self.api_telemetry)

        async with asyncio.timeout(POLLING_TIMEOUT):
            await api.login(email, password)
            return await api.get_account()
