"""Read-only import of explicitly selected, disabled legacy SmartTub data."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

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


def _read_history(store: Store) -> dict | None:
    """Read a storage envelope in the executor, without recovery or migration writes.

    Store.async_load can rename corrupt files even for read-only stores. Reading
    the file also ensures verification sees persisted data, never a pending save.
    """
    try:
        envelope = json.loads(Path(store.path).read_bytes())
    except FileNotFoundError:
        return None
    if (
        not isinstance(envelope, dict)
        or envelope.get("key") != store.key
        or type(envelope.get("version")) is not int
        or envelope["version"] != store.version
        or type(envelope.get("minor_version", 1)) is not int
        or envelope.get("minor_version", 1) < 1
        or not isinstance(envelope.get("data"), dict)
    ):
        raise ValueError("Invalid SmartTub history envelope")
    return envelope["data"]


def _validate_history(kind: str, raw: dict) -> dict:
    """Accept compatible minor revisions only if all records can be restored."""
    if kind == "energy":
        return EnergyLedger.restore(
            raw, datetime.now(timezone.utc).date(), ENERGY_CONVERSION_FACTOR
        ).export()
    if not isinstance(raw.get("rates"), list):
        raise ValueError("Invalid thermal history")
    history = ThermalHistory(raw)
    if len(history.rates) != len(raw["rates"]):
        raise ValueError("Invalid thermal history records")
    return history.export()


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
        spa_ids = [spa.id for spa in spas]
        if (
            not spa_ids
            or any(type(key) not in (str, int) or not str(key).strip() for key in spa_ids)
            or len(set(map(str, spa_ids))) != len(spa_ids)
        ):
            raise ValueError("Incomplete SmartTub spa inventory")
        for spa_id in spa_ids:
            for kind in ("energy", "thermal"):
                dest = Store(
                    hass, 1, history_key(DOMAIN, entry.entry_id, spa_id, kind),
                    atomic_writes=True,
                )
                existing = await hass.async_add_executor_job(_read_history, dest)
                if existing is not None:
                    _validate_history(kind, existing)
                    continue
                source = Store(
                    hass, 1, history_key(LEGACY_DOMAIN, legacy.entry_id, spa_id, kind),
                    read_only=True,
                )
                raw = await hass.async_add_executor_job(_read_history, source)
                if raw is None:
                    continue
                payload = _validate_history(kind, raw)
                await dest.async_save(payload)
                # HA logs some write errors without raising them to the caller.
                if await hass.async_add_executor_job(_read_history, dest) != payload:
                    raise ValueError("Could not verify SmartTub history copy")
        # Consume the import request only after every copy completes. Retries
        # skip already copied stores and never reimport after a deliberate reset.
        data = dict(entry.data)
        data.pop(LEGACY_ENTRY_ID, None)
        hass.config_entries.async_update_entry(entry, data=data)
    except Exception as err:
        raise ConfigEntryNotReady("Could not copy legacy SmartTub history; original data was retained") from err
