"""HTTP response handling with a simulated session and no SmartTub requests."""

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.smarttub_enhanced.api import (
    APIError,
    LoginFailed,
    SmartTub,
    retry_delay,
)
from custom_components.smarttub_enhanced.telemetry import ApiTelemetry


def response(status, retry=None):
    result = MagicMock(status=status, headers={"Retry-After": retry}, content_length=2)
    result.__aenter__.return_value = result
    result.read = AsyncMock(return_value=b"{}")
    result.json = AsyncMock(return_value={})
    return result


class Requests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = MagicMock(request=AsyncMock())
        self.api = SmartTub(self.session, telemetry=ApiTelemetry())
        self.api._access_token = "private-token"

    def test_retry_after_forms(self):
        now = datetime.now(UTC).replace(microsecond=0)
        self.assertEqual(retry_delay("250", now), 250)
        self.assertEqual(retry_delay(format_datetime(now + timedelta(seconds=125)), now), 125)
        self.assertEqual(retry_delay(format_datetime(now - timedelta(seconds=1)), now), 0)
        for invalid in ("invalid", "-60", "9" * 100, None):
            self.assertIsNone(retry_delay(invalid, now))

    async def test_cooldown_shared_with_targeted_reads_scoped_to_spa_and_endpoint(self):
        self.session.request.side_effect = [
            response(429, "300"),
            response(200),
            response(200),
            response(200),
        ]
        with patch("custom_components.smarttub_enhanced.api.api.monotonic") as clock:
            clock.return_value = 100
            with self.assertRaises(APIError) as raised:
                await self.api.request("POST", "spas/private-id/pumps/1/toggle")
            self.assertEqual(raised.exception.retry_after, 300)
            clock.return_value = 399
            with self.assertRaises(APIError):
                await self.api.request("GET", "spas/private-id/pumps")
            await self.api.request("GET", "spas/other/pumps")
            await self.api.request("GET", "spas/private-id/reminders")
            clock.return_value = 400
            await self.api.request("GET", "spas/private-id/pumps")
        self.assertEqual(self.session.request.await_count, 4)
        self.assertEqual(
            sum(call.args[0] == "POST" for call in self.session.request.await_args_list), 1
        )
        stats = self.api.telemetry.snapshot()
        self.assertEqual(stats["total"]["http_statuses"], {"429": 1, "200": 3})
        self.assertNotIn("private", json.dumps(stats))

    async def test_gateway_errors_no_write_retries_and_optional_cooldowns(self):
        for status in (502, 503, 504, 429):
            self.session.request.return_value = response(status, "90" if status == 503 else None)
            path = f"spas/{status}/debugStatus"
            with self.assertRaises(APIError) as raised:
                await self.api.request("GET", path)
            self.assertEqual(raised.exception.status, status)
            if status in (429, 503):
                with self.assertRaises(APIError) as retry:
                    await self.api.request("GET", path)
                self.assertGreater(retry.exception.retry_after, 0)
        self.assertEqual(self.session.request.await_count, 4)

    async def test_authentication_rejection_and_gateway_failure(self):
        for status in (401, 403):
            self.session.request.return_value = response(status)
            with self.assertRaises(LoginFailed):
                await self.api.request("GET", "spas/private-id/fullStatus")
        self.assertEqual(self.api.telemetry.authentication_failures, 2)
        self.session.post.return_value = response(504)
        with self.assertRaises(APIError) as err:
            await self.api.login("user", "password")
        self.assertNotIsInstance(err.exception, LoginFailed)
        self.session.post.return_value = response(400)
        with self.assertRaises(LoginFailed):
            await self.api.login("user", "password")
