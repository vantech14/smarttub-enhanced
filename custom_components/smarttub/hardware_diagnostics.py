"""Optional hardware diagnostics, isolated from operational polling."""
import asyncio
from datetime import timedelta
import logging
from math import isfinite

_LOGGER = logging.getLogger(__name__)
OPTION_HARDWARE = "advanced_hardware_enabled"
OPTION_HARDWARE_INTERVAL = "advanced_hardware_interval_minutes"
DEFAULT_HARDWARE_INTERVAL = 15
HARDWARE_INTERVALS = (5, 15, 30, 60)
HARDWARE_TIMEOUT = 10


def uptime_values(debug):
    uptime = debug.get("uptime") if isinstance(debug, dict) else None
    uptime = uptime if isinstance(uptime, dict) else {}
    def valid(key):
        value = uptime.get(key)
        return value if type(value) in (int, float) and isfinite(value) and value >= 0 else None
    return {
        "module_uptime": valid("system"),
        "network_uptime": valid("connection"),
        "controller_uptime": valid("tubController"),
    }


def hardware_interval(options):
    if options.get(OPTION_HARDWARE) is not True:
        return None
    value = options.get(OPTION_HARDWARE_INTERVAL, DEFAULT_HARDWARE_INTERVAL)
    if type(value) is not int or value not in HARDWARE_INTERVALS:
        value = DEFAULT_HARDWARE_INTERVAL
    return timedelta(minutes=value)


def make_hardware_coordinator(hass, entry, spa):
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
    from .telemetry import error_label

    async def update():
        try:
            async with asyncio.timeout(HARDWARE_TIMEOUT):
                debug = await spa.get_debug_status()
            if not isinstance(debug, dict):
                raise ValueError("Missing hardware diagnostic object")
            return uptime_values(debug)
        except Exception as err:
            # Optional endpoint failure must never affect operational setup,
            # trigger reauth independently, or overwrite operational data.
            raise UpdateFailed(f"Hardware diagnostics unavailable: {error_label(err)}") from err

    return DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry,
        name=f"smarttub hardware {spa.name}",
        update_method=update, update_interval=hardware_interval(entry.options),
    )
