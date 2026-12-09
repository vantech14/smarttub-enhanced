"""Read-only import of explicitly selected, disabled legacy SmartTub data."""
from datetime import datetime, timezone
import hashlib

from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.storage import Store

from .const import DOMAIN, LEGACY_DOMAIN
from .energy import ENERGY_CONVERSION_FACTOR, EnergyLedger
from .thermal_tracking import ThermalHistory

LEGACY_ENTRY_ID = "legacy_entry_id"


def matching_legacy_entries(hass, account_id):
    """Match only the authenticated account's stable ID, never another account."""
    return [
        entry for entry in hass.config_entries.async_entries(LEGACY_DOMAIN)
        if entry.unique_id is not None and str(entry.unique_id) == str(account_id)
    ]


def history_key(domain, entry_id, spa_id, kind):
    spa_key = hashlib.sha256(str(spa_id).encode()).hexdigest()[:24]
    return f"{domain}.{entry_id}.{spa_key}.{kind}"


async def async_import_history(hass, entry, spas, account_id):
    """Copy legacy history once per destination; never overwrite or delete source."""
    legacy_id = entry.data.get(LEGACY_ENTRY_ID)
    if not legacy_id:
        return
    legacy = next(
        (old for old in matching_legacy_entries(hass, account_id)
         if old.entry_id == legacy_id and old.disabled_by is not None), None
    )
    if legacy is None:
        raise ConfigEntryNotReady("The selected legacy SmartTub entry is missing or no longer disabled")
    try:
        for spa in spas:
            for kind in ("energy", "thermal"):
                dest = Store(hass, 1, history_key(DOMAIN, entry.entry_id, spa.id, kind), atomic_writes=True)
                if await dest.async_load() is not None:
                    continue
                source = Store(hass, 1, history_key(LEGACY_DOMAIN, legacy.entry_id, spa.id, kind))
                raw = await source.async_load()
                if raw is None:
                    continue
                if kind == "energy":
                    raw = EnergyLedger.restore(raw, datetime.now(timezone.utc).date(), ENERGY_CONVERSION_FACTOR).export()
                else:
                    if not isinstance(raw, dict) or not isinstance(raw.get("rates"), list):
                        raise ValueError("Invalid legacy thermal history")
                    raw = ThermalHistory(raw).export()
                await dest.async_save(raw)
        # Consume the import request only after every copy completes. Retries
        # skip already copied stores and never reimport after a deliberate reset.
        data = dict(entry.data)
        data.pop(LEGACY_ENTRY_ID, None)
        hass.config_entries.async_update_entry(entry, data=data)
    except Exception as err:
        raise ConfigEntryNotReady("Could not copy legacy SmartTub history; original data was retained") from err
