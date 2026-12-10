"""Diagnostics support for SmartTub."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .const import ATTR_ERRORS, ATTR_REMINDERS, ATTR_STATUS
from .controller import SmartTubConfigEntry
from .light_profiles import OPTION_PROFILES

TO_REDACT = {
    CONF_EMAIL,
    CONF_PASSWORD,
    "address",
    "panelSerialNumber",
    "spaId",
    "ssid",
    "access_token", "refresh_token", "id_token", "token", "authorization",
    "username", "emailAddress", "serialNumber", "serial", "macAddress", "ipAddress",
    "accountId", "customerId", "location", "latitude", "longitude", "wifiPassword",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SmartTubConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    controller = entry.runtime_data
    reminder_data = controller.reminder_coordinator.data or {}

    return {
        "config_entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "api_statistics": controller.api_telemetry.snapshot(),
        "spas": [
            {
                "status": async_redact_data(
                    spa_data[ATTR_STATUS].properties, TO_REDACT
                ),
                "operational_communication": controller.communication[spa_id].snapshot(),
                "consecutive_operational_poll_failures": controller._failed_polls.get(spa_id, 0),
                "thermal_learning": (
                    controller.thermal_monitors[spa_id].history.diagnostics()
                    if spa_id in controller.thermal_monitors else None
                ),
                "command_confirmation": {
                    "pending_count": controller.commands[spa_id].pending_count,
                    "last_results": dict(controller.commands[spa_id].results),
                    "last_details": dict(controller.commands[spa_id].details),
                    "recent_history": list(controller.commands[spa_id].history),
                    "debounce_seconds": controller.commands[spa_id].debounce,
                    "confirmation_seconds": controller.commands[spa_id].confirmation,
                    "unresolved_devices": [f"{kind}:{key}" for kind, items in controller.commands[spa_id]._uncertain.items() for key in items],
                },
                "lighting_commissioning": {
                    "active": controller.commands[spa_id].commissioning is not None,
                    "profiles": entry.options.get(OPTION_PROFILES, {}).get(str(spa_id), {}),
                },
                "reminders": [
                    {
                        "name": reminder.name,
                        "remaining_days": reminder.remaining_days,
                        "snoozed": reminder.snoozed,
                    }
                    for reminder in reminder_data.get(spa_id, {}).get(ATTR_REMINDERS, {}).values()
                ],
                "errors": [
                    {
                        "code": error.code,
                        "title": error.title,
                        "description": error.description,
                        "error_type": error.error_type,
                        "created_at": error.created_at.isoformat(),
                        "updated_at": error.updated_at.isoformat(),
                    }
                    for error in spa_data[ATTR_ERRORS]
                ],
            }
            for spa_id, spa_data in (controller.coordinator.data or {}).items()
        ],
    }
