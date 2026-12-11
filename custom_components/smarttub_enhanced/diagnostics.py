"""Redacted account statistics and per-spa diagnostics."""

from typing import Any

from homeassistant.core import HomeAssistant

from .const import ATTR_ERRORS, ATTR_REMINDERS, ATTR_STATUS, SCAN_INTERVAL
from .controller import SmartTubConfigEntry
from .light_profiles import OPTION_PROFILES

# Only known operational fields. Do not export raw vendor payloads, identifying
# device/network metadata, arbitrary URLs, credentials or account configuration.
STATUS_FIELDS = {
    "ambientTemperature",
    "blowoutCycle",
    "cleanupCycle",
    "current",
    "demoMode",
    "displayTemperatureFormat",
    "errorCode",
    "flowSwitch",
    "heatMode",
    "heater",
    "highTemperatureLimit",
    "lastUpdated",
    "online",
    "ozone",
    "setTemperature",
    "state",
    "uv",
    "uvOnDemand",
    "temperature",
    "temperatureLastUpdated",
    "cycle",
    "duration",
    "mode",
    "startHour",
    "status",
    "intensity",
    "zone",
    "zoneType",
    "speed",
    "type",
    "strength",
    "quality",
    "updateAt",
}
STATUS_GROUPS = {
    "fieldsLastUpdated",
    "water",
    "signal",
    "primaryFiltration",
    "secondaryFiltration",
    "pumps",
    "lights",
}


def _status(properties):
    result = {}
    for key, value in properties.items():
        if key in STATUS_FIELDS and not isinstance(value, (dict, list)):
            result[key] = value
        elif key in STATUS_GROUPS:
            if isinstance(value, dict):
                result[key] = _status(value)
            elif isinstance(value, list):
                result[key] = [_status(item) for item in value if isinstance(item, dict)]
    return result


def _redact(value):
    if isinstance(value, dict):
        return {
            key: "**REDACTED**"
            if any(
                part in str(key).lower()
                for part in (
                    "token",
                    "password",
                    "authorization",
                    "account",
                    "email",
                    "url",
                    "secret",
                    "spaid",
                    "spa_id",
                    "serial",
                    "address",
                    "ssid",
                )
            )
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str) and ("://" in value or "bearer " in value.lower() or "@" in value):
        return "**REDACTED**"
    return value


def _spa_diagnostics(entry, spa_id):
    controller = entry.runtime_data
    coordinator = controller.coordinators[spa_id]
    spa_data = coordinator.data_or_none or {}
    reminders = controller.reminder_coordinators[spa_id]
    hardware = controller.hardware_coordinators[spa_id]
    commands = controller.commands[spa_id]
    interval = coordinator.update_interval.total_seconds()
    return {
        "status": _status(spa_data[ATTR_STATUS].properties) if spa_data else {},
        "operational_communication": controller.communication[spa_id].snapshot(),
        "consecutive_operational_poll_failures": coordinator.failures,
        "operational_polling": {
            "normal_interval_seconds": SCAN_INTERVAL,
            "effective_interval_seconds": interval,
            "backoff_active": interval > SCAN_INTERVAL,
        },
        "freshness": controller.freshness[spa_id].diagnostics(),
        "automatic_hardware_monitoring": hardware.update_interval is not None
        and not entry.pref_disable_polling,
        "last_successful_hardware_refresh": hardware.last_update_success_time,
        "last_successful_maintenance_refresh": reminders.last_update_success_time,
        "thermal_learning": (
            controller.thermal_monitors[spa_id].history.diagnostics()
            if spa_id in controller.thermal_monitors
            else None
        ),
        "command_confirmation": {
            "pending_count": commands.pending_count,
            "last_results": dict(commands.results),
            "last_details": dict(commands.details),
            "recent_history": list(commands.history),
            "debounce_seconds": commands.debounce,
            "confirmation_seconds": commands.confirmation,
            "active_delays_seconds": dict(commands.confirmation_delays),
            "unresolved_devices": commands.unresolved_commands,
        },
        "lighting_commissioning": {
            "active": commands.commissioning is not None,
            "profiles": entry.options.get(OPTION_PROFILES, {}).get(str(spa_id), {}),
        },
        "reminders": [
            {
                "name": reminder.name,
                "remaining_days": reminder.remaining_days,
                "snoozed": reminder.snoozed,
            }
            for reminder in (reminders.data_or_none or {}).get(ATTR_REMINDERS, {}).values()
        ],
        "errors": [
            {
                "code": error.code,
                "error_type": error.error_type,
                "created_at": error.created_at.isoformat(),
                "updated_at": error.updated_at.isoformat(),
            }
            for error in spa_data.get(ATTR_ERRORS, [])
        ],
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SmartTubConfigEntry
) -> dict[str, Any]:
    """Return diagnostics without triggering any requests."""
    controller = entry.runtime_data
    return {
        "api_statistics": controller.api_telemetry.snapshot(),
        "spas": [_redact(_spa_diagnostics(entry, spa.id)) for spa in controller.spas],
    }
