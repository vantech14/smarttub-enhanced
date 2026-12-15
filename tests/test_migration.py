"""Migration regression tests using Home Assistant stores in a temporary directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import storage
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

from custom_components.smarttub_enhanced import migration

ENERGY = {"factor": 22, "start": "2024-01-01", "daily": {"2024-01-01": 4.5}}
THERMAL = {
    "rates": [{"at": "2024-01-01T12:00:00+00:00", "mode": "ON", "rate": 2, "seconds": 900}]
}


class MigrationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.legacy = SimpleNamespace(entry_id="old", unique_id="account", disabled_by="user")
        self.entry = SimpleNamespace(entry_id="new", data={migration.LEGACY_ENTRY_ID: "old"})
        self.hass = HomeAssistant(self.enterContext(TemporaryDirectory()))
        self.hass.config_entries = self.manager = Mock()
        self.manager.async_entries.return_value = [self.legacy]
        # Exercise HA's real storage envelope, serialization and error handling.
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        self.spa = SimpleNamespace(id="spa")
        self.source = self.store(legacy=True)
        self.destination = self.store()

    def store(self, *, legacy=False, kind="thermal", version=1, minor_version=1):
        domain, entry = ("smarttub", "old") if legacy else ("smarttub_enhanced", "new")
        key = migration.history_key(domain, entry, "spa", kind)
        return Store(self.hass, version, key, minor_version=minor_version)

    async def do_import(self, *, spas=None, account="account"):
        await migration.async_import_history(
            self.hass, self.entry, [self.spa] if spas is None else spas, account
        )

    async def test_copy_legacy_history_without_writing_source(self):
        source = self.store(legacy=True, minor_version=2)
        await source.async_save(THERMAL)
        before = Path(source.path).read_bytes()
        await self.store(legacy=True, kind="energy").async_save(ENERGY)
        await self.do_import()
        self.assertEqual(Path(source.path).read_bytes(), before)
        self.assertEqual(await self.destination.async_load(), THERMAL)
        self.assertEqual(await self.store(kind="energy").async_load(), ENERGY)
        self.manager.async_update_entry.assert_called_once_with(self.entry, data={})

    async def test_existing_destination_is_not_overwritten(self):
        await self.source.async_save({"rates": []})
        await self.destination.async_save(THERMAL)
        with patch.object(Store, "async_save") as save:
            await self.do_import()
            save.assert_not_called()
        self.assertEqual(await self.destination.async_load(), THERMAL)
        self.manager.async_update_entry.assert_called_once_with(self.entry, data={})

    async def test_active_or_wrong_account_cannot_import(self):
        await self.source.async_save(THERMAL)
        self.legacy.disabled_by = None
        with self.assertRaises(ConfigEntryNotReady):
            await self.do_import()
        self.legacy.disabled_by = "user"
        with self.assertRaises(ConfigEntryNotReady):
            await self.do_import(account="other-account")
        self.assertFalse(Path(self.destination.path).exists())
        self.manager.async_update_entry.assert_not_called()

    async def test_invalid_energy_store_does_not_overwrite(self):
        await self.store(legacy=True, kind="energy").async_save({"factor": 24})
        with self.assertRaises(ConfigEntryNotReady):
            await self.do_import()
        self.assertFalse(Path(self.store(kind="energy").path).exists())
        self.manager.async_update_entry.assert_not_called()

    async def test_no_opt_in_no_import(self):
        self.entry.data = {}
        await self.do_import()
        self.hass.async_add_executor_job.assert_not_called()
        self.manager.async_update_entry.assert_not_called()

    async def test_disabled_entry_without_history_clears_only_import_marker(self):
        self.entry.data["email"] = "test@example.com"
        with patch.object(Store, "async_save") as save:
            await self.do_import()
            save.assert_not_called()
        self.manager.async_update_entry.assert_called_once_with(
            self.entry, data={"email": "test@example.com"}
        )

    async def test_incomplete_inventory_retains_import_for_recovery(self):
        await self.source.async_save(THERMAL)
        for ids in ([], [None], [""], [True], [1, "1"], ["spa", "spa"]):
            with self.subTest(ids=ids), self.assertRaises(ConfigEntryNotReady):
                await self.do_import(spas=[SimpleNamespace(id=item) for item in ids])
        self.manager.async_update_entry.assert_not_called()
        self.assertFalse(Path(self.destination.path).exists())
        await self.do_import()
        self.assertEqual(await self.destination.async_load(), THERMAL)
        self.manager.async_update_entry.assert_called_once_with(self.entry, data={})

    async def test_corrupt_legacy_or_destination_is_never_moved_or_replaced(self):
        for store in (self.source, self.destination):
            with self.subTest(key=store.key):
                await self.source.async_save(THERMAL)
                path = Path(store.path)
                path.write_bytes(b"{broken")
                with self.assertRaises(ConfigEntryNotReady):
                    await self.do_import()
                self.assertEqual(path.read_bytes(), b"{broken")
                self.assertEqual(list(path.parent.glob("*.corrupt.*")), [])
                self.manager.async_update_entry.assert_not_called()

    async def test_unsupported_version_or_bad_record_retains_import(self):
        for version, data in ((2, THERMAL), (1, {"rates": [{}]})):
            with self.subTest(version=version):
                source = self.store(legacy=True, version=version)
                await source.async_save(data)
                before = Path(source.path).read_bytes()
                with self.assertRaises(ConfigEntryNotReady):
                    await self.do_import()
                self.assertEqual(Path(source.path).read_bytes(), before)
                self.assertFalse(Path(self.destination.path).exists())
                self.manager.async_update_entry.assert_not_called()

    async def test_failed_write_retains_marker_and_retries_only_missing_copy(self):
        await self.store(legacy=True, kind="energy").async_save(ENERGY)
        await self.source.async_save(THERMAL)
        # Store.async_save logs WriteError and returns normally.
        write = storage.write_utf8_file_atomic

        def fail_thermal(path, *args, **kwargs):
            if path == self.destination.path:
                raise WriteError("disk full")
            write(path, *args, **kwargs)

        with (
            patch.object(storage, "write_utf8_file_atomic", side_effect=fail_thermal),
            self.assertLogs(storage.__name__, level="ERROR"),
            self.assertRaises(ConfigEntryNotReady),
        ):
            await self.do_import()
        self.manager.async_update_entry.assert_not_called()
        self.assertFalse(Path(self.destination.path).exists())
        self.assertEqual(await self.store(kind="energy").async_load(), ENERGY)
        with patch.object(storage, "write_utf8_file_atomic", wraps=write) as retried:
            await self.do_import()
            self.assertEqual(retried.call_count, 1)
        self.assertEqual(await self.destination.async_load(), THERMAL)
        self.manager.async_update_entry.assert_called_once_with(self.entry, data={})
