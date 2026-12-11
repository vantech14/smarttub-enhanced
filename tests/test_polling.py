"""Mocked polling checks for the development coordinator."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from custom_components.smarttub_enhanced.api import APIError
from custom_components.smarttub_enhanced.const import ATTR_ERRORS, ATTR_REMINDERS, ATTR_STATUS
from custom_components.smarttub_enhanced.controller import SmartTubController
from custom_components.smarttub_enhanced.freshness import Freshness
from custom_components.smarttub_enhanced.telemetry import SpaCommunication


class PollingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.controller = SmartTubController(None)
        self.status = SimpleNamespace(error_code=0, properties={}, pumps=[], lights=[], sensors=[])
        self.spa = SimpleNamespace(
            id="test-spa",
            get_status_full=AsyncMock(return_value=self.status),
            get_reminders=AsyncMock(return_value=[SimpleNamespace(id="test-reminder")]),
            get_errors=AsyncMock(return_value=[]),
        )
        self.controller.spas = [self.spa]
        self.controller.freshness[self.spa.id] = Freshness()
        self.controller.communication[self.spa.id] = SpaCommunication()

    async def test_operational_poll_skips_reminders(self):
        data = await self.controller._get_spa_data(self.spa)
        self.assertIs(data[ATTR_STATUS], self.status)
        self.spa.get_reminders.assert_not_awaited()
        self.spa.get_errors.assert_not_awaited()

    async def test_reminder_poll_skips_operational_status(self):
        data = await self.controller.async_update_reminders(self.spa)
        self.assertIn("test-reminder", data[ATTR_REMINDERS])
        self.spa.get_status_full.assert_not_awaited()

    async def test_fault_cache_change_and_clear(self):
        self.status.error_code = 1
        await self.controller._get_spa_data(self.spa)
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 1)
        self.status.error_code = 2
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 2)
        self.status.error_code = 0
        self.assertEqual((await self.controller._get_spa_data(self.spa))[ATTR_ERRORS], [])
        self.status.error_code = 2
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 3)

    async def test_fault_detail_failure_keeps_current_status(self):
        self.status.error_code = 3
        self.spa.get_errors.side_effect = APIError("test error")
        data = await self.controller._get_spa_data(self.spa)
        self.assertEqual(data[ATTR_STATUS].error_code, 3)
        self.assertEqual(data[ATTR_ERRORS], [])
        await self.controller._get_spa_data(self.spa)
        self.assertEqual(self.spa.get_errors.await_count, 1)
