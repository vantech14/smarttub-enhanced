"""HTTP response handling with a simulated session and no SmartTub requests."""

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.smarttub_enhanced.api import (
    Account,
    APIError,
    LoginFailed,
    SmartTub,
    Spa,
    SpaStateFull,
    retry_delay,
)
from custom_components.smarttub_enhanced.pump_model import pump_kind
from custom_components.smarttub_enhanced.telemetry import ApiTelemetry


def response(status, retry=None):
    result = MagicMock(status=status, headers={"Retry-After": retry}, content_length=2)
    result.__aenter__.return_value = result
    result.read = AsyncMock(return_value=b"{}")
    result.json = AsyncMock(return_value={})
    return result


def id_token(claims):
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{encoded}.signature"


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

    async def test_invalid_sign_in_cannot_corrupt_existing_session(self):
        login = self.session.post.return_value = response(201)
        valid = {"access_token": "valid", "id_token": id_token({"custom:account_id": "a"})}
        login.json.return_value = {"token": valid}
        await self.api.login("owner", "password")
        expiry = self.api._token_expires_at
        for data in (
            None, [], {}, {"token": []}, {"token": {"access_token": "only"}},
            *({"token": {**valid, "access_token": value}} for value in (None, "", "a\nb")),
            *({"token": {**valid, "expires_in": value}} for value in (False, 0, -1, "30", 10**30)),
            *({"token": {**valid, "id_token": value}} for value in (
                123, None, "invalid", "a.!!!.c", id_token([]), id_token({}),
                id_token({"custom:account_id": "bad/id"}), id_token({"custom:account_id": "b"}),
            )),
        ):
            login.json.return_value = data
            with self.subTest(data=data), self.assertRaises(APIError) as raised:
                await self.api.login("other", "new-password")
            self.assertNotIsInstance(raised.exception, LoginFailed)
            self.assertEqual(self.api.account_id, "a")
            self.assertEqual(self.api._access_token, "valid")
            self.assertEqual(self.api._password, "password")
            self.assertEqual(self.api._token_expires_at, expiry)
        self.session.request.assert_not_awaited()
        self.assertNotIn("password", json.dumps(self.api.telemetry.snapshot()))

    async def test_account_identity_required_before_discovery(self):
        with self.assertRaises(APIError):
            await self.api.get_account()
        self.session.request.assert_not_awaited()
        self.api.account_id = "owner"
        account = self.session.request.return_value = response(200)
        for data in (None, [], {}, {"id": "owner"}, {"id": "other", "email": "test@example.com"}):
            account.json.return_value = data
            with self.assertRaises(APIError):
                await self.api.get_account()
        account.json.return_value = {"id": "owner", "email": "test@example.com"}
        self.assertEqual((await self.api.get_account()).id, "owner")

    async def test_bounded_login_inventory_and_writes(self):
        async def stalled(*args, **kwargs):
            await asyncio.Event().wait()

        login = self.session.post.return_value = response(201)
        login.json.side_effect = stalled
        self.session.request.side_effect = stalled
        with patch("custom_components.smarttub_enhanced.api.api.WRITE_SECONDS", 0.01), \
             patch("custom_components.smarttub_enhanced.api.api.POLLING_TIMEOUT", 0.01):
            with self.assertRaises(TimeoutError):
                await self.api.login("owner", "password")
            self.session.post.assert_called_once()
            for method, path in (("GET", "spas?ownerId=a"), ("PATCH", "spas/a/config"),
                                 ("PATCH", "spas/a/reminders/filter")):
                self.session.request.reset_mock()
                with self.assertRaises(TimeoutError):
                    await self.api.request(method, path)
                self.session.request.assert_awaited_once()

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


