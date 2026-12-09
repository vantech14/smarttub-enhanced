"""Migration regression tests; run with target Home Assistant installed."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from homeassistant.exceptions import ConfigEntryNotReady
from custom_components.smarttub_enhanced import migration


class MigrationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.legacy = SimpleNamespace(entry_id="old", unique_id="account", disabled_by="user")
        self.entry = SimpleNamespace(entry_id="new", data={migration.LEGACY_ENTRY_ID: "old"})
        self.manager = Mock()
        self.manager.async_entries.return_value = [self.legacy]
        self.hass = SimpleNamespace(config_entries=self.manager)
        self.spa = SimpleNamespace(id="spa")
        self.saved = {}
        self.writes = []

    def store(self, hass, version, key, **kwargs):
        data, writes = self.saved, self.writes
        class FakeStore:
            async def async_load(self):
                return data.get(key)

            async def async_save(self, value):
                writes.append(key)
                data[key] = value
        return FakeStore()

    async def test_copy_legacy_history_without_writing_source(self):
        old = migration.history_key("smarttub", "old", "spa", "thermal")
        new = migration.history_key("smarttub_enhanced", "new", "spa", "thermal")
        self.saved[old] = {"rates": []}
        with patch.object(migration, "Store", self.store):
            await migration.async_import_history(self.hass, self.entry, [self.spa], "account")
        self.assertEqual(self.saved[new], self.saved[old])
        self.assertEqual(self.writes, [new])
        self.manager.async_update_entry.assert_called_once_with(self.entry, data={})

    async def test_existing_destination_is_not_overwritten(self):
        old = migration.history_key("smarttub", "old", "spa", "thermal")
        new = migration.history_key("smarttub_enhanced", "new", "spa", "thermal")
        self.saved[old] = {"rates": []}
        self.saved[new] = {"rates": [{"existing": True}]}
        with patch.object(migration, "Store", self.store):
            await migration.async_import_history(self.hass, self.entry, [self.spa], "account")
        self.assertEqual(self.writes, [])
        self.assertEqual(self.saved[new], {"rates": [{"existing": True}]})

    async def test_active_or_wrong_account_cannot_import(self):
        self.legacy.disabled_by = None
        with patch.object(migration, "Store", self.store):
            with self.assertRaises(ConfigEntryNotReady):
                await migration.async_import_history(self.hass, self.entry, [self.spa], "account")
            self.legacy.disabled_by = "user"
            with self.assertRaises(ConfigEntryNotReady):
                await migration.async_import_history(self.hass, self.entry, [self.spa], "other-account")
        self.assertEqual(self.writes, [])
        self.manager.async_update_entry.assert_not_called()

    async def test_invalid_energy_store_does_not_overwrite(self):
        old = migration.history_key("smarttub", "old", "spa", "energy")
        self.saved[old] = {"factor": 24}
        with patch.object(migration, "Store", self.store):
            with self.assertRaises(ConfigEntryNotReady):
                await migration.async_import_history(self.hass, self.entry, [self.spa], "account")
        self.assertEqual(self.writes, [])
        self.manager.async_update_entry.assert_not_called()

    async def test_no_opt_in_no_import(self):
        self.entry.data = {}
        with patch.object(migration, "Store", self.store):
            await migration.async_import_history(self.hass, self.entry, [self.spa], "account")
        self.assertEqual(self.writes, [])
        self.manager.async_update_entry.assert_not_called()
