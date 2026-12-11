"""Interface to the SmartTub API."""

import asyncio
from datetime import timedelta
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
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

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
    MAX_STALE_POLLS,
    POLLING_TIMEOUT,
    REMINDER_SCAN_INTERVAL,
    SCAN_INTERVAL,
)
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

    coordinator: DataUpdateCoordinator[dict[str, Any]]
    reminder_coordinator: DataUpdateCoordinator[dict[str, Any]]
    spas: list[Spa]
    _account: Account

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize an interface to SmartTub."""
        self._hass = hass
        self.api_telemetry = ApiTelemetry()
        self.communication: dict[str, SpaCommunication] = {}
        self._failed_polls: dict[str, int] = {}
        self._last_data: dict[str, dict[str, Any]] = {}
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
        except LoginFailed as ex:
            # credentials were changed or invalidated, we need new ones
            raise ConfigEntryAuthFailed from ex
        except (
            TimeoutError,
            client_exceptions.ClientOSError,
            client_exceptions.ServerDisconnectedError,
            client_exceptions.ContentTypeError,
        ) as err:
            raise ConfigEntryNotReady from err

        if any(old.disabled_by is None for old in matching_legacy_entries(self._hass, self._account.id)):
            raise ConfigEntryNotReady("Disable the previous SmartTub integration for this account")
        self.spas = await self._account.get_spas()
        await async_import_history(self._hass, entry, self.spas, self._account.id)
        self.communication = {spa.id: SpaCommunication() for spa in self.spas}

        self.coordinator = DataUpdateCoordinator(
            self._hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_method=self.async_update_data,
            update_interval=timedelta(seconds=SCAN_INTERVAL),
        )

        self.commands = {
            spa.id: CommandManager(
                spa,
                self.coordinator.async_update_listeners,
                lambda coro, name: entry.async_create_background_task(
                    self._hass, coro, name, eager_start=False
                ),
                debounce=entry.options.get(OPTION_DEBOUNCE, DEBOUNCE_SECONDS),
                confirmation=entry.options.get(OPTION_CONFIRM, CONFIRM_SECONDS),
                refresh=self.coordinator.async_request_refresh,
                temperature_failure=lambda record, spa=spa: self._notify_temperature_failure(
                    entry.entry_id, spa, record
                ),
            )
            for spa in self.spas
        }

        entry.async_on_unload(self.async_stop_commissioning)

        self.reminder_coordinator = DataUpdateCoordinator(
            self._hass,
            _LOGGER,
            name=f"{DOMAIN}_reminders",
            config_entry=entry,
            update_method=self.async_update_reminders,
            update_interval=timedelta(seconds=REMINDER_SCAN_INTERVAL),
        )

        # Both snapshots are required for initial entity discovery. Once setup
        # completes, the coordinators refresh independently.
        await self.coordinator.async_config_entry_first_refresh()
        await self.reminder_coordinator.async_config_entry_first_refresh()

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

    async def async_update_data(self) -> dict[str, Any]:
        """Query the API and return the new state."""

        results = await asyncio.gather(
            *(self._async_update_spa(spa) for spa in self.spas),
            return_exceptions=True,
        )
        data = {}
        for spa, result in zip(self.spas, results, strict=True):
            if isinstance(result, BaseException):
                raise result
            data[spa.id] = result
        return data

    async def _async_update_spa(self, spa: Spa) -> dict[str, Any]:
        """Query the state of one spa, keeping its last data over brief outages."""
        try:
            async with asyncio.timeout(POLLING_TIMEOUT):
                data = await self._get_spa_data(spa)
        except LoginFailed as err:
            if monitor := self.thermal_monitors.get(spa.id):
                monitor.disconnect()
            raise ConfigEntryAuthFailed from err
        except (APIError, TimeoutError, client_exceptions.ClientError) as err:
            if monitor := self.thermal_monitors.get(spa.id):
                monitor.disconnect()
            failed_polls = self._failed_polls.get(spa.id, 0) + 1
            self._failed_polls[spa.id] = failed_polls
            previous = self._last_data.get(spa.id)
            if previous is None or failed_polls > MAX_STALE_POLLS:
                raise UpdateFailed("Could not refresh SmartTub operational data") from err
            _LOGGER.debug(
                "Poll for %s failed (%d in a row), keeping last data: %s",
                get_spa_name(spa),
                failed_polls,
                error_label(err),
            )
            return previous

        self._failed_polls[spa.id] = 0
        self._last_data[spa.id] = data
        if monitor := self.thermal_monitors.get(spa.id):
            try:
                monitor.observe(data[ATTR_STATUS])
            except Exception:
                monitor.disconnect()
                _LOGGER.debug("SmartTub thermal observation skipped", exc_info=True)
        return data

    async def async_update_reminders(self) -> dict[str, Any]:
        """Refresh only maintenance reminders, independent of operational polling."""
        async def get_reminders(spa: Spa) -> tuple[str, dict[str, Any]]:
            async with asyncio.timeout(POLLING_TIMEOUT):
                reminders = await spa.get_reminders()
            return spa.id, {ATTR_REMINDERS: {item.id: item for item in reminders}}

        try:
            # Wait for all bounded requests before propagating a failure.
            results = await asyncio.gather(
                *(get_reminders(spa) for spa in self.spas),
                return_exceptions=True,
            )
            data = {}
            for result in results:
                if isinstance(result, BaseException):
                    raise result
                spa_id, reminders = result
                data[spa_id] = reminders
            return data
        except LoginFailed as err:
            raise ConfigEntryAuthFailed from err
        except (APIError, TimeoutError, client_exceptions.ClientError) as err:
            raise UpdateFailed("Could not refresh SmartTub reminders") from err

    async def _get_error_details(self, spa: Spa, code: int) -> list[SpaError]:
        """Cache fault metadata; the current status code remains authoritative."""
        if not code:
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
        except (APIError, TimeoutError, client_exceptions.ClientError) as err:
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
            full_status = await spa.get_status_full()
        except asyncio.CancelledError:
            self.communication[spa.id].record(began, "Interrupted or timed out")
            raise
        except Exception as err:
            self.communication[spa.id].record(began, error_label(err))
            raise
        else:
            self.communication[spa.id].record(began)
        errors = await self._get_error_details(spa, full_status.error_code or 0)
        pumps = {pump.id: pump for pump in full_status.pumps}
        lights = {light.zone: light for light in full_status.lights}
        if manager is not None:
            pumps = manager.observe_full(ATTR_PUMPS, pumps, revision)
            lights = manager.observe_full(ATTR_LIGHTS, lights, revision)
            manager.observe_full("config", manager.config_values(full_status), revision)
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

        await api.login(email, password)
        return await api.get_account()