class SpaInventory(IsolatedAsyncioTestCase):
    """A partial account list must never complete a one-time history import."""

    def setUp(self):
        self.api = MagicMock(request=AsyncMock())
        self.account = Account(self.api, id="owner", email="test@example.com")

    async def test_unpaged_and_paginated_inventory(self):
        self.api.request.side_effect = [
            {"content": [{"id": "a"}]}, {"id": "a", "brand": "Test", "model": "One"},
        ]
        spa, = await self.account.get_spas()
        self.assertEqual(spa.name, "Test One")
        self.assertEqual(self.api.request.await_count, 2)
        self.api.request.reset_mock()
        self.api.request.side_effect = [
            {"content": [{"id": "a"}], "totalPages": 2, "totalElements": 2, "number": 0},
            {"content": [{"id": "b"}], "totalPages": 2, "totalElements": 2, "number": 1},
            {"id": "a"}, {"id": "b", "brand": "Test", "model": "Two"},
        ]
        spas = await self.account.get_spas()
        self.assertEqual([spa.id for spa in spas], ["a", "b"])
        self.assertEqual(self.api.request.await_args_list[1].args, ("GET", "spas?ownerId=owner&page=1"))

    async def test_incomplete_and_inconsistent_inventories_are_rejected(self):
        one = {"content": [{"id": "a"}]}
        for responses in (
            [None], [{"content": None}], [{"content": [{}]}],
            [{"content": [{"id": 1}, {"id": "1"}]}],
            [{**one, "last": False}], [{**one, "totalElements": 2}],
            [{**one, "numberOfElements": 2}],
            [{**one, "totalPages": 2}, {"content": []}],
            [{**one, "totalPages": 2}, {**one, "totalPages": 1}],
            [{**one, "totalPages": 2}, one],
            [one, None], [one, {"id": "b"}],
        ):
            with self.subTest(responses=responses), self.assertRaises(APIError):
                self.api.request.side_effect = responses
                await self.account.get_spas()


