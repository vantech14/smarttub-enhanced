"""Persistent storage shared by history migration and normal monitoring."""
import hashlib
import json
from pathlib import Path

from homeassistant.helpers.storage import Store


def history_key(domain, entry_id, spa_id, kind):
    spa_key = hashlib.sha256(str(spa_id).encode()).hexdigest()[:24]
    return f"{domain}.{entry_id}.{spa_key}.{kind}"


def read_history(store: Store) -> dict | None:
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


async def async_save_history(store: Store, payload: dict) -> None:
    """Check disk because Store.async_save can log a failed write and return."""
    await store.async_save(payload)
    if await store.hass.async_add_executor_job(read_history, store) != payload:
        raise OSError("Could not verify saved SmartTub history")
