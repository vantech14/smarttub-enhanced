"""Simulate long confirmations without wall-clock sleeps or network traffic."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from custom_components.smarttub_enhanced import command_manager as cm
from custom_components.smarttub_enhanced.api import APIError


class ConfirmationTiming(IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = cm.CommandManager(None, lambda: None, None)
        self.elapsed = 0
        self.delays = []
        self.reads = []

    async def sleep(self, duration):
        self.assertEqual(list(self.manager.confirmation_delays.values()), [duration])
        self.delays.append(duration)
        self.elapsed += duration
        self.assertLess(self.elapsed, 30)

    async def run_confirmation(self, kind, ready_at):
        self.elapsed = 0
        self.delays.clear()
        self.reads.clear()
        key = 1
        mode = SimpleNamespace(name="ON")
        target = {"lights": (mode, 75), "pumps": True, "config": 38}[kind]
        request = cm.Request(key, target, 0)
        detail = self.manager.details[f"{kind}:{key}"] = {}

        async def read(*args):
            self.reads.append(self.elapsed)
            ready = self.elapsed >= ready_at
            if kind == "config":
                return (38 if ready else 37, "fullStatus")
            if kind == "lights":
                item = SimpleNamespace(mode=mode, intensity=75 if ready else 0)
            else:
                item = SimpleNamespace(
                    speed="ONE_SPEED",
                    type=SimpleNamespace(name="JET"),
                    state=SimpleNamespace(name="HIGH" if ready else "OFF"),
                )
            self.manager.confirmed[kind][key] = item
            return {key: item}

        with (
            patch.object(cm, "monotonic", side_effect=lambda: self.elapsed),
            patch.object(cm.asyncio, "sleep", self.sleep),
            patch.object(self.manager, "_read", read),
            patch.object(self.manager, "_read_config", read),
        ):
            if kind == "config":
                self.assertTrue(await self.manager._confirm_config(request, detail))
            else:
                self.assertTrue(await self.manager._confirm(kind, request))
        self.assertFalse(self.manager.confirmation_delays)

    async def test_progressive_delays_and_immediate_stop(self):
        for kind in cm.KINDS:
            await self.run_confirmation(kind, 15)
            self.assertEqual(self.delays, [1] * 5 + [2] * 5 + [5])
            self.assertEqual(self.reads, [0, 1, 2, 3, 4, 5, 7, 9, 11, 13, 15, 20])
            await self.run_confirmation(kind, 0)
            self.assertEqual(self.reads, [0, 1])
            self.assertEqual(self.delays, [1])

    async def test_retry_after_longer_than_deadline_stops(self):
        self.manager.confirmation = 0.02
        self.manager.details["pumps:1"] = {}
        self.manager._read = AsyncMock(side_effect=APIError("rate", status=429, retry_after=60))
        async with asyncio.timeout(1):
            self.assertFalse(await self.manager._confirm("pumps", cm.Request(1, True, 0)))
        self.manager._read.assert_awaited_once()
        self.assertFalse(self.manager.confirmation_delays)