class PartialResponses(IsolatedAsyncioTestCase):
    """Test both operational snapshots and the directed reads used by commands."""

    def setUp(self):
        self.spa = Spa(None, None, id="test", brand="Test", model="Spa")
        self.spa.request = AsyncMock()

    async def test_unknown_capabilities_are_read_only_and_bad_states_isolated(self):
        jet = {"type": "JET", "state": "OFF"}
        payload = {
            "water": {"temperature": 37},
            "pumps": [
                {**jet, "id": "P1", "speed": "ONE_SPEED"},
                {**jet, "id": "P2", "speed": "TWO_SPEED"},
                {**jet, "id": "P3"},
                {**jet, "id": "P4", "speed": None},
                {**jet, "id": "P5", "speed": "THREE_SPEED"},
                {**jet, "id": "P6", "type": "NEW_TYPE", "speed": "TWO_SPEED"},
                {**jet, "id": "CP", "type": "CIRCULATION", "speed": "ONE_SPEED"},
                {**jet, "id": "P7", "state": "MEDIUM", "speed": "ONE_SPEED"},
                {"id": "P8", "state": "LOW", "speed": "ONE_SPEED"},
                {"id": "P9"},
                None,
            ],
        }
        self.spa.request.return_value = payload
        full = await self.spa.get_status_full()
        self.assertEqual(full.water.temperature, 37)
        for pumps in (full.pumps, await self.spa.get_pumps()):
            self.assertEqual([p.id for p in pumps], ["P1", "P2", "P3", "P4", "P5", "P6", "CP", "P8"])
            self.assertEqual([pump_kind(p) for p in pumps[:2]], ["switch", "select"])
            for pump in pumps[2:]:
                self.assertEqual(pump_kind(pump), "binary_sensor")
                with self.assertRaisesRegex(ValueError, "read-only"):
                    await pump.toggle()
        self.assertEqual(self.spa.request.await_count, 2)

    async def test_ambiguous_identity_never_selects_a_writable_device(self):
        pump = {"type": "JET", "state": "OFF", "speed": "ONE_SPEED"}
        payload = {"pumps": [
            {**pump, "id": key}
            for key in (None, True, "", ".", "..", "P1/", "P1?x", "P1#x", {}, [], "1", 1, "2", "03")
        ] + [{"id": 2}, {**pump, "id": "4"}]}
        self.spa.request.return_value = payload
        for pumps in (SpaStateFull(self.spa, payload).pumps, await self.spa.get_pumps()):
            self.assertEqual([p.id for p in pumps], ["03", 4])

    async def test_partial_lights_and_missing_sensors(self):
        payload = {
            "sensors": None,
            "lights": [
                {"zone": 1, "intensity": 66, "mode": "ON", "color": {"red": 1}},
                {"zone": 2, "intensity": 0, "mode": "NEW_MODE"},
                {"zone": 3, "intensity": None},
                {"zone": 4, "intensity": 101},
                {"zone": 5, "intensity": False},
                {"zone": 6, "intensity": "99"},
                {"zone": 7, "intensity": 0},
                {"zone": "7", "intensity": 50},
            ],
        }
        self.spa.request.return_value = payload
        full = await self.spa.get_status_full()
        self.assertEqual(full.sensors, [])
        for lights in (full.lights, await self.spa.get_lights()):
            self.assertEqual([light.zone for light in lights], [1, 2])
            self.assertIsNone(lights[0].white)
            self.assertEqual(lights[1].mode.name, "UNKNOWN")

    def test_incomplete_telemetry_and_filtration(self):
        state = SpaStateFull(self.spa, {
            "heatMode": "UNSUPPORTED", "online": "false", "locks": [],
            "water": {"temperature": 37},
            "primaryFiltration": {"startHour": 0, "status": "NEW", "lastUpdated": "bad", "mode": []},
            "secondaryFiltration": {"status": "ACTIVE", "mode": "OTHER"},
            "sensors": [
                {"name": "{cover-door}", "address": "AB:CD", "magnet": "false"},
                {"name": None, "address": "X"},
            ],
        })
        self.assertIsNone(state.heat_mode)
        self.assertIsNone(state.online)
        self.assertEqual(state.water.temperature, 37)
        self.assertEqual(state.primary_filtration.start_hour, 0)
        self.assertIsNone(state.primary_filtration.status)
        self.assertIsNone(state.primary_filtration.mode)
        self.assertIsNone(state.primary_filtration.last_updated)
        self.assertIsNone(state.secondary_filtration.mode)
        self.assertEqual(state.secondary_filtration.status.name, "ACTIVE")
        self.assertEqual(len(state.sensors), 1)
        self.assertIsNone(state.sensors[0].magnet)

    async def test_invalid_faults_cannot_signal_clear(self):
        for value in (None, False, True, "", "0", 0.0, -1, []):
            self.assertIsNone(SpaStateFull(self.spa, {"errorCode": value}).error_code)
        self.assertEqual(SpaStateFull(self.spa, {"errorCode": 0}).error_code, 0)
        self.assertEqual(SpaStateFull(self.spa, {"errorCode": 19}).error_code, 19)
        self.spa.request.return_value = {"content": [None, {"code": 19}]}
        with self.assertRaises(APIError):
            await self.spa.get_errors()
        self.spa.request.return_value["content"].append({
            "code": 19, "title": "Fault", "description": "Example", "active": True,
            "errorType": "TEST", "createdAt": "2026-11-20T09:00:00Z", "updatedAt": "2026-11-20T09:30:00Z",
        })
        self.assertEqual([e.code for e in await self.spa.get_errors()], [19])

    async def test_missing_collections_are_not_successful_targeted_reads(self):
        for method in (self.spa.get_reminders, self.spa.get_pumps, self.spa.get_lights, self.spa.get_errors):
            for raw in (None, {}, {"pumps": None, "lights": None, "reminders": None, "content": {}}):
                self.spa.request.return_value = raw
                with self.assertRaises(APIError):
                    await method()
        self.spa.request.return_value = {"reminders": []}
        self.assertEqual(await self.spa.get_reminders(), [])
        self.spa.request.return_value = {"reminders": [
            None, {"id": "missing"}, {"id": "filter", "name": "Filter", "remainingDuration": 0},
        ]}
        self.assertEqual([r.id for r in await self.spa.get_reminders()], ["filter"])
